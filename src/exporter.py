import os
import tempfile
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from src.config import LANGUAGES

_REGISTERED_FONTS = set()

def register_font_if_needed(lang_name: str) -> str:
    """Register custom TTF font for Malayalam, Arabic, or Hindi if available on system."""
    lang_info = LANGUAGES.get(lang_name, {})
    font_name = lang_info.get("font_name", "Helvetica")
    font_path = lang_info.get("font_path")

    if font_path and os.path.exists(font_path) and font_name not in _REGISTERED_FONTS:
        try:
            pdfmetrics.registerFont(TTFont(font_name, font_path))
            _REGISTERED_FONTS.add(font_name)
        except Exception as e:
            return "Helvetica"

    return font_name if font_name in _REGISTERED_FONTS else "Helvetica"

def reshape_text_for_rendering(text: str, lang_name: str) -> str:
    """Apply Arabic text reshaping and bi-directional algorithm for correct RTL rendering."""
    if lang_name == "Arabic":
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display

            reshaped = arabic_reshaper.reshape(text)
            return get_display(reshaped)
        except Exception:
            return text
    return text

def create_translated_pdf(text: str, target_lang: str) -> str:
    """Generate a clean downloadable PDF containing the translated text."""
    temp_pdf = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    temp_pdf.close()

    font_name = register_font_if_needed(target_lang)
    alignment = 2 if LANGUAGES.get(target_lang, {}).get("direction") == "rtl" else 0  # 2 = Right, 0 = Left

    doc = SimpleDocTemplate(
        temp_pdf.name,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40,
    )

    styles = getSampleStyleSheet()
    content_style = ParagraphStyle(
        "TranslatedContent",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=12,
        leading=18,
        alignment=alignment,
    )

    story = []
    paragraphs = text.split("\n")
    for para in paragraphs:
        para_clean = para.strip()
        if not para_clean:
            story.append(Spacer(1, 10))
            continue

        rendered_text = reshape_text_for_rendering(para_clean, target_lang)
        # Escape XML entities for ReportLab Paragraph
        safe_text = rendered_text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        story.append(Paragraph(safe_text, content_style))
        story.append(Spacer(1, 8))

    doc.build(story)
    return temp_pdf.name

def create_translated_txt(text: str) -> str:
    """Generate a downloadable UTF-8 TXT file with the translation."""
    temp_txt = tempfile.NamedTemporaryFile(delete=False, suffix=".txt", mode="w", encoding="utf-8")
    temp_txt.write(text)
    temp_txt.close()
    return temp_txt.name
