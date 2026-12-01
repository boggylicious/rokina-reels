#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi

PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

SERVER_PID=""
cleanup() {
  if [ -n "${SERVER_PID}" ]; then
    kill "${SERVER_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# Start backend if not already running
if ! curl -fsS "${URL}/api/defaults" >/dev/null 2>&1; then
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT}" >/tmp/rokina-reels.log 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 1 40); do
    if curl -fsS "${URL}/api/defaults" >/dev/null 2>&1; then
      break
    fi
    sleep 0.15
  done
fi

# Launch in standalone desktop app window (no tabs or address bar)
APP_PROFILE="${HOME}/.cache/rokina-reels-app"
mkdir -p "${APP_PROFILE}"

if command -v brave-browser >/dev/null 2>&1; then
  brave-browser \
    --app="${URL}" \
    --class="rokina-reels" \
    --user-data-dir="${APP_PROFILE}" \
    --window-size=1380,920 \
    --no-first-run \
    --no-default-browser-check \
    >/dev/null 2>&1
elif command -v google-chrome >/dev/null 2>&1; then
  google-chrome \
    --app="${URL}" \
    --class="rokina-reels" \
    --user-data-dir="${APP_PROFILE}" \
    --window-size=1380,920 \
    >/dev/null 2>&1
else
  xdg-open "${URL}" >/dev/null 2>&1 &
  if [ -n "${SERVER_PID}" ]; then
    wait "${SERVER_PID}"
  fi
fi
