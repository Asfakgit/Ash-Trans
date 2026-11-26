# Ash Trans: Text, PDF & Image Translator

A free translator for **English, Malayalam (മലയാളം), Tamil (தமிழ்), Kannada (ಕನ್ನಡ), Hindi (हिन्दी)
and Arabic (العربية)**, plus **Manglish** (Malayalam typed in English letters).
Everything runs on your own computer; your phone can use it too (Android app).

Built with **Meta NLLB-200** (run with CTranslate2), **Tesseract OCR**, **PyMuPDF** and **Gradio**.

**Contents:** [Features](#features) ·
[Set up on Windows](#set-up-on-windows) · [Set up on Linux](#set-up-on-linux-ubuntu) ·
[Use it from your phone](#use-it-from-your-phone-any-wi-fi-or-mobile-data) ·
[Everyday use](#everyday-use) · [Troubleshooting](#troubleshooting) · [For developers](#for-developers)

---

## Features

- **Text**: translate between any two of the seven languages (Arabic is shown right to left).
- **PDF, same layout**: only the words change; tables, columns, photos and borders stay in place.
  Lists and paragraphs keep one readable text size, and text never overlaps.
  Scanned pages are read with OCR.
- **PDF, simple text**: a clean text-only PDF of the translation.
- **Split PDF**: pick page ranges, get separate PDFs or one merged PDF.
- **Image to PDF**: JPG, PNG, WEBP, BMP, GIF, TIFF and iPhone HEIC photos into one or many PDFs.
- **Phone**: an Android app opens your Ash Trans from any Wi-Fi or mobile data (with a password).

---

## Set up on Windows

You do this **once**. It takes about 20–30 minutes (mostly downloads).

### Step 1: Install the programs

Download and install these three programs:

| Program | Where | During installation |
|---|---|---|
| **Python 3.12** | https://www.python.org/downloads/windows/ (64-bit installer) | Tick **"Add python.exe to PATH"** |
| **Git** | https://git-scm.com/download/win | Keep the default options |
| **Tesseract OCR** (reads scanned pages) | https://github.com/UB-Mannheim/tesseract/wiki (64-bit installer) | Under **Additional language data**, tick **Malayalam, Hindi, Arabic, Tamil, Kannada** |

### Step 2: Download Ash Trans

Open **Command Prompt** (press the Windows key, type `cmd`, press Enter) and run:

```bat
cd %USERPROFILE%
git clone https://github.com/Asfakgit/Ash-Trans.git "Ash Trans"
cd "Ash Trans"
```

Ash Trans is now in `C:\Users\<your name>\Ash Trans`. Run all following commands **in that folder**.

### Step 3: Install the Python packages

```bat
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
```

### Step 4: Create the translation model (one time, about 600 MB)

The model is not stored on GitHub; these commands download and convert it.
PyTorch is only needed for this step and is removed afterwards.

```bat
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\ct2-transformers-converter --model facebook/nllb-200-distilled-600M --output_dir models\nllb-200-600M-ct2-int8 --quantization int8
.venv\Scripts\python -m pip uninstall -y torch
```

When it finishes, the folder `models\nllb-200-600M-ct2-int8` contains `model.bin`.

### Step 5: Start Ash Trans

Double-click **`start_ashtrans.bat`** in the Ash Trans folder.

- The first start downloads a small file from the internet, so wait until the window says
  `Running on local URL: http://0.0.0.0:7860`.
- Open **http://localhost:7860** in your browser.
- If Windows Firewall asks, click **Allow** (for private networks), so phones on your Wi-Fi can connect.
- Closing the window stops Ash Trans.

That's it for using it on this PC. To use it from your phone anywhere, continue with
[Use it from your phone](#use-it-from-your-phone-any-wi-fi-or-mobile-data).

---

## Set up on Linux (Ubuntu)

```bash
# 1. Programs: OCR with language packs, Python tools, Git
sudo apt update
sudo apt install -y git python3-venv tesseract-ocr tesseract-ocr-eng tesseract-ocr-mal \
    tesseract-ocr-ara tesseract-ocr-hin tesseract-ocr-tam tesseract-ocr-kan

# 2. Download Ash Trans
git clone https://github.com/Asfakgit/Ash-Trans.git "$HOME/ASH/Ash Trans"
cd "$HOME/ASH/Ash Trans"

# 3. Python packages
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 4. Translation model (one time, about 600 MB)
.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/bin/ct2-transformers-converter --model facebook/nllb-200-distilled-600M \
    --output_dir models/nllb-200-600M-ct2-int8 --quantization int8
.venv/bin/pip uninstall -y torch

# 5. Start (open http://localhost:7860; Ctrl+C stops it)
.venv/bin/python app.py
```

---

## Use it from your phone (any Wi-Fi or mobile data)

The phone app does not translate by itself: it opens Ash Trans running on your PC.

- **Same Wi-Fi as the PC:** in the app, enter `http://<PC's IP address>:7860`
  (Windows: run `ipconfig` and use the "IPv4 Address"; Linux: `hostname -I`).
- **Any network (mobile data, other Wi-Fi):** set up a fixed internet address with ngrok
  and protect it with a password, as below. Your **PC must stay on and awake**.

### 1. Create the login (password)

Create a file named **`auth.json`** in the Ash Trans folder with this content
(choose your own password):

```json
{"username": "ashfak", "password": "your-password-here"}
```

On Windows: `notepad auth.json` in the Ash Trans folder, paste, save.
This file is never uploaded to GitHub. Without it, Ash Trans opens without a login.

### 2. Get your free ngrok address (one time)

1. Sign up at https://dashboard.ngrok.com/signup
2. Install ngrok: Windows `winget install ngrok.ngrok` · Linux `sudo snap install ngrok`
3. Copy your token from https://dashboard.ngrok.com/get-started/your-authtoken and run:
   ```
   ngrok config add-authtoken YOUR_TOKEN
   ```
4. Your free fixed address is shown at https://dashboard.ngrok.com/domains
   (for example `unopposed-reusable-dictate.ngrok-free.dev`).

### 3. Start the public link

**Windows:** the first time, in Command Prompt in the Ash Trans folder:

```bat
start_remote.bat unopposed-reusable-dictate.ngrok-free.dev
```

After that, just double-click **`start_remote.bat`** (it remembers the address). It starts
Ash Trans too. Keep its window open; closing it turns the link off.

To start it automatically when you log in to Windows: press **Win+R**, type `shell:startup`,
press Enter, and put a **shortcut** to `start_remote.bat` in the folder that opens.

**Linux:** `./run_remote.sh unopposed-reusable-dictate.ngrok-free.dev` (keep the terminal open), or
run it in the background and at every login with the service files in `deploy/`:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/ashtrans.service deploy/ashtrans-remote.service ~/.config/systemd/user/
#   (edit the folder path / address inside those two files if yours differ)
systemctl --user daemon-reload
systemctl --user enable --now ashtrans.service ashtrans-remote.service
sudo loginctl enable-linger "$USER"     # optional: start at boot, before you log in
```

### 4. Keep the PC awake

Windows: **Settings → System → Power → Screen and sleep → "When plugged in, put my device to sleep
after": Never**. Linux: **Settings → Power → Automatic Suspend: Off**.

### 5. On the phone

Install the Ash Trans APK (built from `mobile/`, see `mobile/README.md`), open it, enter
`https://<your ngrok address>` and sign in with your username and password.

> A free ngrok address can be online from **one PC at a time**. Turn the link off on the old PC
> (close the `start_remote.bat` window, or `systemctl --user disable --now ashtrans-remote` on Linux)
> before starting it on another.

---

## Everyday use

| I want to… | Windows | Linux |
|---|---|---|
| Use it on this PC | double-click `start_ashtrans.bat` | `.venv/bin/python app.py` |
| Use it from my phone anywhere | double-click `start_remote.bat` | `./run_remote.sh` (or the services) |
| Stop it | close its window(s) | Ctrl+C, or `systemctl --user stop ashtrans ashtrans-remote` |
| Get the latest version | `git pull`, then start again | `git pull`, then restart |
| Change the password | edit `auth.json`, then start again | edit `auth.json`, then restart |

Open Ash Trans at **http://localhost:7860** on the PC.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Translation model not found" | Do [Step 4](#step-4-create-the-translation-model-one-time-about-600-mb). |
| `DLL load failed` when starting (Windows) | Install the Microsoft Visual C++ Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe |
| `py` is not recognized (Windows) | Reinstall Python and tick "Add python.exe to PATH", then open a new Command Prompt. |
| Phone says "Can't reach the server" | Check the address in the app; make sure Ash Trans (and `start_remote.bat` for the public link) is running and the PC is awake. On the same Wi-Fi, allow Python in Windows Firewall. |
| Scanned PDFs come out untranslated | Tesseract or its language data is missing: reinstall it with the languages ticked (Windows) or install `tesseract-ocr-<lang>` (Linux). |
| "ngrok is already running" | Close the other ngrok window (Windows) or `pkill ngrok` (Linux); a free account allows one at a time. |
| Translation is slow | Normal on older CPUs: about 1–3 pages per minute for dense pages. Repeated text is instant (cached). |

---

## For developers

### Tests and benchmark

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python benchmark.py some.pdf --pages 10      # pages per minute on this machine
```

In `src/pdf_layout.py`: `DEBUG_LAYOUT = True` draws a red box around every detected text box;
`GROW_INTO_FREE_SPACE = False` keeps every translation strictly inside its original box.

### Project structure

```
Ash Trans/
├── app.py                 # Gradio web UI: layout, events, optional login (auth.json)
├── start_ashtrans.bat     # Windows: start Ash Trans
├── start_remote.bat       # Windows: Ash Trans + public ngrok link
├── run_remote.sh          # Linux: Ash Trans + public ngrok link
├── deploy/                # Linux systemd user services (background + start at login)
├── benchmark.py           # PDF translation speed benchmark
├── requirements.txt       # Python packages
├── ui/                    # styles.css (light/dark theme), app.js (browser helpers)
├── assets/                # logo and icons
├── fonts/                 # Noto fonts for translated PDFs (SIL Open Font License, see OFL.txt)
├── models/                # NLLB-200 600M as CTranslate2 int8 (created in setup, not in git)
├── src/
│   ├── config.py          # Languages, model paths, limits
│   ├── translator.py      # CTranslate2 engine: batching, cache, Manglish
│   ├── cache.py           # SQLite cache of translated sentences (data/)
│   ├── text_utils.py      # Sentence splitting, clean-up
│   ├── transliteration.py # Manglish <-> Malayalam
│   ├── pdf_layout.py      # Same-layout page translation (columns, lists, fitting, no overlaps)
│   ├── pdf_processor.py   # Streams a whole PDF through pdf_layout
│   ├── image_to_pdf.py    # Image to PDF conversion
│   ├── ocr.py             # Tesseract helpers (finds Tesseract on Windows too)
│   └── exporter.py        # "Simple text PDF" output
├── tests/                 # Unit tests
└── mobile/                # Android app (Capacitor); see mobile/README.md
```
