import os
import re
import logging
import threading
from typing import Callable, List, Optional
import psutil
import ctranslate2
from transformers import AutoTokenizer

from src.config import LANGUAGES, CT2_MODEL_DIR, DEFAULT_MODEL_NAME
from src.text_utils import split_into_sentences, is_ignorable, normalize_for_mt, clean_mt_output
from src.cache import TranslationCache
from src.transliteration import manglish_to_malayalam, malayalam_to_manglish

logger = logging.getLogger(__name__)

BATCH_SENTENCES = 64

class TranslationEngine:
    """
    Ultra-fast CTranslate2 NLLB-200 translation engine.
    - Automatic CUDA / CPU hardware detection with optimal thread allocation
    - Length-sorted batches of 64 sentences, each with a decoding-length cap
    - Sentence length sorting to eliminate padding overhead
    - Sentence deduplication & symbol/number/URL bypass
    - Persistent on-disk SQLite cache for instant repeat translation
    - Fast/Quality speed modes (beam_size=1 vs 2)
    """
    def __init__(self, model_dir=CT2_MODEL_DIR, hf_model_name: str = DEFAULT_MODEL_NAME):
        self.model_dir = str(model_dir)
        self.hf_model_name = hf_model_name
        self.translator: Optional[ctranslate2.Translator] = None
        self.tokenizer: Optional[AutoTokenizer] = None
        self.cache = TranslationCache()
        self._is_loaded = False
        self._load_lock = threading.Lock()
        self.device = "cpu"
        self.compute_type = "int8"

    def load_model(self):
        """Load the CTranslate2 model and tokenizer once (safe to call from several threads)."""
        with self._load_lock:
            if self._is_loaded:
                return
            self.translator = self._open_gpu() or self._open_cpu()
            logger.info(f"Loading Fast Tokenizer: {self.hf_model_name}")
            self.tokenizer = AutoTokenizer.from_pretrained(self.hf_model_name, use_fast=True)
            self._is_loaded = True

    def _open_gpu(self) -> Optional[ctranslate2.Translator]:
        """Use the GPU only if it supports a quantized type (float32 alone does not fit small GPUs)."""
        if ctranslate2.get_cuda_device_count() == 0:
            return None
        supported = ctranslate2.get_supported_compute_types("cuda")
        for compute_type in ("int8_float16", "int8", "float16"):
            if compute_type in supported:
                try:
                    translator = ctranslate2.Translator(self.model_dir, device="cuda", compute_type=compute_type)
                    self.device, self.compute_type = "cuda", compute_type
                    logger.info(f"CTranslate2 running on CUDA ({compute_type}).")
                    return translator
                except Exception as e:
                    logger.warning(f"CUDA {compute_type} failed ({e}).")
        return None

    def _open_cpu(self) -> ctranslate2.Translator:
        # One batch at a time on all physical cores: measured ~1.4x faster than
        # two parallel batches, which oversubscribe the CPU.
        cores = psutil.cpu_count(logical=False) or os.cpu_count() or 4
        self.device, self.compute_type = "cpu", "int8"
        logger.info(f"CTranslate2 on CPU: {cores} threads, int8")
        return ctranslate2.Translator(
            self.model_dir, device="cpu", compute_type="int8", intra_threads=cores, inter_threads=1,
        )

    def translate_sentences(
        self,
        sentences: List[str],
        src_lang: str,
        tgt_lang: str,
        speed_mode: str = "Fast",
    ) -> List[str]:
        """
        High-throughput batch translation of sentences with:
        1. Cache lookup
        2. Trivial symbol/number/URL bypass
        3. Deduplication of identical sentences
        4. Length-based sorting to minimize token padding
        5. CTranslate2 batch execution with max_batch_size in tokens
        """
        if not sentences:
            return []

        if src_lang == tgt_lang:
            return sentences

        # -------------------------------------------------------------
        # Manglish transliteration hooks
        # -------------------------------------------------------------
        if src_lang == "Manglish":
            ml_sentences = [manglish_to_malayalam(s) for s in sentences]
            if tgt_lang == "Malayalam":
                return ml_sentences
            if tgt_lang == "Manglish":
                return sentences
            return self.translate_sentences(ml_sentences, src_lang="Malayalam", tgt_lang=tgt_lang, speed_mode=speed_mode)

        if tgt_lang == "Manglish":
            if src_lang == "Malayalam":
                return [malayalam_to_manglish(s) for s in sentences]
            ml_translated = self.translate_sentences(sentences, src_lang=src_lang, tgt_lang="Malayalam", speed_mode=speed_mode)
            return [malayalam_to_manglish(s) for s in ml_translated]

        self.load_model()
        src_code = LANGUAGES[src_lang]["nllb_code"]
        tgt_code = LANGUAGES[tgt_lang]["nllb_code"]

        if src_code == tgt_code:
            return sentences

        beam_size = 1 if speed_mode.lower().startswith("fast") else 2

        # 1. Identify bypass sentences & deduplicate unique sentences needing translation
        results = [None] * len(sentences)
        unique_to_translate = {}  # sent -> list of indices in sentences

        for idx, sent in enumerate(sentences):
            s = sent.strip()
            if not s or is_ignorable(s):
                results[idx] = sent  # Keep as-is
            else:
                if s not in unique_to_translate:
                    unique_to_translate[s] = []
                unique_to_translate[s].append(idx)

        # 2. Check disk cache for unique sentences
        unique_list = list(unique_to_translate.keys())
        cached_translations = self.cache.get_many(src_lang, tgt_lang, unique_list)

        for text, trans in cached_translations.items():
            for idx in unique_to_translate[text]:
                results[idx] = self._polish(text, trans, tgt_lang)

        # 3. Filter uncached sentences that need neural translation
        uncached = [t for t in unique_list if t not in cached_translations]
        if not uncached:
            return [r if r is not None else "" for r in results]

        # 4. Tokenize all uncached sentences in one call
        self.tokenizer.src_lang = src_code
        ids = self.tokenizer([normalize_for_mt(t) for t in uncached], truncation=True, max_length=512)["input_ids"]
        tokenized_inputs = [self.tokenizer.convert_ids_to_tokens(x) for x in ids]

        # 5. Sort by length so each batch holds similar sentences (little padding)
        sorted_indices = sorted(range(len(tokenized_inputs)), key=lambda i: len(tokenized_inputs[i]))
        sorted_tokens = [tokenized_inputs[i] for i in sorted_indices]

        # 6. Translate in batches of BATCH_SENTENCES with a length cap per batch. Without the
        #    cap, a sentence the model gets stuck repeating ("x x x ...") runs to 512 tokens
        #    and holds up its whole batch; translations are at most ~2x the source length.
        translations_sorted = []
        for start in range(0, len(sorted_tokens), BATCH_SENTENCES):
            chunk = sorted_tokens[start:start + BATCH_SENTENCES]
            longest = max(len(t) for t in chunk)
            translations_sorted.extend(self.translator.translate_batch(
                chunk,
                target_prefix=[[tgt_code]] * len(chunk),
                max_batch_size=4096,
                batch_type="tokens",
                beam_size=beam_size,
                max_decoding_length=min(512, int(longest * 2.5) + 12),
                # stops a loop once a 20-token stretch repeats; normal text never does
                # (measured: same output for all normal sentences, loops end ~2x sooner)
                no_repeat_ngram_size=20,
            ))

        # 7. Unsort back to uncached order & decode
        decoded_uncached = {}
        for original_pos, trans_result in zip(sorted_indices, translations_sorted):
            text = uncached[original_pos]
            # Strip forced target language token from output
            out_tokens = trans_result.hypotheses[0]
            if out_tokens and out_tokens[0] == tgt_code:
                out_tokens = out_tokens[1:]
            trans_text = self.tokenizer.decode(
                self.tokenizer.convert_tokens_to_ids(out_tokens), skip_special_tokens=True
            )
            decoded_uncached[text] = clean_mt_output(trans_text)

        # 8. Store newly translated sentences into persistent disk cache
        self.cache.set_many(src_lang, tgt_lang, decoded_uncached)

        # 9. Populate final results list
        for text, trans in decoded_uncached.items():
            for idx in unique_to_translate[text]:
                results[idx] = self._polish(text, trans, tgt_lang)

        return [r if r is not None else "" for r in results]

    @staticmethod
    def _polish(source: str, translated: str, tgt_lang: str) -> str:
        text = clean_mt_output(translated)
        # NLLB sometimes starts short phrases with a dialogue dash ("- സുപ്രഭാതം.").
        if text[:1] in "-–—" and source.lstrip()[:1] not in "-–—":
            text = text[1:].lstrip()
        # NLLB writes the Malayalam visarga (ഃ) where the source had a colon.
        if tgt_lang == "Malayalam" and ":" in source:
            text = re.sub(r"ഃ(?=\s|$|\d)", ":", text)
        return text

    def translate(
        self,
        text: str,
        src_lang: str,
        tgt_lang: str,
        speed_mode: str = "Fast",
        progress_callback: Optional[Callable[[float, str], None]] = None,
    ) -> str:
        """Translate a single text string."""
        if not text or not text.strip():
            return ""

        if src_lang == tgt_lang:
            return text

        sentences = split_into_sentences(text)
        if not sentences:
            return ""

        if progress_callback:
            progress_callback(0.1, f"Translating {len(sentences)} segments...")

        translated = self.translate_sentences(sentences, src_lang, tgt_lang, speed_mode=speed_mode)

        if progress_callback:
            progress_callback(1.0, "Translation complete.")

        return " ".join(translated)
