#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "=== Installing Rokina Reels Auto-Generator (macOS) ==="

if ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Installing FFmpeg via Homebrew..."
    brew install ffmpeg
  else
    echo "ERROR: FFmpeg is not installed. Please install Homebrew (https://brew.sh) and run: brew install ffmpeg"
    exit 1
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found. Please install Python 3 (brew install python)."
  exit 1
fi

echo "Creating Python virtual environment..."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

chmod +x run_mac.command run.sh build_mac_app.sh
./build_mac_app.sh

echo ""
echo "Installation complete! Launch 'Rokina Reels' from ~/Applications, Spotlight, or double-click 'run_mac.command'."
