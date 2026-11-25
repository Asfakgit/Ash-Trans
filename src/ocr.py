import os
import shutil
import logging
from PIL import Image, ImageEnhance, ImageFilter
from src.config import LANGUAGES

logger = logging.getLogger(__name__)

def is_tesseract_available() -> bool:
    """Check if tesseract binary is accessible in the system path."""
    return shutil.which("tesseract") is not None

def preprocess_image(image: Image.Image) -> Image.Image:
    """
    Preprocess image to significantly improve OCR accuracy:
    - Convert to grayscale
    - Increase contrast
    - Apply mild unsharp masking for sharper character strokes (vital for Malayalam and Arabic scripts)
    """
    # Convert to grayscale
    gray = image.convert("L")

    # Increase contrast
    enhancer = ImageEnhance.Contrast(gray)
    enhanced = enhancer.enhance(1.8)

    # Mild sharpening
    sharpened = enhanced.filter(ImageFilter.SHARPEN)
    return sharpened

def extract_text_from_image(image_input, lang_name: str = "English") -> str:
    """
    Run Tesseract OCR on PIL Image or file path.
    Falls back gracefully with helpful instructions if Tesseract is not installed.
    """
    if not is_tesseract_available():
        raise RuntimeError(
            "Tesseract is not installed on this system. "
            "Please run: sudo apt install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-mal tesseract-ocr-ara tesseract-ocr-hin"
        )

    import pytesseract

    if isinstance(image_input, (str, os.PathLike)):
        img = Image.open(image_input)
    elif isinstance(image_input, Image.Image):
        img = image_input
    else:
        raise ValueError("Invalid image input provided to OCR engine")

    processed_img = preprocess_image(img)
    tess_code = LANGUAGES.get(lang_name, {}).get("tesseract_code", "eng")

    # If Malayalam or Arabic, combination with English helps for mixed text
    ocr_lang = f"{tess_code}+eng" if tess_code != "eng" else "eng"

    try:
        text = pytesseract.image_to_string(processed_img, lang=ocr_lang)
        return text.strip()
    except Exception as e:
        logger.warning(f"Failed with combined OCR lang '{ocr_lang}', falling back to '{tess_code}': {e}")
        text = pytesseract.image_to_string(processed_img, lang=tess_code)
        return text.strip()
