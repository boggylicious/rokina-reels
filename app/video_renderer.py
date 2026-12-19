"""FFmpeg 9:16 vertical Reel assembly with seamless looping, slow zoom, audio fades, and overlay."""

from __future__ import annotations

import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from app.audio_analyzer import probe_media_duration
from app.overlay_renderer import (
    ExtraTextConfig,
    OverlayConfig,
    render_overlay_image,
    render_single_text_layer,
    render_text_layers,
    render_vignette_image,
)


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
TEXT_ANIMATIONS = {"none", "fade", "fade_up", "slide_split", "drop_pop", "float"}


def _clamp_video_trim(
    video_duration: float,
    trim_start: float = 0.0,
    trim_end: float = 0.0,
) -> tuple[float, float, float]:
    """Clamp start/end trim seconds so at least 0.5s of usable video remains."""
    dur = max(0.0, float(video_duration or 0.0))
    ts = max(0.0, float(trim_start or 0.0))
    te = max(0.0, float(trim_end or 0.0))
    if dur <= 0.5:
        return 0.0, 0.0, dur
    max_cut = max(0.0, dur - 0.5)
    if ts + te > max_cut:
        if ts > max_cut:
            ts = max_cut
            te = 0.0
        else:
            te = max(0.0, max_cut - ts)
    eff = max(0.5, dur - ts - te)
    return round(ts, 3), round(te, 3), eff


def _build_base_video_filtergraph(
    video_duration: float,
    target_duration: float,
    loop_mode: str,
    enable_zoom: bool,
    zoom_end: float = 1.04,
    trim_start: float = 0.0,
    trim_end: float = 0.0,
) -> tuple[list[str], list[str], str]:
    """
    Build input pre-flags (for input 0), filter_complex parts up to `[vbase]`,
    and the output pad label before overlays are composited.
    """
    fps = 30
    total_frames = max(1, int(round(target_duration * fps)))
    # Oversample slightly (1140x2026 ≈ 1.055x) so 1.0->1.04 zoom stays razor sharp
    base_w, base_h = (1140, 2026) if enable_zoom else (1080, 1920)
    norm_chain = (
        f"scale={base_w}:{base_h}:force_original_aspect_ratio=increase,"
        f"crop={base_w}:{base_h},setsar=1,fps={fps},format=yuv420p"
    )

    ts, te, eff_dur = _clamp_video_trim(video_duration, trim_start, trim_end)
    has_trim = ts > 0.0 or te > 0.0
    trim_prefix = (
        f"trim=start={ts:.3f}:duration={eff_dur:.3f},setpts=PTS-STARTPTS,"
        if has_trim else ""
    )

    input_pre_args: list[str] = []
    parts: list[str] = []

    needs_loop = eff_dur > 0.1 and eff_dur < (target_duration - 0.05)

    def _direct_loop_parts() -> None:
        if not has_trim:
            input_pre_args.extend(["-stream_loop", "-1"])
            parts.append(
                f"[0:v]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
            )
        else:
            reps = max(1, math.ceil((target_duration + 0.2) / eff_dur))
            if reps == 1:
                parts.append(
                    f"[0:v]{trim_prefix}trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
                )
            elif reps <= 12:
                lbls = "".join(f"[dl{i}]" for i in range(reps))
                parts.append(f"[0:v]{trim_prefix}{norm_chain},setpts=PTS-STARTPTS,split={reps}{lbls}")
                parts.append(
                    f"{lbls}concat=n={reps}:v=1:a=0,"
                    f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
                )
            else:
                eff_frames = max(1, int(round(eff_dur * fps))) + 5
                parts.append(
                    f"[0:v]{trim_prefix}{norm_chain},setpts=PTS-STARTPTS,"
                    f"loop=loop={reps - 1}:size={eff_frames}:start=0,"
                    f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
                )

    if not needs_loop:
        parts.append(
            f"[0:v]{trim_prefix}trim=duration={target_duration:.3f},setpts=PTS-STARTPTS,{norm_chain}[vloop]"
        )
    elif loop_mode == "crossfade" and eff_dur >= 1.5:
        fade_d = round(min(0.6, eff_dur * 0.22), 3)
        step = max(0.5, eff_dur - fade_d)
        copies = max(2, math.ceil((target_duration + 0.3 - fade_d) / step))
        if copies > 8:
            _direct_loop_parts()
        else:
            split_labels = "".join(f"[s{i}]" for i in range(copies))
            parts.append(f"[0:v]{trim_prefix}{norm_chain},setpts=PTS-STARTPTS,split={copies}{split_labels}")
            prev = "[s0]"
            for i in range(1, copies):
                offset = round(i * (eff_dur - fade_d), 3)
                out_lbl = "[vxf]" if i == copies - 1 else f"[x{i}]"
                parts.append(
                    f"{prev}[s{i}]xfade=transition=fade:duration={fade_d:.3f}:offset={offset:.3f}{out_lbl}"
                )
                prev = out_lbl
            parts.append(f"[vxf]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]")
    elif loop_mode == "pingpong" and eff_dur >= 0.8:
        boomerang_dur = eff_dur * 2.0
        reps = max(1, math.ceil((target_duration + 0.2) / boomerang_dur))
        if reps <= 6:
            parts.append(f"[0:v]{trim_prefix}{norm_chain},setpts=PTS-STARTPTS,split=2[fwd][rev_in]")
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
            _direct_loop_parts()
    else:
        _direct_loop_parts()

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

    return input_pre_args, parts, video_ready


