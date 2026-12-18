#!/usr/bin/env bash
# ====================================================================
# ROKINA REELS - macOS .app Bundle Builder
# Creates a standalone /Applications/Rokina Reels.app (or ~/Applications)
# with native WKWebView (pywebview), Retina AppIcon.icns, embedded venv,
# and Homebrew PATH (ffmpeg).
# ====================================================================
set -euo pipefail

REPO_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
APP_NAME="Rokina Reels"

if [ -n "${APP_DIR:-}" ]; then
    TARGET_APP="$APP_DIR"
elif [ -w "/Applications" ]; then
    TARGET_APP="/Applications/$APP_NAME.app"
else
    mkdir -p "$HOME/Applications"
    TARGET_APP="$HOME/Applications/$APP_NAME.app"
fi

CONTENTS="$TARGET_APP/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RESOURCES_DIR="$CONTENTS/Resources"
VENV_DIR="$RESOURCES_DIR/.venv"

echo "• Building standalone macOS app bundle: $TARGET_APP ..."
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

# 1. Copy application code & static assets into bundle Resources
rm -rf "$RESOURCES_DIR/app" "$RESOURCES_DIR/static"
cp -R "$REPO_DIR/app" "$RESOURCES_DIR/app"
cp -R "$REPO_DIR/static" "$RESOURCES_DIR/static"
find "$RESOURCES_DIR/app" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# 2. Install Retina AppIcon.icns (prefer prebuilt AppIcon.icns, else generate from static/icon.png)
ICON_FILE_ENTRY=""
if [ -f "$REPO_DIR/AppIcon.icns" ]; then
    cp "$REPO_DIR/AppIcon.icns" "$RESOURCES_DIR/AppIcon.icns"
    ICON_FILE_ENTRY="AppIcon"
elif [ -f "$REPO_DIR/static/icon.png" ]; then
    cp "$REPO_DIR/static/icon.png" "$RESOURCES_DIR/icon.png"
    ICON_FILE_ENTRY="icon.png"
    if command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
        ICONSET_DIR="$(mktemp -d)/AppIcon.iconset"
        mkdir -p "$ICONSET_DIR"
        for sz in 16 32 128 256 512; do
            sips -z "$sz" "$sz" "$REPO_DIR/static/icon.png" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null 2>&1 || true
            sz2=$((sz * 2))
            sips -z "$sz2" "$sz2" "$REPO_DIR/static/icon.png" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null 2>&1 || true
        done
        if iconutil -c icns "$ICONSET_DIR" -o "$RESOURCES_DIR/AppIcon.icns" 2>/dev/null; then
            ICON_FILE_ENTRY="AppIcon"
        fi
        rm -rf "$(dirname "$ICONSET_DIR")"
    fi
fi

ICON_PLIST=""
if [ -n "$ICON_FILE_ENTRY" ]; then
    ICON_PLIST=$'    <key>CFBundleIconFile</key>\n    <string>'"$ICON_FILE_ENTRY"$'</string>'
fi

# 3. Create / update embedded Python virtualenv with FastAPI + pywebview
PY="${PYTHON3:-$(command -v python3)}"
echo "• Setting up embedded Python environment in $VENV_DIR ($PY)..."
if [ ! -x "$VENV_DIR/bin/python" ]; then
    "$PY" -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install -r "$REPO_DIR/requirements-mac.txt"

# 4. Info.plist
cat <<EOF > "$CONTENTS/Info.plist"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>$APP_NAME</string>
    <key>CFBundleDisplayName</key>
    <string>$APP_NAME</string>
    <key>CFBundleIdentifier</key>
    <string>com.boggylicious.rokina-reels</string>
    <key>CFBundleVersion</key>
    <string>1.1.0</string>
    <key>CFBundleShortVersionString</key>
    <string>1.1.0</string>
    <key>CFBundleExecutable</key>
    <string>rokina-reels</string>
${ICON_PLIST}
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

# 5. Native WKWebView executable launcher with Homebrew PATH
cat <<'EOF' > "$MACOS_DIR/rokina-reels"
#!/usr/bin/env bash
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RES_DIR="$(cd "$SCRIPT_DIR/../Resources" && pwd)"
cd "$RES_DIR"
export PYTHONPATH="$RES_DIR:${PYTHONPATH:-}"
exec "$RES_DIR/.venv/bin/python" -m app.desktop_mac "$@"
EOF
chmod +x "$MACOS_DIR/rokina-reels"

# Refresh LaunchServices icon/app registration
touch "$TARGET_APP"
LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [ -x "$LSREG" ]; then
    "$LSREG" -f "$TARGET_APP" >/dev/null 2>&1 || true
fi

# 6. CLI symlink in ~/.local/bin
mkdir -p "$HOME/.local/bin"
ln -sf "$MACOS_DIR/rokina-reels" "$HOME/.local/bin/rokina-reels"

echo "✓ Created $TARGET_APP (available in /Applications, Spotlight, and Dock)."
