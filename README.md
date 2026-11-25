# Ash Trans: Free PDF & Image Translator

A free, open-source multilingual translation application supporting **English, Malayalam (മലയാളം), Arabic (العربية), and Hindi (हिन्दी)**.
Built with **Meta NLLB-200** (`facebook/nllb-200-distilled-600M`), **Tesseract OCR**, **PyMuPDF**, and **Gradio**.

---

## Features
- **4 Languages, 12 Translation Directions**: High-quality translation between English, Malayalam, Arabic, and Hindi.
- **Multimodal Extraction**:
  - Direct digital text extraction from PDFs.
  - OCR fallback for scanned PDFs and photos (PNG, JPG, WEBP).
  - Preprocessing pipeline (grayscale, contrast boost, unsharp masking) tuned for Malayalam & Arabic scripts.
- **Smart Sentence Chunking**: Punctuation-aware sentence splitting (`.` in English/Malayalam, `।` in Hindi, `؟` in Arabic) for optimal NLLB-200 translation without truncation.
- **Automatic RTL Text Layout**: Native right-to-left UI direction for Arabic.
- **Formatted Export**: Instant download as `.txt` or `.pdf` with correct embedded Noto fonts (`NotoSansMalayalam`, `NotoNaskhArabic`, `NotoSansDevanagari`) and Arabic glyph reshaping (`arabic-reshaper` + `python-bidi`).

---

## System Prerequisites

### 1. Install Tesseract OCR & Language Packs (Ubuntu/Debian)
```bash
sudo apt update
sudo apt install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-mal tesseract-ocr-ara tesseract-ocr-hin
```

### 2. Verify Noto Fonts
Noto fonts ensure PDF export renders Indic and Arabic scripts accurately:
```bash
sudo apt install -y fonts-noto-core fonts-noto-extra
```

---

## Installation & Running

### 1. Create Virtual Environment & Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Launch the Application
```bash
python3 app.py
```
Open your browser at `http://localhost:7860`.

---

## Project Structure
```
Ash Trans/
├── app.py                 # Gradio Web UI & Event Handling
├── requirements.txt       # Python dependencies
├── README.md              # Documentation & Setup Guide
└── src/
    ├── __init__.py
    ├── config.py          # Language codes, font paths, model defaults
    ├── text_utils.py      # Punctuation-aware sentence splitting & text cleaning
    ├── translator.py      # Meta NLLB-200 model loader & chunked translation
    ├── ocr.py             # Tesseract OCR & image enhancement pipeline
    ├── pdf_processor.py   # PyMuPDF digital reader + scanned page OCR fallback
    └── exporter.py        # PDF & TXT generation with Noto fonts & RTL reshaping
```
