from pathlib import Path

# Supported Languages and Mapping
LANGUAGES = {
    "English": {
        "nllb_code": "eng_Latn",
        "tesseract_code": "eng",
        "direction": "ltr",
        "sample": "Hello, welcome to free document translation.",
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
        "sample": "مرحباً بكم في خدمة الترجمة المجانية.",
        "font_name": "NotoNaskhArabic",
        "font_path": "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    },
    "Hindi": {
        "nllb_code": "hin_Deva",
        "tesseract_code": "hin",
        "direction": "ltr",
        "sample": "नमस्ते, निःशुल्क दस्तावेज़ अनुवाद में आपका स्वागत है।",
        "font_name": "NotoSansDevanagari",
        "font_path": "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    },
}

DEFAULT_MODEL_NAME = "facebook/nllb-200-distilled-600M"
MAX_PDF_PAGES = 15
MAX_INPUT_CHARS = 10000
