"""Batch job orchestration, non-repeating video pairing, and progress tracking."""

from __future__ import annotations

import concurrent.futures
import random
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from app.audio_analyzer import analyze_audio_drops, format_timestamp
from app.overlay_renderer import ExtraTextConfig, OverlayConfig
from app.video_renderer import compute_merged_target_duration, render_reel


def sanitize_stem(name: str) -> str:
    stem = Path(name).stem
    safe = re.sub(r"[^\w\-. ]+", "", stem).strip()
    safe = re.sub(r"\s+", "_", safe)
    return safe or "Audio"


class NonRepeatingVideoPool:
    """Randomly yields video clips without repeating until all clips have been used."""

    def __init__(self, video_paths: List[str]):
        if not video_paths:
            raise ValueError("At least one background video clip is required.")
        self._all = list(video_paths)
        self._bag: List[str] = []
        self._last: Optional[str] = None
        self._lock = threading.Lock()
        self._refill()

    def _refill(self) -> None:
        self._bag = list(self._all)
        random.shuffle(self._bag)
        # Avoid back-to-back repeat across shuffle boundaries when >1 video exists
        if len(self._bag) > 1 and self._last is not None and self._bag[0] == self._last:
            self._bag.append(self._bag.pop(0))

    def next_video(self) -> str:
        with self._lock:
            if not self._bag:
                self._refill()
            choice = self._bag.pop(0)
            self._last = choice
            return choice


@dataclass
class ClipTaskState:
    id: str
    audio_name: str
    video_name: str
    output_name: str
    output_path: str
    start_sec: float
    end_sec: float
    drop_sec: float
    energy_score: float
    status: str = "queued"  # queued | rendering | done | error | cancelled
    progress: float = 0.0
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "audio_name": self.audio_name,
            "video_name": self.video_name,
            "output_name": self.output_name,
            "output_path": self.output_path,
            "start_label": format_timestamp(self.start_sec),
            "end_label": format_timestamp(self.end_sec),
            "drop_label": format_timestamp(self.drop_sec),
            "energy_score": self.energy_score,
            "status": self.status,
            "progress": round(self.progress * 100.0, 1),
            "error": self.error,
        }


@dataclass
class BatchJob:
    job_id: str
    output_dir: str
    status: str = "analyzing"  # analyzing | rendering | done | error | cancelled
    message: str = "Analyzing audio energy & beat drops..."
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    tasks: List[ClipTaskState] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    error: Optional[str] = None

    def overall_progress(self) -> float:
        if not self.tasks:
            return 100.0 if self.status == "done" else 0.0
        total = sum(t.progress for t in self.tasks)
        return round((total / len(self.tasks)) * 100.0, 1)

    def to_dict(self) -> dict:
        done_count = sum(1 for t in self.tasks if t.status == "done")
        err_count = sum(1 for t in self.tasks if t.status == "error")
        elapsed = (self.finished_at or time.time()) - self.started_at
        return {
            "job_id": self.job_id,
            "output_dir": self.output_dir,
            "status": self.status,
            "message": self.message,
            "overall_progress": self.overall_progress(),
            "total_clips": len(self.tasks),
            "completed_clips": done_count,
            "failed_clips": err_count,
            "elapsed_sec": round(elapsed, 1),
            "error": self.error,
            "tasks": [t.to_dict() for t in self.tasks],
        }


