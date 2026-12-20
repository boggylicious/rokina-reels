"""Smart RMS energy and beat-drop detection for audio mixes/tracks."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List

import numpy as np


AUDIO_EXTENSIONS = {".mp3", ".wav", ".mp4", ".m4a", ".flac", ".ogg", ".aac"}
SAMPLE_RATE = 8000
HOP_SEC = 0.25  # 250ms RMS frames


@dataclass
class AudioSlice:
    index: int
    start_sec: float
    end_sec: float
    drop_sec: float
    energy_score: float  # 0.0 - 1.0 normalized

    def to_dict(self) -> dict:
        d = asdict(self)
        d["start_label"] = format_timestamp(self.start_sec)
        d["end_label"] = format_timestamp(self.end_sec)
        d["drop_label"] = format_timestamp(self.drop_sec)
        return d


@dataclass
class AudioAnalysisResult:
    file_path: str
    file_name: str
    duration_sec: float
    slices: List[AudioSlice]
    envelope: List[float]  # 120 normalized RMS points for UI waveform

    def to_dict(self) -> dict:
        return {
            "file_path": self.file_path,
            "file_name": self.file_name,
            "duration_sec": round(self.duration_sec, 2),
            "duration_label": format_timestamp(self.duration_sec),
            "slices": [s.to_dict() for s in self.slices],
            "envelope": self.envelope,
        }


def format_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def probe_media_duration(file_path: str | Path) -> float:
    """Return media duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        str(file_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)
    duration = float(data.get("format", {}).get("duration", 0.0))
    return max(0.0, duration)


