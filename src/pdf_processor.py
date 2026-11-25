import io
import logging
from typing import Callable, Optional
from PIL import Image
from src.config import MAX_PDF_PAGES
from src.text_utils import clean_extracted_text
from src.ocr import extract_text_from_image, is_tesseract_available

logger = logging.getLogger(__name__)

def extract_text_from_pdf(
    pdf_path: str,
    src_lang: str,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> str:
    """
    Extract text from PDF:
    1. First attempts native text extraction (for digital PDFs).
    2. If a page contains insufficient digital text, falls back to rendering page as image + Tesseract OCR.
    """
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    total_pages = min(len(doc), MAX_PDF_PAGES)
    extracted_pages = []

    for page_idx in range(total_pages):
        page_num = page_idx + 1
        if progress_callback:
            progress = page_num / total_pages
            progress_callback(progress, f"Reading PDF page {page_num} of {total_pages}...")

        page = doc[page_idx]
        native_text = page.get_text().strip()

        # If page has sufficient digital text, use it
        if len(native_text) > 40:
            extracted_pages.append(native_text)
        else:
            # Scanned page fallback: Render page to high-res pixmap (150 DPI)
            if is_tesseract_available():
                pix = page.get_pixmap(dpi=150)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                ocr_text = extract_text_from_image(img, lang_name=src_lang)
                extracted_pages.append(ocr_text if ocr_text else native_text)
            else:
                extracted_pages.append(native_text)

    doc.close()
    combined_text = "\n\n--- Page Break ---\n\n".join([p for p in extracted_pages if p.strip()])
    return clean_extracted_text(combined_text)
