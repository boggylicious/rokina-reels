"""FFmpeg 9:16 vertical Reel assembly with seamless looping, slow zoom, audio fades, and overlay."""

from __future__ import annotations

import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from app.audio_analyzer import probe_media_duration
from app.overlay_renderer import OverlayConfig, render_overlay_image


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def _build_video_filtergraph(
    video_duration: float,
    target_duration: float,
    loop_mode: str,
    enable_zoom: bool,
    zoom_end: float = 1.04,
) -> tuple[list[str], str]:
    """
    Build input pre-flags (for input 0) and filter_complex string for video + overlay.
    Input 0 = background video, Input 1 = audio, Input 2 = 1080x1920 RGBA overlay PNG.
    """
    fps = 30
    total_frames = max(1, int(round(target_duration * fps)))
    # Oversample slightly (1140x2026 ≈ 1.055x) so 1.0->1.04 zoom stays razor sharp
    base_w, base_h = (1140, 2026) if enable_zoom else (1080, 1920)
    norm_chain = (
        f"scale={base_w}:{base_h}:force_original_aspect_ratio=increase,"
        f"crop={base_w}:{base_h},setsar=1,fps={fps},format=yuv420p"
    )

    input_pre_args: list[str] = []
    parts: list[str] = []

    needs_loop = video_duration > 0.1 and video_duration < (target_duration - 0.05)

    if not needs_loop:
        parts.append(
            f"[0:v]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
        )
    elif loop_mode == "crossfade" and video_duration >= 1.5:
        fade_d = round(min(0.6, video_duration * 0.22), 3)
        step = max(0.5, video_duration - fade_d)
        # Number of copies needed to cover target_duration
        copies = max(2, math.ceil((target_duration + 0.3 - fade_d) / step))
        if copies > 8:
            # Very short clip relative to target: fall back to stream_loop for efficiency
            input_pre_args = ["-stream_loop", "-1"]
            parts.append(
                f"[0:v]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
            )
        else:
            split_labels = "".join(f"[s{i}]" for i in range(copies))
            parts.append(f"[0:v]{norm_chain},setpts=PTS-STARTPTS,split={copies}{split_labels}")
            prev = "[s0]"
            for i in range(1, copies):
                offset = round(i * (video_duration - fade_d), 3)
                out_lbl = "[vxf]" if i == copies - 1 else f"[x{i}]"
                parts.append(
                    f"{prev}[s{i}]xfade=transition=fade:duration={fade_d:.3f}:offset={offset:.3f}{out_lbl}"
                )
                prev = out_lbl
            parts.append(f"[vxf]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]")
    elif loop_mode == "pingpong" and video_duration >= 0.8:
        # Seamless forward + reverse boomerang, repeated as needed
        boomerang_dur = video_duration * 2.0
        reps = max(1, math.ceil((target_duration + 0.2) / boomerang_dur))
        if reps <= 6:
            parts.append(f"[0:v]{norm_chain},setpts=PTS-STARTPTS,split=2[fwd][rev_in]")
            parts.append("[rev_in]reverse,setpts=PTS-STARTPTS[rev]")
            parts.append("[fwd][rev]concat=n=2:v=1:a=0,setpts=PTS-STARTPTS[boom]")
            if reps == 1:
                parts.append(
                    f"[boom]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
                )
            else:
                split_labels = "".join(f"[b{i}]" for i in range(reps))
                parts.append(f"[boom]split={reps}{split_labels}")
                parts.append(
                    f"{split_labels}concat=n={reps}:v=1:a=0,"
                    f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
                )
        else:
            input_pre_args = ["-stream_loop", "-1"]
            parts.append(
                f"[0:v]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
            )
    else:
        # Simple seamless stream loop
        input_pre_args = ["-stream_loop", "-1"]
        parts.append(
            f"[0:v]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
        )

    if enable_zoom:
        zoom_delta = max(0.0, zoom_end - 1.0)
        parts.append(
            f"[vloop]zoompan=z='1+{zoom_delta:.4f}*min(1,on/{total_frames})':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s=1080x1920:fps={fps},setpts=PTS-STARTPTS[vzoom]"
        )
        video_ready = "[vzoom]"
    else:
        video_ready = "[vloop]"

    parts.append(f"{video_ready}[2:v]overlay=0:0:shortest=0,format=yuv420p[vout]")
    return input_pre_args, ";".join(parts)


def render_reel(
    video_path: str | Path,
    audio_path: str | Path,
    output_path: str | Path,
    start_sec: float,
    duration_sec: float,
    overlay_config: OverlayConfig,
    session_title: Optional[str] = None,
    loop_mode: str = "crossfade",
    enable_zoom: bool = True,
    fade_in_sec: float = 1.2,
    fade_out_sec: float = 1.5,
    on_progress: Optional[Callable[[float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    """Render a single 1080x1920 30fps H.264 (CRF 18) + AAC 320k vertical Reel."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    video_dur = probe_media_duration(video_path)
    pre_args, video_fc = _build_video_filtergraph(
        video_duration=video_dur,
        target_duration=duration_sec,
        loop_mode=loop_mode,
        enable_zoom=enable_zoom,
    )

    # Clamp fades safely to clip duration
    fi = min(fade_in_sec, duration_sec * 0.3)
    fo = min(fade_out_sec, duration_sec * 0.3)
    fo_start = max(0.0, duration_sec - fo)
    audio_fc = f"[1:a]afade=t=in:st=0:d={fi:.3f},afade=t=out:st={fo_start:.3f}:d={fo:.3f}[aout]"
    full_fc = f"{video_fc};{audio_fc}"

    # Render PNG overlay to a temporary file
    overlay_img = render_overlay_image(overlay_config, session_title=session_title)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_png:
        overlay_png_path = Path(tmp_png.name)
        overlay_img.save(overlay_png_path, format="PNG")

    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-progress", "pipe:1",
            "-nostats",
            *pre_args,
            "-i", str(video_path),
            "-ss", f"{start_sec:.3f}",
            "-t", f"{duration_sec:.3f}",
            "-i", str(audio_path),
            "-i", str(overlay_png_path),
            "-filter_complex", full_fc,
            "-map", "[vout]",
            "-map", "[aout]",
            "-t", f"{duration_sec:.3f}",
            "-r", "30",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-c:a", "aac",
            "-b:a", "320k",
            "-ac", "2",
            "-ar", "48000",
            str(out),
        ]

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        total_us = max(1.0, duration_sec * 1_000_000.0)
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                proc.wait(timeout=5)
                if out.exists():
                    out.unlink(missing_ok=True)
                raise RuntimeError("Render cancelled by user.")

            line = line.strip()
            if line.startswith("out_time_us="):
                raw = line.split("=", 1)[1]
                if raw.isdigit():
                    pct = min(0.99, int(raw) / total_us)
                    if on_progress:
                        on_progress(pct)
            elif line == "progress=end":
                if on_progress:
                    on_progress(1.0)

        stderr_text = proc.stderr.read() if proc.stderr else ""
        ret = proc.wait()
        if ret != 0:
            if out.exists():
                out.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg failed (exit {ret}): {stderr_text.strip()}")

        if on_progress:
            on_progress(1.0)
        return out
    finally:
        overlay_png_path.unlink(missing_ok=True)
