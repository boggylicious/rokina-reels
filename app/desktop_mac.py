"""Native macOS WKWebView desktop launcher for Rokina Reels Auto-Generator."""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
import webview


def _find_free_port(preferred: int = 8765) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 8765


def _wait_ready(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def main() -> None:
    # Ensure Homebrew tools (ffmpeg, ffprobe) are always on PATH when launched from Finder/Dock
    extra_paths = ["/opt/homebrew/bin", "/usr/local/bin"]
    cur_path = os.environ.get("PATH", "")
    parts = [p for p in extra_paths if p not in cur_path.split(":")]
    if parts:
        os.environ["PATH"] = ":".join(parts + [cur_path])

    # Default output/upload paths to user folders when running from a macOS .app bundle
    here = Path(__file__).resolve().parent.parent
    if ".app/Contents/" in str(here):
        os.environ.setdefault("ROKINA_OUTPUT_DIR", str(Path.home() / "Movies" / "Rokina Reels"))
        os.environ.setdefault(
            "ROKINA_UPLOADS_DIR",
            str(Path.home() / "Library" / "Caches" / "rokina-reels" / "uploads"),
        )

    from app import main as backend_main

    port = _find_free_port(int(os.environ.get("PORT", "8765")))
    config = uvicorn.Config(
        backend_main.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    base_url = f"http://127.0.0.1:{port}"
    _wait_ready(f"{base_url}/api/defaults", timeout=10.0)

    folder_dlg = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
    open_dlg = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG

    win = webview.create_window(
        "Rokina Reels · Studio Console",
        url=base_url,
        width=1380,
        height=900,
        min_size=(1100, 720),
        background_color="#111316",
    )

    def _pick_folder(title: str, initial_dir: str | None) -> str | None:
        directory = ""
        if initial_dir:
            p = Path(initial_dir).expanduser()
            if p.exists() and p.is_dir():
                directory = str(p)
        if not directory:
            directory = str(Path.home())
        res = win.create_file_dialog(folder_dlg, directory=directory)
        if isinstance(res, (list, tuple)):
            return res[0] if res else None
        return res or None

    def _pick_audio_file(title: str, initial_dir: str | None) -> str | None:
        directory = ""
        if initial_dir:
            p = Path(initial_dir).expanduser()
            if p.is_file():
                directory = str(p.parent)
            elif p.is_dir():
                directory = str(p)
        if not directory:
            music_dir = Path.home() / "Music"
            directory = str(music_dir if music_dir.is_dir() else Path.home())
        res = win.create_file_dialog(
            open_dlg,
            directory=directory,
            allow_multiple=False,
            file_types=("Audio (*.wav;*.WAV;*.mp3;*.m4a;*.flac;*.aif;*.aiff;*.ogg)", "All files (*.*)"),
        )
        if isinstance(res, (list, tuple)):
            return res[0] if res else None
        return res or None

    backend_main._native_browse_folder = _pick_folder
    backend_main._native_browse_file = _pick_audio_file

    def _on_closed() -> None:
        server.should_exit = True

    win.events.closed += _on_closed

    def _apply_dock_icon() -> None:
        try:
            import AppKit
            from PyObjCTools import AppHelper

            candidates = [
                here / "AppIcon.icns",
                here / "rokina_reels.icns",
                here / "static" / "icon.png",
            ]
            icon_path = next((p for p in candidates if p.is_file()), None)
            if icon_path:
                def _set() -> None:
                    img = AppKit.NSImage.alloc().initWithContentsOfFile_(str(icon_path))
                    if img:
                        AppKit.NSApplication.sharedApplication().setApplicationIconImage_(img)

                AppHelper.callAfter(_set)
        except Exception:
            pass

    webview.start(_apply_dock_icon)
    server.should_exit = True
    sys.exit(0)


if __name__ == "__main__":
    main()
