# AshTrans for Android

A Capacitor app that opens your AshTrans server on your phone. The translation model and OCR
need a computer (about 1 GB of model files), so the app connects to AshTrans running on your PC
or on a server. Text, PDF and Split PDF all work as in the browser. Downloads are saved to the
phone's **Downloads** folder.

## 1. Start the server

On the computer, from the project folder:

```bash
source .venv/bin/activate
python3 app.py            # listens on 0.0.0.0:7860
```

Find the computer's address on your Wi-Fi (for example `hostname -I` on Linux). The phone must
be on the same Wi-Fi network. If the phone can't connect, allow port 7860 through the firewall
(for example `sudo ufw allow 7860/tcp`).

**Away from home (mobile data, any Wi-Fi):** put the PC online with Tailscale Funnel (see the main
README, "Use it from your phone") and use its `https://…ts.net` address, for example
`https://your-pc.your-tailnet.ts.net` (`./run_remote.sh` prints it). The APK can be downloaded from the same address plus `/apk`.

## 2. Install the app

The ready-built debug APK is at `dist/AshTrans-debug.apk`.

- With USB debugging on: `adb install -r dist/AshTrans-debug.apk`
- Or copy the file to the phone and open it (allow "install unknown apps" when asked).

On first launch, enter the server address, for example `http://192.168.1.10:7860`. The app
remembers it and opens AshTrans directly next time.

**Change server:** press Back inside AshTrans to return to the start screen, then tap
**Change server**. If the server stops, the app shows the start screen with a retry button.

## 3. Rebuild

Needs Node 18+, Java 21 and the Android SDK (`~/Android/Sdk` is used if `ANDROID_HOME` is not set).

```bash
cd mobile
npm install
npm run build:debug                       # -> dist/AshTrans-debug.apk
ASHTRANS_SERVER_URL=http://192.168.1.10:7860 npm run build:debug   # pre-fill the address
```

## Icons and splash screen

All launcher icons (legacy, round, adaptive), splash screens and the 512 px store icon are
generated from `../assets/logo_hd.png`:

```bash
npm run icons          # runs scripts/generate_icons.py with the project's venv
npm run build:debug
```

`resources/icon-contact-sheet.png` shows the icon under the different launcher masks.

## What's in here

| Path | Purpose |
| --- | --- |
| `www/index.html` | Start screen: server address, connection check, retry |
| `www/offline.html` | Shown by Capacitor when the server can't be reached |
| `capacitor.config.json` | App id `com.ashtrans.app`; lets the app open any http/https server inside the app |
| `android/app/src/main/java/com/ashtrans/app/MainActivity.java` | Downloads, Back button, splash screen |
| `scripts/generate_icons.py` | Icons and splash screens from the logo |
| `scripts/build-debug.mjs` | Sync + Gradle build + copy APK to `dist/` |

For a Play Store release you need a signed release build (`./gradlew bundleRelease` with your
keystore) and, ideally, an HTTPS server address.
