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
- **Phone**: an Android app opens your Ash Trans from any Wi-Fi or mobile data.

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
Your PC is the server, so it **must stay on and awake**.

- **Same Wi-Fi as the PC:** in the app, enter `http://<PC's IP address>:7860`
  (Windows: run `ipconfig` and use the "IPv4 Address"; Linux: `hostname -I`).
- **Anywhere (mobile data, any Wi-Fi):** **Tailscale Funnel** gives your PC a free, fixed
  `https://` address, for example `https://your-pc.your-tailnet.ts.net`. Only the PC needs Tailscale;
  the phone just opens the address. **Anyone with the address can use it**, unless you add a login (step 5).

### 1. Install Tailscale on the PC (one time)

**Windows:** install Tailscale from https://tailscale.com/download/windows and sign in
(a Google account is fine). It starts with Windows by itself.

**Linux:**

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --operator="$USER"     # open the link it prints and sign in
```

### 2. Put Ash Trans online

**Windows:** double-click **`start_remote.bat`**. **Linux:** run `./run_remote.sh`.

It starts Ash Trans, turns Funnel on and shows your address.
The **first time**, it shows a link to allow Funnel on your Tailscale account: open it and click
**Enable** (the script then continues by itself).

Funnel stays on, also after a restart. To take Ash Trans off the internet:
`tailscale funnel --https=443 off`.

**Start Ash Trans by itself:**

- Windows: press **Win+R**, type `shell:startup`, press Enter, and put a **shortcut** to
  `start_ashtrans.bat` in the folder that opens (it starts when you log in).
- Linux: install the background service once (it also starts at boot, before you log in):

  ```bash
  mkdir -p ~/.config/systemd/user
  cp deploy/ashtrans.service ~/.config/systemd/user/   # edit the folder path inside if yours differs
  systemctl --user daemon-reload
  systemctl --user enable --now ashtrans.service
  sudo loginctl enable-linger "$USER"
  ```

### 3. Keep the PC awake

Windows: **Settings → System → Power → Screen and sleep → "When plugged in, put my device to sleep
after": Never**. Linux: **Settings → Power → Automatic Suspend: Off** (at least "When Plugged In").
On a laptop, closing the lid usually puts it to sleep, so leave it open.

### 4. On the phone

Open `https://…ts.net/apk` on the phone to download the Android app (set up by `run_remote.sh` on
Linux, once the APK is built; see `mobile/README.md`). Install it, open it and, if it asks, enter your
`https://…ts.net` address. The address also works in any browser.

### 5. Optional: add a login

Without a login, anyone who finds the address can use Ash Trans on your PC. To ask for a username and
password, create a file named **`auth.json`** in the Ash Trans folder and restart Ash Trans:

```json
{"username": "your-name", "password": "a-long-password"}
```

This file is never uploaded to GitHub. Delete or rename it and restart to remove the login again.

> **Private alternative:** skip Funnel and install the Tailscale app on the
> phone too, signed in with the same account. Then use `http://<PC's Tailscale IP>:7860`
> (`tailscale ip -4` on the PC); only your own devices can open it.

---

## Everyday use

| I want to… | Windows | Linux |
|---|---|---|
| Use it on this PC | double-click `start_ashtrans.bat` | `.venv/bin/python app.py` |
| Use it from my phone anywhere | double-click `start_remote.bat` | `./run_remote.sh` (once; then the service keeps it online) |
| Stop it | close its window(s) | Ctrl+C, or `systemctl --user stop ashtrans` |
| Get the latest version | `git pull`, then start again | `git pull`, then restart |
| Add or change the login | edit `auth.json`, then start again | edit `auth.json`, then `systemctl --user restart ashtrans` |
| Take it off the internet | `tailscale funnel --https=443 off` | `tailscale funnel --https=443 off` |

Open Ash Trans at **http://localhost:7860** on the PC.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Translation model not found" | Do [Step 4](#step-4-create-the-translation-model-one-time-about-600-mb). |
| `DLL load failed` when starting (Windows) | Install the Microsoft Visual C++ Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe |
| `py` is not recognized (Windows) | Reinstall Python and tick "Add python.exe to PATH", then open a new Command Prompt. |
| Phone says "Can't reach the server" | Check the address in the app; make sure Ash Trans is running, the PC is awake and signed in to Tailscale, and `tailscale funnel status` says "Funnel on". On the same Wi-Fi, allow Python in Windows Firewall. |
| "Funnel is not enabled on your tailnet" | Open the link it shows, click **Enable**, then run `start_remote.bat` / `./run_remote.sh` again. |
| Scanned PDFs come out untranslated | Tesseract or its language data is missing: reinstall it with the languages ticked (Windows) or install `tesseract-ocr-<lang>` (Linux). |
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
├── start_remote.bat       # Windows: Ash Trans + public https link (Tailscale Funnel)
├── run_remote.sh          # Linux: Ash Trans + public https link (Tailscale Funnel)
├── deploy/                # Linux systemd user service (background + start at boot)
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
