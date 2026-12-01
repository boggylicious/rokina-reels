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
- **Minimalist Typography & Live Preview**:
  - Subtle top & bottom dark gradient vignette for guaranteed white-text readability.
  - Wide-tracked uppercase Montserrat watermark (`ROKINA MUSIC`, ~12% from top) and bottom CTA (`FULL 1H MIX ON YOUTUBE`, ~22% from bottom) with optional auto-appended session title.
  - Real-time WYSIWYG 9:16 preview with optional Shorts/Reels/TikTok safe-zone guides.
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
This installs FFmpeg (via Homebrew if needed), sets up the Python virtual environment, and builds a native **`~/Applications/Rokina Reels.app`** bundle with Retina `.icns` icon (launchable from Spotlight, Dock, `~/Applications`, or by double-clicking `run_mac.command`).