def _decode_mono_pcm(file_path: str | Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Decode any audio/video file to normalized float32 mono PCM via FFmpeg."""
    cmd = [
        "ffmpeg",
        "-v", "error",
        "-i", str(file_path),
        "-vn",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-f", "s16le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    if not proc.stdout:
        return np.zeros(sample_rate, dtype=np.float32)
    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    return samples


def _downsample_envelope(rms: np.ndarray, bins: int = 120) -> List[float]:
    if len(rms) == 0:
        return [0.0] * bins
    peak = float(np.percentile(rms, 98)) or float(np.max(rms)) or 1.0
    norm = np.clip(rms / peak, 0.0, 1.0)
    if len(norm) <= bins:
        indices = np.linspace(0, len(norm) - 1, bins)
        vals = np.interp(indices, np.arange(len(norm)), norm)
    else:
        chunks = np.array_split(norm, bins)
        vals = np.array([float(np.mean(c)) for c in chunks])
    return [round(float(v), 3) for v in vals]


def analyze_audio_drops(
    file_path: str | Path,
    num_clips: int = 3,
    clip_duration: float = 20.0,
    lead_in_sec: float = 3.0,
) -> AudioAnalysisResult:
    """Detect highest-energy non-overlapping sections that start right before beat drops."""
    path = Path(file_path)
    duration = probe_media_duration(path)
    samples = _decode_mono_pcm(path, SAMPLE_RATE)
    if duration <= 0.0 and len(samples) > 0:
        duration = len(samples) / SAMPLE_RATE

    frame_len = int(SAMPLE_RATE * HOP_SEC)
    num_frames = max(1, len(samples) // frame_len)
    trimmed = samples[: num_frames * frame_len].reshape(num_frames, frame_len)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1) + 1e-12)
    envelope = _downsample_envelope(rms, bins=120)

    # Edge case: audio shorter than or equal to target clip duration
    if duration <= clip_duration + 0.5:
        s = AudioSlice(
            index=1,
            start_sec=0.0,
            end_sec=min(duration, clip_duration),
            drop_sec=min(lead_in_sec, duration * 0.25),
            energy_score=1.0,
        )
        return AudioAnalysisResult(
            file_path=str(path),
            file_name=path.name,
            duration_sec=duration,
            slices=[s],
            envelope=envelope,
        )

    clip_frames = max(1, int(round(clip_duration / HOP_SEC)))
    max_start_frame = max(0, num_frames - clip_frames)
    if max_start_frame == 0:
        s = AudioSlice(
            index=1,
            start_sec=0.0,
            end_sec=clip_duration,
            drop_sec=min(lead_in_sec, clip_duration * 0.25),
            energy_score=1.0,
        )
        return AudioAnalysisResult(
            file_path=str(path),
            file_name=path.name,
            duration_sec=duration,
            slices=[s],
            envelope=envelope,
        )

    # Prefix sums for O(N) sliding-window mean RMS
    csum = np.concatenate(([0.0], np.cumsum(rms, dtype=np.float64)))

    def window_mean(start_idx: np.ndarray, length: int) -> np.ndarray:
        end_idx = np.minimum(start_idx + length, num_frames)
        denom = np.maximum(1, end_idx - start_idx)
        return (csum[end_idx] - csum[start_idx]) / denom

    starts = np.arange(0, max_start_frame + 1)

    # 1. Sustained energy over the full clip window
    clip_rms = window_mean(starts, clip_frames)

    # 2. Beat-drop onset: energy jump right after lead_in_sec (so fade-in + buildup -> DROP!)
    lead_frames = max(2, int(round(lead_in_sec / HOP_SEC)))
    drop_win_frames = max(4, int(round(min(6.0, clip_duration - lead_in_sec) / HOP_SEC)))
    pre_rms = window_mean(starts, lead_frames)
    post_rms = window_mean(np.minimum(starts + lead_frames, num_frames - 1), drop_win_frames)
    drop_jump = np.maximum(0.0, post_rms - pre_rms)

    # Normalize metrics smoothly without a hard flat ceiling (prevents argmax clustering at start on mastered tracks)
    max_clip_rms = float(np.max(clip_rms)) or 1.0
    p95_rms = float(np.percentile(rms, 95)) or max_clip_rms
    norm_clip_rms = clip_rms / max_clip_rms

    max_jump = float(np.max(drop_jump))
    if max_jump > 1e-5:
        norm_drop_jump = drop_jump / max_jump
    else:
        norm_drop_jump = np.zeros_like(norm_clip_rms)

    scores = 0.60 * norm_clip_rms + 0.40 * norm_drop_jump

    # Determine usable body of the track (skip quiet intro & outro when track has room)
    usable_start = 0
    usable_end = max_start_frame
    if duration > clip_duration * (num_clips + 0.5):
        intro_skip = min(45.0, max(6.0, duration * 0.06))
        outro_skip = min(45.0, max(6.0, duration * 0.06))
        intro_f = int(intro_skip / HOP_SEC)
        outro_f = int((duration - outro_skip - clip_duration) / HOP_SEC)
        if intro_f < outro_f and (outro_f - intro_f) >= clip_frames * max(1, num_clips - 1):
            usable_start = intro_f
            usable_end = outro_f
            scores[:intro_f] *= 0.25
            scores[outro_f + 1 :] *= 0.25

    # Down-weight quiet sections where post-drop energy is below 30% of p95
    quiet_mask = post_rms < (0.30 * p95_rms)
    scores[quiet_mask] *= 0.2

    selected_frames: List[tuple[int, float]] = []
    max_raw_score = float(np.max(scores)) or 1.0
    usable_span = usable_end - usable_start + 1

    # Stratified Zone Selection: spread Reels across distinct parts of the song/mix
    # (e.g. for 3 Reels: First Third, Middle Third, Final Third — picking the best beat drop inside each zone!)
    if num_clips >= 2 and usable_span >= clip_frames * num_clips:
        zone_edges = np.linspace(usable_start, usable_end + 1, num_clips + 1, dtype=int)
        used_mask = np.zeros(len(scores), dtype=bool)
        for z in range(num_clips):
            z_lo = int(zone_edges[z])
            z_hi = max(z_lo + 1, int(zone_edges[z + 1]))
            zone_scores = scores[z_lo:z_hi].copy()
            # Prevent any overlap with already-picked clips from adjacent zones
            zone_scores[used_mask[z_lo:z_hi]] = -10.0
            rel_best = int(np.argmax(zone_scores))
            best_val = float(zone_scores[rel_best])
            if best_val <= -1.0:
                continue
            best_idx = z_lo + rel_best
            selected_frames.append((best_idx, min(1.0, best_val / max_raw_score)))
            lo = max(0, best_idx - clip_frames + 1)
            hi = min(len(used_mask), best_idx + clip_frames)
            used_mask[lo:hi] = True
    else:
        # Single clip or very short track: greedy non-overlapping peak selection
        min_gap_frames = int(round(3.0 / HOP_SEC)) if duration > (clip_duration + 4.0) * num_clips else 0
        working_scores = scores.copy()
        for _ in range(num_clips):
            best_idx = int(np.argmax(working_scores))
            best_val = float(working_scores[best_idx])
            if best_val <= -1.0:
                break
            selected_frames.append((best_idx, min(1.0, best_val / max_raw_score)))
            block = clip_frames + min_gap_frames
            lo = max(0, best_idx - block + 1)
            hi = min(len(working_scores), best_idx + block)
            working_scores[lo:hi] = -10.0

        # If gap was slightly too strict to fit requested clips, relax to 0 gap
        if len(selected_frames) < num_clips and min_gap_frames > 0:
            working_scores = scores.copy()
            for f_idx, _ in selected_frames:
                lo = max(0, f_idx - clip_frames + 1)
                hi = min(len(working_scores), f_idx + clip_frames)
                working_scores[lo:hi] = -10.0
            while len(selected_frames) < num_clips:
                best_idx = int(np.argmax(working_scores))
                best_val = float(working_scores[best_idx])
                if best_val <= -1.0:
                    break
                selected_frames.append((best_idx, min(1.0, best_val / max_raw_score)))
                lo = max(0, best_idx - clip_frames + 1)
                hi = min(len(working_scores), best_idx + clip_frames)
                working_scores[lo:hi] = -10.0

    # Sort chronologically for clean sequential Reel numbering
    selected_frames.sort(key=lambda item: item[0])

    slices: List[AudioSlice] = []
    for i, (f_idx, score_norm) in enumerate(selected_frames, start=1):
        start_sec = round(min(f_idx * HOP_SEC, max(0.0, duration - clip_duration)), 2)
        end_sec = round(min(duration, start_sec + clip_duration), 2)
        # Find exact local peak of drop_jump inside [start_sec + 1.5, start_sec + 6.0] for display
        drop_sec = round(min(end_sec, start_sec + lead_in_sec), 2)
        slices.append(
            AudioSlice(
                index=i,
                start_sec=start_sec,
                end_sec=end_sec,
                drop_sec=drop_sec,
                energy_score=round(float(score_norm), 3),
            )
        )

    return AudioAnalysisResult(
        file_path=str(path),
        file_name=path.name,
        duration_sec=duration,
        slices=slices,
        envelope=envelope,
    )
