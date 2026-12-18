# Rokina Reels Auto-Generator

A local web utility powered by **Python + FastAPI + Pillow + NumPy + FFmpeg** that automatically builds vertical **9:16 (1080×1920, 30fps)** short-form videos for YouTube Shorts, Instagram Reels, and TikTok.

## Features
- **Flexible Media Input**: Browse local folders (native OS picker), paste folder paths, or drag-and-drop video clips (`MP4/MOV`) and audio mixes (`MP3/WAV/MP4`).
- **Smart Beat-Drop Detection**: Uses FFmpeg PCM decoding + NumPy RMS energy & drop-onset analysis to start each Reel right before a beat drop, avoiding quiet intros/outros and preventing overlapping slices.
- **Cinematic Video Assembly**:
  - Auto-crops & scales horizontal or vertical footage cleanly to `1080×1920` without distortion.
  - Non-repeating random video pairing across generated Reels.
  - Seamless **Crossfade Loop** or **Ping-Pong** looping when source clips are shorter than target duration (15–30s).
  - Subtle slow zoom-in (`1.0 → 1.04×`) and smooth audio fades (`1.2s` fade-in, `1.5s` fade-out).
- **Minimalist Typography, Text Animations & Live Preview**:
  - Subtle top & bottom dark gradient vignette for guaranteed white-text readability.
  - Wide-tracked uppercase Montserrat watermark (`ROKINA MUSIC`, ~12% from top) and bottom CTA (`FULL 1H MIX ON YOUTUBE`, ~22% from bottom) with optional auto-appended session title.
  - **Text Animations (`TEXT FX`)**: Static, Cinematic Fade, Fade + Slide Up, Split Slide (Top ↓ / Bottom ↑), Beat-Drop Pop (synced to detected beat drop), and Fade + Soft Float — with live `▶ TEST FX` preview right in the 9:16 monitor.
  - Real-time WYSIWYG 9:16 preview with optional Shorts/Reels/TikTok safe-zone guides.
- **Optional Voice-Over Layer (WAV / MP3 / M4A / FLAC / AIFF)**:
  - Drop or browse a voice-over track on top of the music mix with configurable **Start Delay**, **Voice Volume (dB)**, and automatic **Sidechain Music Ducking** + gentle limiter.
- **High-Quality Batch Export**:
  - Exports to `output_reels/` as `[AudioName]_Reel_01.mp4` with **H.264 (`CRF 18`)** and **AAC `320kbps`**, parallel or sequential, with live per-clip progress.

## Quick Start

### Linux
```bash
./run.sh
```
Opens **Rokina Reels** in a standalone desktop app window (with custom Desktop launcher support).

### macOS (Apple Silicon & Intel)
```bash
./install_mac.sh
```
This installs FFmpeg (via Homebrew if needed), sets up an embedded Python environment with FastAPI + `pywebview`, and builds a standalone native **`/Applications/Rokina Reels.app`** bundle (native WKWebView + Retina `AppIcon.icns`, launchable from `/Applications`, Spotlight, or Dock). Exported Reels default to `~/Movies/Rokina Reels`.
