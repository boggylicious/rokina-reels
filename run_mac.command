#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  ./install_mac.sh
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

APP_PROFILE="${HOME}/Library/Caches/rokina-reels-app"
mkdir -p "${APP_PROFILE}"

BRAVE="/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

if [ -x "${BRAVE}" ]; then
  "${BRAVE}" --app="${URL}" --user-data-dir="${APP_PROFILE}" --window-size=1380,920 --no-first-run --no-default-browser-check >/dev/null 2>&1
elif [ -x "${CHROME}" ]; then
  "${CHROME}" --app="${URL}" --user-data-dir="${APP_PROFILE}" --window-size=1380,920 --no-first-run --no-default-browser-check >/dev/null 2>&1
else
  open "${URL}"
  if [ -n "${SERVER_PID}" ]; then
    wait "${SERVER_PID}"
  fi
fi