def compute_merged_target_duration(
    video_paths: list[str | Path],
    video_trims: Optional[dict[str, dict[str, float]]] = None,
    base_duration: float = 20.0,
    max_duration: float = 30.0,
    loop_mode: str = "crossfade",
) -> tuple[float, float]:
    """
    Compute (combined_stitched_duration, effective_reel_duration) for merged clips.
    - If combined < base_duration (e.g. 20s): keep base_duration (stitched sequence loops to fill).
    - If combined > base_duration: auto-extend up to max_duration (30s).
    """
    eff_durs: list[float] = []
    trims = video_trims or {}
    for vp in video_paths:
        raw_dur = probe_media_duration(vp)
        tcfg = trims.get(str(vp), {})
        _, _, eff = _clamp_video_trim(
            raw_dur,
            float(tcfg.get("start", 0.0) or 0.0),
            float(tcfg.get("end", 0.0) or 0.0),
        )
        eff_durs.append(max(0.5, eff))

    if not eff_durs:
        return base_duration, base_duration

    use_xfade = loop_mode == "crossfade" and len(eff_durs) > 1 and all(d >= 1.5 for d in eff_durs)
    if use_xfade:
        total = eff_durs[0]
        for i in range(1, len(eff_durs)):
            fade_d = round(min(0.5, min(eff_durs[i - 1], eff_durs[i]) * 0.22), 3)
            total += eff_durs[i] - fade_d
        combined = max(0.5, round(total, 3))
    else:
        combined = max(0.5, round(sum(eff_durs), 3))

    if combined <= base_duration:
        target = float(base_duration)
    else:
        target = round(min(float(max_duration), combined), 2)
    return combined, target


