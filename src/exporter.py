import sys
import tempfile
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_FONTS_DIR = BASE_DIR / "fonts"
SYSTEM_FONTS_DIR = Path("/usr/share/fonts/truetype/noto")

FONT_FILENAMES = {
    "English": "NotoSans-Regular.ttf",
    "Malayalam": "NotoSansMalayalam-Regular.ttf",
    "Arabic": "NotoNaskhArabic-Regular.ttf",
    "Hindi": "NotoSansDevanagari-Regular.ttf",
    "Tamil": "NotoSansTamil-Regular.ttf",
    "Kannada": "NotoSansKannada-Regular.ttf",
    "Manglish": "NotoSans-Regular.ttf",
}

FONT_FAMILY_NAMES = {
    "English": "NotoSans",
    "Malayalam": "NotoSansMalayalam",
    "Arabic": "NotoNaskhArabic",
    "Hindi": "NotoSansDevanagari",
    "Tamil": "NotoSansTamil",
    "Kannada": "NotoSansKannada",
    "Manglish": "NotoSans",
}

def resolve_font_path(filename: str) -> Optional[str]:
    """Look for font in local 'fonts' folder first, then in /usr/share/fonts/truetype/noto."""
    local_path = LOCAL_FONTS_DIR / filename
    if local_path.is_file():
        return str(local_path)

    system_path = SYSTEM_FONTS_DIR / filename
    if system_path.is_file():
        return str(system_path)

    return None

def create_translated_pdf(text: str, target_lang: str, filename: str = "translation.pdf") -> Optional[str]:
    """
    Generate a high-quality PDF containing the translated text using fpdf2 and uharfbuzz.
    - Enables text shaping for complex Indic/Arabic scripts and RTL rendering
    - A4 page, 18 mm margins, auto page break, font size 12, line height 8
    - Noto font per language with NotoSans fallback for English/digits
    - Saved with given filename (default 'translation.pdf')
    """
    if not text or not text.strip():
        return None

    try:
        from fpdf import FPDF

        pdf = FPDF(orientation="portrait", unit="mm", format="A4")
        pdf.set_margin(18)
        pdf.set_auto_page_break(True, margin=18)
        pdf.set_text_shaping(True)

        # 1. Resolve primary font for target language
        primary_filename = FONT_FILENAMES.get(target_lang, "NotoSans-Regular.ttf")
        primary_font_path = resolve_font_path(primary_filename)
        primary_font_name = FONT_FAMILY_NAMES.get(target_lang, "NotoSans")

        if not primary_font_path:
            raise FileNotFoundError(
                f"Required font '{primary_filename}' not found in '{LOCAL_FONTS_DIR}' or '{SYSTEM_FONTS_DIR}'."
            )

        pdf.add_font(primary_font_name, "", primary_font_path)

        # 2. Resolve and register fallback font (NotoSans) for non-Latin scripts
        fallback_path = resolve_font_path("NotoSans-Regular.ttf")
        if target_lang in ("Malayalam", "Arabic", "Hindi", "Tamil", "Kannada") and fallback_path:
            pdf.add_font("NotoSans", "", fallback_path)
            pdf.set_fallback_fonts(["NotoSans"])

        pdf.add_page()
        pdf.set_font(primary_font_name, size=12)

        # Right-align Arabic; left-align others
        alignment = "R" if target_lang == "Arabic" else "L"
        line_height = 8

        # Keep paragraph breaks from translated text
        paragraphs = text.split("\n")
        for para in paragraphs:
            para_clean = para.strip()
            if not para_clean:
                pdf.ln(line_height / 2)
            else:
                pdf.multi_cell(0, line_height, para_clean, align=alignment)
                pdf.ln(2)

        # Save to temp directory ensuring filename matches requested filename
        out_dir = Path(tempfile.mkdtemp())
        out_pdf_path = out_dir / filename
        pdf.output(str(out_pdf_path))

        return str(out_pdf_path)

    except Exception as e:
        print(f"\n[ERROR] Failed to generate {filename}: {e}\n", file=sys.stderr)
        logger.error(f"Failed to generate {filename}: {e}", exc_info=True)
        return None
