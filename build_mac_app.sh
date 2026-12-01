#!/usr/bin/env bash
# ====================================================================
# ROKINA REELS - macOS .app Bundle Builder
# Creates ~/Applications/Rokina Reels.app (Apple Silicon & Intel)
# with Retina .icns icon, Homebrew PATH (ffmpeg), and Studio Console UI.
# ====================================================================
set -euo pipefail

REPO_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
APP_NAME="Rokina Reels"
APP_DIR="$HOME/Applications/$APP_NAME.app"
CONTENTS="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RESOURCES_DIR="$CONTENTS/Resources"

echo "• Building native macOS app bundle: $APP_DIR ..."
mkdir -p "$HOME/Applications"
rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

# 1. Generate Retina .icns from static/icon.png (using sips & iconutil on macOS)
ICON_PNG="$REPO_DIR/static/icon.png"
ICON_FILE_ENTRY="icon.png"
if [ -f "$ICON_PNG" ]; then
    cp "$ICON_PNG" "$RESOURCES_DIR/icon.png"
    if command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
        ICONSET_DIR="$(mktemp -d)/rokina_reels.iconset"
        mkdir -p "$ICONSET_DIR"
        for sz in 16 32 64 128 256 512; do
            sips -z "$sz" "$sz" "$ICON_PNG" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null 2>&1 || true
            sz2=$((sz * 2))
            sips -z "$sz2" "$sz2" "$ICON_PNG" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null 2>&1 || true
        done
        if iconutil -c icns "$ICONSET_DIR" -o "$RESOURCES_DIR/rokina_reels.icns" 2>/dev/null; then
            ICON_FILE_ENTRY="rokina_reels.icns"
        fi
        rm -rf "$(dirname "$ICONSET_DIR")"
    fi
fi

# 2. Info.plist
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
    <string>1.0.0</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleExecutable</key>
    <string>rokina-reels</string>
    <key>CFBundleIconFile</key>
    <string>$ICON_FILE_ENTRY</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

# 3. Executable launcher with Homebrew PATH
cat <<EOF > "$MACOS_DIR/rokina-reels"
#!/usr/bin/env bash
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
cd "$REPO_DIR"
exec "$REPO_DIR/run_mac.command"
EOF
chmod +x "$MACOS_DIR/rokina-reels"

# 4. CLI symlink in ~/.local/bin
mkdir -p "$HOME/.local/bin"
ln -sf "$MACOS_DIR/rokina-reels" "$HOME/.local/bin/rokina-reels"

echo "✓ Created $APP_DIR (available in ~/Applications, Spotlight, and Dock)."
