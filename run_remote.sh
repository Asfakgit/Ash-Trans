#!/usr/bin/env bash
# Open Ash Trans from any phone or browser, anywhere, at a fixed https address (Tailscale Funnel).
# The phone needs no extra app. Anyone with the link can use it, unless you add a login (auth.json).
#
# One-time setup (see README, "Use it from your phone"):
#   curl -fsSL https://tailscale.com/install.sh | sh
#   sudo tailscale up --operator="$USER"      (sign in in the browser)
#   Optional login: auth.json with {"username": "...", "password": "..."}
# The first run may print a link to allow Funnel on your Tailscale account: open it, click Enable.
#
# Funnel stays on (also after a reboot) until:  tailscale funnel --https=443 off
set -euo pipefail
cd "$(dirname "$0")"

PORT=7860

if ! command -v tailscale >/dev/null; then
  echo "Tailscale is not installed. Run:"
  echo "  curl -fsSL https://tailscale.com/install.sh | sh"
  echo "  sudo tailscale up --operator=\"\$USER\""
  exit 1
fi
if [[ -z "$(tailscale ip -4 2>/dev/null | head -1)" ]]; then
  echo "Tailscale is not signed in. Run:  sudo tailscale up --operator=\"\$USER\""
  exit 1
fi

# Start Ash Trans if it isn't running yet (as the background service if it is installed)
if ! ss -ltn | grep -q ":$PORT "; then
  echo "Starting Ash Trans..."
  if systemctl --user cat ashtrans.service >/dev/null 2>&1; then
    systemctl --user start ashtrans.service
  else
    mkdir -p data
    nohup .venv/bin/python app.py > data/server.log 2>&1 < /dev/null &
  fi
  for _ in $(seq 1 120); do
    ss -ltn | grep -q ":$PORT " && break
    sleep 1
  done
fi
if ! ss -ltn | grep -q ":$PORT "; then
  echo "Ash Trans did not start. See: journalctl --user -u ashtrans  (or data/server.log)"
  exit 1
fi

# If a login is set up, never publish a server that started without it
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/config" || true)"
if [[ -f auth.json && "$code" == "200" ]]; then
  echo "Ash Trans is running WITHOUT a login. Restart it so it reads auth.json, then run this again:"
  echo "  systemctl --user restart ashtrans    (or stop app.py and start it again)"
  exit 1
fi

tailscale funnel --bg "$PORT" >/dev/null
APK="mobile/dist/AshTrans-debug.apk"
[[ -f "$APK" ]] && tailscale funnel --bg --set-path=/apk "http://127.0.0.1:$PORT/gradio_api/file=$APK" >/dev/null
URL="$(tailscale funnel status 2>/dev/null | grep -m1 -o '^https://[^ ]*' || true)"

echo
echo "Ash Trans is online at:  ${URL:-https://<this PC>.<your tailnet>.ts.net}"
[[ -f "$APK" ]] && echo "Android app download:    ${URL:-https://<this PC>.<your tailnet>.ts.net}/apk"
if [[ -f auth.json ]]; then
  echo "Open it in the phone app or any browser and sign in with the login from auth.json."
else
  echo "Open it in the phone app or any browser. There is no login: anyone with the link can use it."
fi
echo "It stays online while this PC is on and awake; you can close this terminal."