class BatchManager:
    def __init__(self) -> None:
        self._jobs: Dict[str, BatchJob] = {}
        self._lock = threading.Lock()

    def get_job(self, job_id: str) -> Optional[BatchJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if not job:
            return False
        job.cancel_event.set()
        job.status = "cancelled"
        job.message = "Cancelling render..."
        return True

    def start_batch(
        self,
        audio_paths: List[str],
        video_paths: List[str],
        output_dir: Path,
        clips_per_audio: int,
        clip_duration: float,
        overlay_config: OverlayConfig,
        loop_mode: str = "crossfade",
        enable_zoom: bool = True,
        fade_in_sec: float = 1.2,
        fade_out_sec: float = 1.5,
        parallel_workers: int = 2,
        text_animation: str = "none",
        top_text_start_sec: float = 0.0,
        top_text_end_sec: float = 0.0,
        bottom_text_start_sec: float = 0.0,
        bottom_text_end_sec: float = 0.0,
        extra_texts: Optional[List[ExtraTextConfig]] = None,
        voiceover_path: Optional[str] = None,
        vo_delay_sec: float = 1.5,
        vo_volume_db: float = 0.0,
        vo_duck_db: float = -8.0,
        video_trims: Optional[Dict[str, Dict[str, float]]] = None,
        merge_videos: bool = False,
    ) -> BatchJob:
        output_dir.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex[:10]
        job = BatchJob(job_id=job_id, output_dir=str(output_dir))
        with self._lock:
            self._jobs[job_id] = job

        worker = threading.Thread(
            target=self._run_job,
            args=(
                job,
                audio_paths,
                video_paths,
                output_dir,
                clips_per_audio,
                clip_duration,
                overlay_config,
                loop_mode,
                enable_zoom,
                fade_in_sec,
                fade_out_sec,
                max(1, min(4, parallel_workers)),
                text_animation,
                top_text_start_sec,
                top_text_end_sec,
                bottom_text_start_sec,
                bottom_text_end_sec,
                extra_texts or [],
                voiceover_path,
                vo_delay_sec,
                vo_volume_db,
                vo_duck_db,
                video_trims or {},
                bool(merge_videos),
            ),
            daemon=True,
        )
        worker.start()
        return job

    def _run_job(
        self,
        job: BatchJob,
        audio_paths: List[str],
        video_paths: List[str],
        output_dir: Path,
        clips_per_audio: int,
        clip_duration: float,
        overlay_config: OverlayConfig,
        loop_mode: str,
        enable_zoom: bool,
        fade_in_sec: float,
        fade_out_sec: float,
        parallel_workers: int,
        text_animation: str = "none",
        top_text_start_sec: float = 0.0,
        top_text_end_sec: float = 0.0,
        bottom_text_start_sec: float = 0.0,
        bottom_text_end_sec: float = 0.0,
        extra_texts: Optional[List[ExtraTextConfig]] = None,
        voiceover_path: Optional[str] = None,
        vo_delay_sec: float = 1.5,
        vo_volume_db: float = 0.0,
        vo_duck_db: float = -8.0,
        video_trims: Optional[Dict[str, Dict[str, float]]] = None,
        merge_videos: bool = False,
    ) -> None:
        try:
            use_merge = bool(merge_videos) and len(video_paths) >= 2
            effective_clip_dur = clip_duration
            merged_label = ""
            merged_trims_list: List[tuple[float, float]] = []

            if use_merge:
                _, effective_clip_dur = compute_merged_target_duration(
                    video_paths=video_paths,
                    video_trims=video_trims,
                    base_duration=clip_duration,
                    max_duration=30.0,
                    loop_mode=loop_mode,
                )
                merged_trims_list = [
                    (
                        float((video_trims or {}).get(str(vp), {}).get("start", 0.0) or 0.0),
                        float((video_trims or {}).get(str(vp), {}).get("end", 0.0) or 0.0),
                    )
                    for vp in video_paths
                ]
                names = [Path(vp).name for vp in video_paths]
                merged_label = " + ".join(names[:2]) + (f" (+{len(names) - 2})" if len(names) > 2 else "")

            pool = NonRepeatingVideoPool(video_paths)
            planned_args = []

            for idx, audio_p in enumerate(audio_paths, start=1):
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.message = "Cancelled before rendering."
                    job.finished_at = time.time()
                    return

                a_name = Path(audio_p).name
                job.message = f"Analyzing audio ({idx}/{len(audio_paths)}): {a_name}"
                analysis = analyze_audio_drops(
                    audio_p,
                    num_clips=clips_per_audio,
                    clip_duration=effective_clip_dur,
                )
                safe_base = sanitize_stem(a_name)

                for s in analysis.slices:
                    video_p = video_paths[0] if use_merge else pool.next_video()
                    out_name = f"{safe_base}_Reel_{s.index:02d}.mp4"
                    out_path = output_dir / out_name
                    task_state = ClipTaskState(
                        id=f"{safe_base}_{s.index:02d}",
                        audio_name=a_name,
                        video_name=merged_label if use_merge else Path(video_p).name,
                        output_name=out_name,
                        output_path=str(out_path),
                        start_sec=s.start_sec,
                        end_sec=s.end_sec,
                        drop_sec=s.drop_sec,
                        energy_score=s.energy_score,
                    )
                    job.tasks.append(task_state)
                    planned_args.append((task_state, video_p, audio_p, out_path, s))

            if not job.tasks:
                job.status = "error"
                job.error = "No valid audio clips could be planned."
                job.message = job.error
                job.finished_at = time.time()
                return

            job.status = "rendering"
            job.message = f"Rendering {len(job.tasks)} Reels ({parallel_workers} worker{'s' if parallel_workers > 1 else ''})..."

            def _exec_one(item):
                task_state, video_p, audio_p, out_path, sl = item
                if job.cancel_event.is_set():
                    task_state.status = "cancelled"
                    return
                task_state.status = "rendering"
                actual_dur = max(1.0, sl.end_sec - sl.start_sec)
                try:
                    trim_cfg = (video_trims or {}).get(str(video_p), {})
                    render_reel(
                        video_path=video_p,
                        audio_path=audio_p,
                        output_path=out_path,
                        start_sec=sl.start_sec,
                        duration_sec=actual_dur,
                        overlay_config=overlay_config,
                        session_title=task_state.audio_name,
                        loop_mode=loop_mode,
                        enable_zoom=enable_zoom,
                        fade_in_sec=fade_in_sec,
                        fade_out_sec=fade_out_sec,
                        text_animation=text_animation,
                        drop_offset_sec=max(0.25, sl.drop_sec - sl.start_sec),
                        top_text_start_sec=top_text_start_sec,
                        top_text_end_sec=top_text_end_sec,
                        bottom_text_start_sec=bottom_text_start_sec,
                        bottom_text_end_sec=bottom_text_end_sec,
                        extra_texts=extra_texts,
                        voiceover_path=voiceover_path,
                        vo_delay_sec=vo_delay_sec,
                        vo_volume_db=vo_volume_db,
                        vo_duck_db=vo_duck_db,
                        trim_start=float(trim_cfg.get("start", 0.0) or 0.0),
                        trim_end=float(trim_cfg.get("end", 0.0) or 0.0),
                        video_paths=video_paths if use_merge else None,
                        video_trims_list=merged_trims_list if use_merge else None,
                        on_progress=lambda p: setattr(task_state, "progress", p),
                        cancel_event=job.cancel_event,
                    )
                    task_state.progress = 1.0
                    task_state.status = "done"
                except Exception as exc:
                    if job.cancel_event.is_set():
                        task_state.status = "cancelled"
                    else:
                        task_state.status = "error"
                        task_state.error = str(exc)

            with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_workers) as ex:
                futures = [ex.submit(_exec_one, item) for item in planned_args]
                for fut in concurrent.futures.as_completed(futures):
                    fut.result()

            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.message = "Batch render cancelled."
            else:
                failed = sum(1 for t in job.tasks if t.status == "error")
                done = sum(1 for t in job.tasks if t.status == "done")
                if failed == len(job.tasks):
                    job.status = "error"
                    job.message = "All clips failed to render."
                elif failed > 0:
                    job.status = "done"
                    job.message = f"Finished with {done} rendered and {failed} failed."
                else:
                    job.status = "done"
                    job.message = f"All {done} Reels exported to {output_dir.name}/"
            job.finished_at = time.time()
        except Exception as exc:
            job.status = "error"
            job.error = str(exc)
            job.message = f"Batch failed: {exc}"
            job.finished_at = time.time()
