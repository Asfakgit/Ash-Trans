#!/usr/bin/env bash
# Open Ash Trans from anywhere (any Wi-Fi or mobile data) at your fixed ngrok address.
#
# One-time setup:
#   1. Free account: https://dashboard.ngrok.com/signup
#   2. ngrok config add-authtoken <your token>   (from the ngrok dashboard)
#   3. Your free fixed domain: ngrok dashboard -> Domains (e.g. my-name.ngrok-free.app)
#   4. ./run_remote.sh my-name.ngrok-free.app    (the domain is remembered after this)
#
# The login comes from auth.json; this script refuses to go public without it.
set -euo pipefail
cd "$(dirname "$0")"

PORT=7860
DOMAIN_FILE=".ngrok_domain"

if [[ $# -ge 1 ]]; then
  DOMAIN="${1#https://}"
  DOMAIN="${DOMAIN%/}"
  echo "$DOMAIN" > "$DOMAIN_FILE"
elif [[ -f "$DOMAIN_FILE" ]]; then
  DOMAIN="$(cat "$DOMAIN_FILE")"
else
  echo "Give your ngrok domain once, e.g.:  ./run_remote.sh my-name.ngrok-free.app"
  exit 1
fi

if ! command -v ngrok >/dev/null; then
  echo "ngrok is not installed: sudo snap install ngrok"
  exit 1
fi
if ! ngrok config check >/dev/null 2>&1 || ! grep -qs "authtoken" $(ngrok config check 2>/dev/null | grep -o '/[^ ]*\.yml' | head -1); then
  echo "ngrok has no account token yet. Run:  ngrok config add-authtoken <your token>"
  echo "(token: https://dashboard.ngrok.com/get-started/your-authtoken)"
  exit 1
fi
if pgrep -x ngrok >/dev/null; then
  echo "ngrok is already running (a free account allows one at a time). Stop it first:"
  echo "  pkill ngrok"
  exit 1
fi
if [[ ! -f auth.json ]]; then
  echo "auth.json is missing: it holds the login that protects the public link."
  echo 'Create it like:  {"username": "you", "password": "something-long"}'
  exit 1
fi

# Start Ash Trans if it isn't running yet
if ! ss -ltn | grep -q ":$PORT "; then
  echo "Starting Ash Trans..."
  mkdir -p data
  nohup .venv/bin/python app.py > data/server.log 2>&1 < /dev/null &
  for _ in $(seq 1 120); do
    ss -ltn | grep -q ":$PORT " && break
    sleep 1
  done
fi

# Never publish a server that opens without the login (e.g. started before auth.json)
code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/config" || true)"
if [[ "$code" == "200" ]]; then
  echo "Ash Trans is running WITHOUT a login. Stop it and run this script again:"
  echo "  kill \$(ss -ltnp | grep ':$PORT ' | grep -o 'pid=[0-9]*' | cut -d= -f2)"
  exit 1
fi

echo
echo "Ash Trans is online at:  https://$DOMAIN"
echo "Enter that address in the Android app. Keep this window open (Ctrl+C stops the link)."
echo
exec ngrok http --url="https://$DOMAIN" "$PORT"
