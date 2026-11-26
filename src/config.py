from pathlib import Path

# Supported Languages and Mapping
LANGUAGES = {
    "English": {
        "nllb_code": "eng_Latn",
        "tesseract_code": "eng",
        "direction": "ltr",
        "sample": "Hello, welcome to document translation.",
        "font_name": "Helvetica",
        "font_path": None,
    },
    "Malayalam": {
        "nllb_code": "mal_Mlym",
        "tesseract_code": "mal",
        "direction": "ltr",
        "sample": "നമസ്കാരം, സൗജന്യ വിവർത്തനത്തിലേക്ക് സ്വാഗതം.",
        "font_name": "NotoSansMalayalam",
        "font_path": "/usr/share/fonts/truetype/noto/NotoSansMalayalam-Regular.ttf",
    },
    "Arabic": {
        "nllb_code": "arb_Arab",
        "tesseract_code": "ara",
        "direction": "rtl",
        "sample": "مرحباً بكم في خدمة الترجمة.",
        "font_name": "NotoNaskhArabic",
        "font_path": "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    },
    "Hindi": {
        "nllb_code": "hin_Deva",
        "tesseract_code": "hin",
        "direction": "ltr",
        "sample": "नमस्ते, दस्तावेज़ अनुवाद में आपका स्वागत है।",
        "font_name": "NotoSansDevanagari",
        "font_path": "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    },
    "Manglish": {
        "nllb_code": "mal_Mlym",
        "tesseract_code": "eng",
        "direction": "ltr",
        "sample": "Njan naale varam.",
        "font_name": "NotoSans",
        "font_path": "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    },
}

BASE_DIR = Path(__file__).resolve().parent.parent
CT2_MODEL_DIR = BASE_DIR / "models" / "nllb-200-600M-ct2-int8"
DEFAULT_MODEL_NAME = "facebook/nllb-200-distilled-600M"
MAX_PDF_PAGES = 500
MAX_INPUT_CHARS = 20000