def _build_merged_video_filtergraph(
    video_durations: list[float],
    trims_list: list[tuple[float, float]],
    target_duration: float,
    loop_mode: str,
    enable_zoom: bool,
    zoom_end: float = 1.04,
) -> tuple[list[str], list[str], str]:
    """
    Stitch 2+ video inputs [0:v]..[N-1:v] in order, then loop/multiply if shorter than
    target_duration (or trim if longer), and apply optional 1.0->1.04 slow zoom.
    """
    fps = 30
    total_frames = max(1, int(round(target_duration * fps)))
    base_w, base_h = (1140, 2026) if enable_zoom else (1080, 1920)
    norm_chain = (
        f"scale={base_w}:{base_h}:force_original_aspect_ratio=increase,"
        f"crop={base_w}:{base_h},setsar=1,fps={fps},format=yuv420p"
    )

    parts: list[str] = []
    eff_durs: list[float] = []
    for idx, (raw_dur, (t_s, t_e)) in enumerate(zip(video_durations, trims_list)):
        ts, te, eff = _clamp_video_trim(raw_dur, t_s, t_e)
        eff_durs.append(max(0.5, eff))
        has_trim = ts > 0.0 or te > 0.0
        trim_prefix = f"trim=start={ts:.3f}:duration={eff:.3f},setpts=PTS-STARTPTS," if has_trim else ""
        parts.append(f"[{idx}:v]{trim_prefix}{norm_chain},setpts=PTS-STARTPTS[vn{idx}]")

    # 1. Stitch clips in sequence into [vunit]
    n = len(eff_durs)
    use_xfade = loop_mode == "crossfade" and n > 1 and all(d >= 1.5 for d in eff_durs)
    if use_xfade:
        prev = "[vn0]"
        acc_dur = eff_durs[0]
        for i in range(1, n):
            fade_d = round(min(0.5, min(eff_durs[i - 1], eff_durs[i]) * 0.22), 3)
            offset = round(max(0.1, acc_dur - fade_d), 3)
            out_lbl = "[vunit]" if i == n - 1 else f"[vx{i}]"
            parts.append(
                f"{prev}[vn{i}]xfade=transition=fade:duration={fade_d:.3f}:offset={offset:.3f}{out_lbl}"
            )
            acc_dur = offset + eff_durs[i]
            prev = out_lbl
        unit_dur = max(0.5, acc_dur)
    else:
        lbls = "".join(f"[vn{i}]" for i in range(n))
        parts.append(f"{lbls}concat=n={n}:v=1:a=0,setpts=PTS-STARTPTS[vunit]")
        unit_dur = max(0.5, sum(eff_durs))

    # 2. Multiply/loop [vunit] if shorter than target_duration, else trim cleanly
    needs_loop = unit_dur < (target_duration - 0.05)
    if not needs_loop:
        parts.append(f"[vunit]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]")
    elif loop_mode == "crossfade" and unit_dur >= 1.5:
        fade_d = round(min(0.6, unit_dur * 0.20), 3)
        step = max(0.5, unit_dur - fade_d)
        copies = max(2, math.ceil((target_duration + 0.3 - fade_d) / step))
        if copies <= 8:
            split_lbls = "".join(f"[ms{i}]" for i in range(copies))
            parts.append(f"[vunit]split={copies}{split_lbls}")
            prev = "[ms0]"
            for i in range(1, copies):
                offset = round(i * (unit_dur - fade_d), 3)
                out_lbl = "[mvxf]" if i == copies - 1 else f"[mx{i}]"
                parts.append(
                    f"{prev}[ms{i}]xfade=transition=fade:duration={fade_d:.3f}:offset={offset:.3f}{out_lbl}"
                )
                prev = out_lbl
            parts.append(f"[mvxf]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]")
        else:
            reps = max(2, math.ceil((target_duration + 0.2) / unit_dur))
            unit_frames = max(1, int(round(unit_dur * fps))) + 5
            parts.append(
                f"[vunit]loop=loop={reps - 1}:size={unit_frames}:start=0,"
                f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
            )
    elif loop_mode == "pingpong" and unit_dur >= 0.8:
        boomerang_dur = unit_dur * 2.0
        reps = max(1, math.ceil((target_duration + 0.2) / boomerang_dur))
        parts.append("[vunit]split=2[mfwd][mrev_in]")
        parts.append("[mrev_in]reverse,setpts=PTS-STARTPTS[mrev]")
        parts.append("[mfwd][mrev]concat=n=2:v=1:a=0,setpts=PTS-STARTPTS[mboom]")
        if reps == 1:
            parts.append(f"[mboom]trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]")
        else:
            split_lbls = "".join(f"[mb{i}]" for i in range(reps))
            parts.append(f"[mboom]split={reps}{split_lbls}")
            parts.append(
                f"{split_lbls}concat=n={reps}:v=1:a=0,"
                f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
            )
    else:
        reps = max(2, math.ceil((target_duration + 0.2) / unit_dur))
        if reps <= 10:
            split_lbls = "".join(f"[md{i}]" for i in range(reps))
            parts.append(f"[vunit]split={reps}{split_lbls}")
            parts.append(
                f"{split_lbls}concat=n={reps}:v=1:a=0,"
                f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
            )
        else:
            unit_frames = max(1, int(round(unit_dur * fps))) + 5
            parts.append(
                f"[vunit]loop=loop={reps - 1}:size={unit_frames}:start=0,"
                f"trim=duration={target_duration:.3f},setpts=PTS-STARTPTS[vloop]"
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

    return [], parts, video_ready


def _build_audio_filtergraph(
    duration_sec: float,
    fade_in_sec: float,
    fade_out_sec: float,
    vo_input_idx: Optional[int],
    vo_duration: float,
    vo_delay_sec: float,
    vo_volume_db: float,
    vo_duck_db: float,
    music_input_idx: int = 1,
) -> str:
    """Build audio filtergraph with optional voice-over track and sidechain music ducking."""
    fi = min(fade_in_sec, duration_sec * 0.3)
    fo = min(fade_out_sec, duration_sec * 0.3)
    fo_start = max(0.0, duration_sec - fo)

    if vo_input_idx is None:
        return f"[{music_input_idx}:a]afade=t=in:st=0:d={fi:.3f},afade=t=out:st={fo_start:.3f}:d={fo:.3f}[aout]"

    delay_sec = max(0.0, min(max(0.0, duration_sec - 0.5), vo_delay_sec))
    max_vo_dur = max(0.2, duration_sec - delay_sec)
    eff_vo_dur = min(vo_duration if vo_duration > 0.05 else max_vo_dur, max_vo_dur)
    vo_fo = min(0.25, eff_vo_dur * 0.2)
    vo_fo_st = max(0.0, eff_vo_dur - vo_fo)
    delay_ms = int(round(delay_sec * 1000))

    music_fc = (
        f"[{music_input_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"afade=t=in:st=0:d={fi:.3f},afade=t=out:st={fo_start:.3f}:d={fo:.3f}[amusic]"
    )
    vo_chain = (
        f"[{vo_input_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{eff_vo_dur:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d=0.04,afade=t=out:st={vo_fo_st:.3f}:d={vo_fo:.3f},"
        f"volume={vo_volume_db:.1f}dB,adelay={delay_ms}:all=1,"
        f"apad=whole_dur={duration_sec:.3f}"
    )

    if vo_duck_db < -0.5:
        duck_mag = min(18.0, abs(vo_duck_db))
        ratio = round(1.5 + (duck_mag / 18.0) * 12.5, 2)
        thresh = round(max(0.008, 0.03 - (duck_mag / 18.0) * 0.02), 4)
        return (
            f"{music_fc};{vo_chain},asplit=2[vo_sc][vo_mix];"
            f"[amusic][vo_sc]sidechaincompress=threshold={thresh}:ratio={ratio}"
            f":attack=45:release=360:knee=2.828:makeup=1[aducked];"
            f"[aducked][vo_mix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.95[aout]"
        )

    return (
        f"{music_fc};{vo_chain}[vo_mix];"
        f"[amusic][vo_mix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )


def _build_text_layer_filter(
    input_idx: int,
    base_label: str,
    out_label: str,
    is_top: bool,
    anim: str,
    duration_sec: float,
    drop_offset_sec: float,
    start_sec: float = 0.0,
    end_sec: float = 0.0,
    final_yuv: bool = False,
    tag: Optional[str] = None,
) -> list[str]:
    """Build FFmpeg filter parts for a single timed + animated RGBA text layer."""
    ts = max(0.0, float(start_sec or 0.0))
    te = max(0.0, float(end_sec or 0.0))
    ts = min(ts, max(0.0, duration_sec - 0.3))
    has_custom_end = te > 0.0
    eff_end = min(duration_sec, max(ts + 0.4, te)) if has_custom_end else duration_sec
    span = max(0.4, eff_end - ts)

    tag = tag or ("ttop" if is_top else "tbot")
    fmt_suffix = ",format=yuv420p" if final_yuv else ""

    if anim == "none":
        in_st = ts
        in_d = min(0.25, span * 0.25) if ts > 0.0 else 0.0
        out_d = min(0.25, span * 0.25) if has_custom_end else 0.0
        out_st = max(in_st + in_d, eff_end - out_d - 0.01)
        fades = []
        if in_d > 0.0:
            fades.append(f"fade=t=in:st={in_st:.3f}:d={in_d:.3f}:alpha=1")
        if out_d > 0.0:
            fades.append(f"fade=t=out:st={out_st:.3f}:d={out_d:.3f}:alpha=1")
        fade_chain = ("," + ",".join(fades)) if fades else ""
        enable_opt = (
            f":enable='between(t,{in_st:.3f},{eff_end:.3f})'"
            if (ts > 0.0 or has_custom_end)
            else ""
        )
        return [
            f"[{input_idx}:v]format=rgba{fade_chain}[{tag}]",
            f"[{base_label}][{tag}]overlay=x=0:y=0{enable_opt}:shortest=1{fmt_suffix}[{out_label}]",
        ]

    if anim == "fade":
        in_st = ts if ts > 0.0 else 0.25
        in_d = min(0.95, span * 0.4)
        y_expr = "0"
    elif anim == "fade_up":
        in_st = ts if ts > 0.0 else 0.20
        in_d = min(0.85, span * 0.4)
        y_expr = f"46*pow(1-min(1,max(0,(t-{in_st:.3f})/{in_d:.3f})),3)"
    elif anim == "slide_split":
        default_st = 0.20 if is_top else 0.35
        in_st = ts if ts > 0.0 else default_st
        in_d = min(0.85, span * 0.4)
        sign = "-46" if is_top else "46"
        y_expr = f"{sign}*pow(1-min(1,max(0,(t-{in_st:.3f})/{in_d:.3f})),3)"
    elif anim == "drop_pop":
        if ts > 0.0:
            in_st = ts
        else:
            in_st = max(0.25, min(max(0.3, eff_end - 1.2), drop_offset_sec - 0.15))
        in_d = min(0.55, max(0.2, (eff_end - in_st) * 0.35))
        y_expr = f"56*pow(1-min(1,max(0,(t-{in_st:.3f})/{in_d:.3f})),3)"
    else:  # float
        in_st = ts if ts > 0.0 else 0.20
        in_d = min(0.90, span * 0.4)
        y_expr = "7*sin(2*PI*t/3.6)"

    rem = max(0.2, eff_end - in_st)
    out_d = min(0.85, rem * 0.3)
    out_st = max(in_st + min(in_d, rem * 0.5), eff_end - out_d - 0.03)

    return [
        (
            f"[{input_idx}:v]format=rgba,"
            f"fade=t=in:st={in_st:.3f}:d={in_d:.3f}:alpha=1,"
            f"fade=t=out:st={out_st:.3f}:d={out_d:.3f}:alpha=1[{tag}]"
        ),
        (
            f"[{base_label}][{tag}]overlay=x=0:y='{y_expr}':"
            f"enable='between(t,{in_st:.3f},{eff_end:.3f})':shortest=1{fmt_suffix}[{out_label}]"
        ),
    ]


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
    text_animation: str = "none",
    drop_offset_sec: float = 3.0,
    top_text_start_sec: float = 0.0,
    top_text_end_sec: float = 0.0,
    bottom_text_start_sec: float = 0.0,
    bottom_text_end_sec: float = 0.0,
    extra_texts: Optional[list[ExtraTextConfig]] = None,
    voiceover_path: Optional[str | Path] = None,
    vo_delay_sec: float = 1.5,
    vo_volume_db: float = 0.0,
    vo_duck_db: float = -8.0,
    trim_start: float = 0.0,
    trim_end: float = 0.0,
    video_paths: Optional[list[str | Path]] = None,
    video_trims_list: Optional[list[tuple[float, float]]] = None,
    on_progress: Optional[Callable[[float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    """Render a single 1080x1920 30fps H.264 (CRF 18) + AAC 320k vertical Reel."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    anim = text_animation if text_animation in TEXT_ANIMATIONS else "none"
    v_list = [Path(p) for p in video_paths] if video_paths and len(video_paths) > 1 else [Path(video_path)]
    is_merged = len(v_list) > 1

    if is_merged:
        v_durs = [probe_media_duration(p) for p in v_list]
        t_list = video_trims_list if video_trims_list and len(video_trims_list) == len(v_list) else [(0.0, 0.0)] * len(v_list)
        pre_args, parts, video_ready = _build_merged_video_filtergraph(
            video_durations=v_durs,
            trims_list=t_list,
            target_duration=duration_sec,
            loop_mode=loop_mode,
            enable_zoom=enable_zoom,
        )
        video_inputs: list[str] = []
        for p in v_list:
            video_inputs += ["-i", str(p)]
        music_idx = len(v_list)
    else:
        video_dur = probe_media_duration(v_list[0])
        pre_args, parts, video_ready = _build_base_video_filtergraph(
            video_duration=video_dur,
            target_duration=duration_sec,
            loop_mode=loop_mode,
            enable_zoom=enable_zoom,
            trim_start=trim_start,
            trim_end=trim_end,
        )
        video_inputs = [*pre_args, "-i", str(v_list[0])]
        music_idx = 1

    temp_files: list[Path] = []
    extra_inputs: list[str] = []
    next_idx = music_idx + 1

    def _save_tmp_png(img) -> Path:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            p = Path(tf.name)
            img.save(p, format="PNG")
        temp_files.append(p)
        return p

    try:
        active_extras = [ex for ex in (extra_texts or []) if (ex.text or "").strip()]
        has_text_timing = bool(active_extras) or any(
            float(v or 0.0) > 0.0
            for v in (top_text_start_sec, top_text_end_sec, bottom_text_start_sec, bottom_text_end_sec)
        )

        if anim == "none" and not has_text_timing:
            ov_png = _save_tmp_png(render_overlay_image(overlay_config, session_title=session_title))
            extra_inputs += ["-i", str(ov_png)]
            parts.append(f"{video_ready}[{next_idx}:v]overlay=0:0:shortest=0,format=yuv420p[vout]")
            next_idx += 1
        else:
            vig_png = _save_tmp_png(render_vignette_image(overlay_config))
            top_img, bot_img = render_text_layers(overlay_config, session_title=session_title)
            top_png = _save_tmp_png(top_img)
            bot_png = _save_tmp_png(bot_img)

            vig_idx = next_idx
            top_idx = next_idx + 1
            bot_idx = next_idx + 2
            next_idx += 3

            extra_inputs += [
                "-i", str(vig_png),
                "-loop", "1", "-t", f"{duration_sec:.3f}", "-r", "30", "-i", str(top_png),
                "-loop", "1", "-t", f"{duration_sec:.3f}", "-r", "30", "-i", str(bot_png),
            ]
            parts.append(f"{video_ready}[{vig_idx}:v]overlay=0:0:shortest=0[vvig]")
            parts.extend(
                _build_text_layer_filter(
                    input_idx=top_idx,
                    base_label="vvig",
                    out_label="v1",
                    is_top=True,
                    anim=anim,
                    duration_sec=duration_sec,
                    drop_offset_sec=drop_offset_sec,
                    start_sec=top_text_start_sec,
                    end_sec=top_text_end_sec,
                    final_yuv=False,
                    tag="ttop",
                )
            )
            bot_out = "vout" if not active_extras else "v2"
            parts.extend(
                _build_text_layer_filter(
                    input_idx=bot_idx,
                    base_label="v1",
                    out_label=bot_out,
                    is_top=False,
                    anim=anim,
                    duration_sec=duration_sec,
                    drop_offset_sec=drop_offset_sec,
                    start_sec=bottom_text_start_sec,
                    end_sec=bottom_text_end_sec,
                    final_yuv=(not active_extras),
                    tag="tbot",
                )
            )

            cur_base = bot_out
            for idx_ex, ex in enumerate(active_extras):
                ex_img = render_single_text_layer(ex, uppercase=overlay_config.uppercase)
                ex_png = _save_tmp_png(ex_img)
                ex_idx = next_idx
                next_idx += 1
                extra_inputs += [
                    "-loop", "1", "-t", f"{duration_sec:.3f}", "-r", "30", "-i", str(ex_png)
                ]
                is_last = idx_ex == len(active_extras) - 1
                next_base = "vout" if is_last else f"vex{idx_ex}"
                parts.extend(
                    _build_text_layer_filter(
                        input_idx=ex_idx,
                        base_label=cur_base,
                        out_label=next_base,
                        is_top=False,
                        anim=anim,
                        duration_sec=duration_sec,
                        drop_offset_sec=drop_offset_sec,
                        start_sec=ex.start_sec,
                        end_sec=ex.end_sec,
                        final_yuv=is_last,
                        tag=f"tex{idx_ex}",
                    )
                )
                cur_base = next_base

        vo_idx: Optional[int] = None
        vo_dur = 0.0
        if voiceover_path and Path(voiceover_path).is_file():
            vo_idx = next_idx
            next_idx += 1
            extra_inputs += ["-i", str(voiceover_path)]
            try:
                vo_dur = probe_media_duration(voiceover_path)
            except Exception:
                vo_dur = 0.0

        audio_fc = _build_audio_filtergraph(
            duration_sec=duration_sec,
            fade_in_sec=fade_in_sec,
            fade_out_sec=fade_out_sec,
            vo_input_idx=vo_idx,
            vo_duration=vo_dur,
            vo_delay_sec=vo_delay_sec,
            vo_volume_db=vo_volume_db,
            vo_duck_db=vo_duck_db,
            music_input_idx=music_idx,
        )
        full_fc = ";".join(parts) + ";" + audio_fc

        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-progress", "pipe:1",
            "-nostats",
            *video_inputs,
            "-ss", f"{start_sec:.3f}",
            "-t", f"{duration_sec:.3f}",
            "-i", str(audio_path),
            *extra_inputs,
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
        for p in temp_files:
            p.unlink(missing_ok=True)
