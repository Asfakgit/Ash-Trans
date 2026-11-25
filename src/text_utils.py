import re
from typing import List

# Sentence terminators for the target languages:
# English: . ! ?
# Malayalam: . ! ?
# Hindi: । (purna viram) . ! ?
# Arabic: . ؟ !
SENTENCE_SPLIT_REGEX = re.compile(r'([.!?؟।]+[\s\n]+|[\n\r]+)')

def split_into_sentences(text: str) -> List[str]:
    """
    Split input text into clean sentences or logical chunks.
    Preserves text integrity while keeping token length within model limits.
    """
    if not text or not text.strip():
        return []

    raw_chunks = SENTENCE_SPLIT_REGEX.split(text.strip())
    sentences = []
    current = ""

    for chunk in raw_chunks:
        if not chunk:
            continue
        current += chunk
        # If this chunk contained terminal punctuation or newline, commit it
        if SENTENCE_SPLIT_REGEX.search(chunk) or len(current) > 300:
            s = current.strip()
            if s:
                sentences.append(s)
            current = ""

    if current.strip():
        sentences.append(current.strip())

    return sentences

def clean_extracted_text(text: str) -> str:
    """Normalize whitespace and remove excessive blank lines from extracted text."""
    if not text:
        return ""
    # Replace carriage returns and excessive whitespace
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()
