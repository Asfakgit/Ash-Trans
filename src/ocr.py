import os
import shutil
import logging
from PIL import Image, ImageEnhance

logger = logging.getLogger(__name__)

# Enforce 1 thread per Tesseract process so parallel processes don't oversubscribe CPU
os.environ["OMP_THREAD_LIMIT"] = "1"

def _find_tesseract():
    """tesseract on PATH, or in the usual Windows install folders (the UB Mannheim
    installer does not always add itself to PATH)."""
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            candidate = os.path.join(base, "Tesseract-OCR", "tesseract.exe")
            if os.path.isfile(candidate):
                return candidate
    return None


TESSERACT_PATH = _find_tesseract()
if TESSERACT_PATH:
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
    except ImportError:
        pass


def is_tesseract_available() -> bool:
    """Check if the tesseract program can be found."""
    return TESSERACT_PATH is not None


_INSTALLED_LANGS = None


def tesseract_lang(code: str) -> str:
    """The Tesseract language to use: `code` if its data is installed, else English.
    (Tamil/Kannada need e.g. `sudo apt install tesseract-ocr-tam tesseract-ocr-kan`.)"""
    global _INSTALLED_LANGS
    if _INSTALLED_LANGS is None:
        try:
            import pytesseract
            _INSTALLED_LANGS = set(pytesseract.get_languages(config=""))
        except Exception:
            _INSTALLED_LANGS = set()
    if code in _INSTALLED_LANGS or not _INSTALLED_LANGS:
        return code
    logger.warning("Tesseract has no '%s' language data; reading the scan as English", code)
    return "eng"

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
        lang_code = tesseract_lang(lang_code)
        ocr_lang = f"{lang_code}+eng" if lang_code != "eng" else "eng"
        try:
            return pytesseract.image_to_string(proc, lang=ocr_lang).strip()
        except Exception:
            return pytesseract.image_to_string(proc, lang=lang_code).strip()
    except Exception as e:
        logger.error(f"OCR worker error: {e}")
        return ""
