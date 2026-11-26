import re
from typing import List

# Sentence terminators:
# English & Malayalam: . ! ?
# Hindi: । (purna viram) . ! ?
# Arabic: . ؟ !
SENTENCE_SPLIT_REGEX = re.compile(r'([.!?؟।]+[\s\n]+|[\n\r]+)')

# Matches URLs (http, https, www, ftp)
URL_REGEX = re.compile(r'^(https?://\S+|www\.\S+|ftp://\S+)$', re.IGNORECASE)

# Matches pure numbers, Roman numerals, percentages, punctuation, formulas, page markers
SYMBOL_NUM_REGEX = re.compile(r'^[\d\s\.,;:!@#$%^&*()_+\-=\[\]{}|\\/?<>~`\'"€$₹£¥©®™«»‹›•–—―…\u200b-\u200f]+$')

# Words that are commonly followed by "." without ending a sentence.
ABBREVIATIONS = {
    "no", "nos", "comp", "mr", "mrs", "ms", "dr", "prof", "st", "sr", "jr", "vs",
    "etc", "eg", "ie", "fig", "vol", "pp", "govt", "dept", "approx", "ref", "sec",
    "para", "rs", "co", "ltd", "inc", "ph", "tel", "dt",
}

# Typographic quotes and odd spaces that the NLLB tokenizer maps to <unk>.
_MT_CHAR_MAP = str.maketrans({
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"',
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
    "\u00a0": " ", "\u2007": " ", "\u202f": " ",
})


def _ends_with_abbreviation(text: str) -> bool:
    """True if text ends with a Latin abbreviation ("No", "Comp") or an initial ("K")."""
    match = re.search(r"(?:^|[^A-Za-z])([A-Za-z]+)$", text.rstrip())
    if not match:
        return False
    word = match.group(1)
    return word.lower() in ABBREVIATIONS or len(word) == 1


def normalize_for_mt(text: str) -> str:
    """Prepare text for the model: plain quotes, plain spaces, single spacing."""
    return re.sub(r"[ \t]+", " ", text.translate(_MT_CHAR_MAP)).strip()


def clean_mt_output(text: str) -> str:
    """Remove model artefacts: <unk> tokens, doubled output, stray spacing."""
    text = re.sub(r"\s*<unk>\s*", " ", text or "")
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    words = text.split()
    half = len(words) // 2
    if len(words) >= 4 and len(words) % 2 == 0 and words[:half] == words[half:]:
        words = words[:half]
    return " ".join(_collapse_repeats(words))


def _collapse_repeats(words, max_n: int = 4, min_repeats: int = 3):
    """The model sometimes loops ("x. x. x. x. ..."); keep one copy of the loop."""
    out, i = [], 0
    while i < len(words):
        step = 0
        for n in range(1, max_n + 1):
            chunk = words[i:i + n]
            if len(chunk) < n:
                break
            k = 1
            while words[i + k * n:i + (k + 1) * n] == chunk:
                k += 1
            if k >= min_repeats:
                out.extend(chunk)
                step = k * n
                break
        if step == 0:
            out.append(words[i])
            step = 1
        i += step
    return out


def is_ignorable(text: str) -> bool:
    """
    Check if a text chunk is purely numbers, symbols, whitespace, or URLs.
    These should bypass model translation directly to preserve fidelity and save inference time.
    """
    s = text.strip()
    if not s:
        return True
    if URL_REGEX.match(s):
        return True
    if SYMBOL_NUM_REGEX.match(s):
        return True
    return False

def split_long_sentence(sentence: str, max_words: int = 40) -> List[str]:
    """
    Split very long sentences (> 40 words / ~200 tokens) into smaller sub-clauses
    at comma, semicolon, colon, or conjunction boundaries so it doesn't slow down batch padding.
    """
    words = sentence.split()
    if len(words) <= max_words:
        return [sentence]

    sub_chunks = []
    # Try splitting at clause markers like commas, colons, dashes
    parts = re.split(r'([,;:—–-]\s+)', sentence)
    current = ""
    for part in parts:
        if not part:
            continue
        if len((current + part).split()) > max_words and current.strip():
            sub_chunks.append(current.strip())
            current = part
        else:
            current += part

    if current.strip():
        sub_chunks.append(current.strip())

    # Fallback if clause splitting didn't break down a monolithic block
    final_chunks = []
    for chunk in sub_chunks:
        c_words = chunk.split()
        if len(c_words) > max_words:
            for i in range(0, len(c_words), max_words):
                final_chunks.append(" ".join(c_words[i:i + max_words]))
        else:
            final_chunks.append(chunk)

    return final_chunks

def split_into_sentences(text: str) -> List[str]:
    """
    Split input text into clean sentences or logical chunks.
    Preserves text structure and splits oversized sentences.
    """
    if not text or not text.strip():
        return []

    raw_chunks = SENTENCE_SPLIT_REGEX.split(text.strip())
    sentences = []
    current = ""

    for chunk in raw_chunks:
        if not chunk:
            continue
        # "No. 12373", "Comp. No.", "O. K. House": a dot after an abbreviation or
        # an initial does not end the sentence.
        keep_going = chunk.strip() == "." and _ends_with_abbreviation(current)
        current += chunk
        if (SENTENCE_SPLIT_REGEX.search(chunk) and not keep_going) or len(current) > 300:
            s = current.strip()
            if s:
                if len(s.split()) > 45:
                    sentences.extend(split_long_sentence(s))
                else:
                    sentences.append(s)
            current = ""

    if current.strip():
        s = current.strip()
        if len(s.split()) > 45:
            sentences.extend(split_long_sentence(s))
        else:
            sentences.append(s)

    return sentences

def clean_extracted_text(text: str) -> str:
    """Normalize whitespace and remove excessive blank lines from extracted text."""
    if not text:
        return ""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()
