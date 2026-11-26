import os
import shutil
import logging
from PIL import Image, ImageEnhance

logger = logging.getLogger(__name__)

# Enforce 1 thread per Tesseract process so parallel processes don't oversubscribe CPU
os.environ["OMP_THREAD_LIMIT"] = "1"

def is_tesseract_available() -> bool:
    """Check if tesseract binary is in system path."""
    return shutil.which("tesseract") is not None

def preprocess_image_fast(image: Image.Image) -> Image.Image:
    """
    Fast grayscale & contrast enhancement for OCR.
    """
    if image.mode != "L":
        gray = image.convert("L")
    else:
        gray = image

    enhancer = ImageEnhance.Contrast(gray)
    enhanced = enhancer.enhance(1.6)
    return enhanced

def ocr_worker(image_bytes: bytes, lang_code: str) -> str:
    """
    Isolated OCR worker function for ProcessPoolExecutor.
    Processes a single page from bytes without holding full document in memory.
    """
    import io
    import pytesseract

    os.environ["OMP_THREAD_LIMIT"] = "1"
    try:
        img = Image.open(io.BytesIO(image_bytes))
        proc = preprocess_image_fast(img)
        # Combine with English for mixed technical / multilingual documents
        ocr_lang = f"{lang_code}+eng" if lang_code != "eng" else "eng"
        try:
            return pytesseract.image_to_string(proc, lang=ocr_lang).strip()
        except Exception:
            return pytesseract.image_to_string(proc, lang=lang_code).strip()
    except Exception as e:
        logger.error(f"OCR worker error: {e}")
        return ""
