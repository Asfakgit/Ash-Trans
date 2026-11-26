# AshTrans: Text & PDF Translator

A free, open-source translator for **English, Malayalam (മലയാളം), Tamil (தமிழ்), Kannada (ಕನ್ನಡ),
Arabic (العربية) and Hindi (हिन्दी)**,
plus **Manglish** (Malayalam typed in English letters). Everything runs on your own computer.
Built with **Meta NLLB-200** (`facebook/nllb-200-distilled-600M`, run with CTranslate2 int8),
**Tesseract OCR**, **PyMuPDF** and **Gradio**. Also available as an **Android app** (see `mobile/`).

---

## Features
- **Text**: translate between any two of the seven languages; Arabic is shown right to left.
- **PDF, same layout as the original**: only the words change. Tables, columns, photos, borders and
  cell shading stay where they are, and each translation is fitted into its own cell.
  - Bilingual forms (e.g. "अनुक्रमांक / Roll Number") are translated once, from the source-language copy.
  - Dates, IDs, phone numbers, URLs, e-mails and fill-in blanks are kept exactly as written.
  - Scanned pages are read with Tesseract OCR and the text is replaced on top of the scan.
  - Text that is part of a picture (logos, decorative borders) is not translated.
- **PDF, simple text**: a clean text-only PDF of the translation.
- **Split PDF**: extract page ranges into separate files or one merged PDF.
- **Fast**: translations are cached on disk (repeat text is instant), pages are translated in
  batches, and a length cap stops the model from looping on odd input.

---

## System Prerequisites

### 1. Install Tesseract OCR & Language Packs (Ubuntu/Debian)
```bash
sudo apt update
sudo apt install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-mal tesseract-ocr-ara tesseract-ocr-hin \
    tesseract-ocr-tam tesseract-ocr-kan
```

### 2. Noto Fonts
Used to draw Malayalam, Tamil, Kannada, Hindi and Arabic in translated PDFs:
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
Open your browser at `http://localhost:7860`. Other devices on your Wi-Fi (and the Android app)
can use `http://<this-computer's-IP>:7860`.

### 3. Tests and benchmark
```bash
python -m unittest discover -s tests
python benchmark.py some.pdf --pages 10      # pages per minute on this machine
```

---

## Project Structure
```
Ash Trans/
├── app.py                 # Gradio web UI: layout and event handling
├── benchmark.py           # PDF translation speed benchmark
├── requirements.txt       # Python dependencies
├── ui/
│   ├── styles.css         # Theme: light/dark tokens, mobile-first layout
│   └── app.js             # Theme toggle, copy, Ctrl+Enter, char counter
├── assets/
│   ├── logo_hd.png        # High-res source logo
│   └── icons/             # Favicons, PWA icons, in-app logos, og-image
├── fonts/                 # Noto fonts used in translated PDFs
├── models/                # NLLB-200 600M converted to CTranslate2 int8
├── src/
│   ├── config.py          # Languages, model paths, limits
│   ├── translator.py      # CTranslate2 engine: batching, cache, Manglish hooks
│   ├── cache.py           # SQLite cache of translated sentences (data/)
│   ├── text_utils.py      # Sentence splitting, input normalisation, output clean-up
│   ├── transliteration.py # Manglish <-> Malayalam
│   ├── pdf_layout.py      # Layout-preserving page translation (cells, bilingual labels, fitting)
│   ├── pdf_processor.py   # Streams a whole PDF through pdf_layout, page windows, saving
│   ├── ocr.py             # Tesseract helpers
│   └── exporter.py        # "Simple text PDF" output with shaped Indic/Arabic text
├── tests/                 # Unit tests (text utils, PDF layout)
└── mobile/                # Android app (Capacitor); see mobile/README.md
```
