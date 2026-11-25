import logging
from typing import Callable, Optional
from src.config import LANGUAGES, DEFAULT_MODEL_NAME
from src.text_utils import split_into_sentences

logger = logging.getLogger(__name__)

class TranslationEngine:
    def __init__(self, model_name: str = DEFAULT_MODEL_NAME):
        self.model_name = model_name
        self.tokenizer = None
        self.model = None
        self._is_loaded = False

    def load_model(self):
        """Lazy load transformers model & tokenizer on first use."""
        if self._is_loaded:
            return

        logger.info(f"Loading NLLB model: {self.model_name}")
        try:
            import torch
            from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

            device = "cuda" if torch.cuda.is_available() else "cpu"
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            self.model = AutoModelForSeq2SeqLM.from_pretrained(self.model_name).to(device)
            self.device = device
            self._is_loaded = True
            logger.info(f"Model successfully loaded on {device}")
        except Exception as e:
            logger.error(f"Failed to load model {self.model_name}: {e}")
            raise

    def translate_sentence(self, text: str, src_lang: str, tgt_lang: str) -> str:
        """Translate a single sentence using Meta NLLB-200."""
        self.load_model()
        src_code = LANGUAGES[src_lang]["nllb_code"]
        tgt_code = LANGUAGES[tgt_lang]["nllb_code"]

        if src_code == tgt_code or not text.strip():
            return text

        self.tokenizer.src_lang = src_code
        inputs = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        inputs = {k: v.to(self.device) for k, v in inputs.items()}

        forced_bos_token_id = self.tokenizer.convert_tokens_to_ids(tgt_code)
        outputs = self.model.generate(
            **inputs,
            forced_bos_token_id=forced_bos_token_id,
            max_length=512,
            num_beams=2,
            early_stopping=True,
        )
        return self.tokenizer.batch_decode(outputs, skip_special_tokens=True)[0]

    def translate(
        self,
        text: str,
        src_lang: str,
        tgt_lang: str,
        progress_callback: Optional[Callable[[float, str], None]] = None,
    ) -> str:
        """
        Split large text into sentences, translate each chunk with progress reporting,
        and join into complete translated text.
        """
        if not text or not text.strip():
            return ""

        if src_lang == tgt_lang:
            return text

        sentences = split_into_sentences(text)
        total = len(sentences)
        if total == 0:
            return ""

        translated_chunks = []
        for i, sentence in enumerate(sentences):
            if progress_callback:
                progress = (i + 1) / total
                progress_callback(progress, f"Translating segment {i+1} of {total}...")

            translated = self.translate_sentence(sentence, src_lang, tgt_lang)
            translated_chunks.append(translated)

        return " ".join(translated_chunks)
