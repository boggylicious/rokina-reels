"""FastAPI backend for Rokina Reels Auto-Generator."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.audio_analyzer import AUDIO_EXTENSIONS, analyze_audio_drops
from app.batch_manager import BatchManager
from app.overlay_renderer import (
    ExtraTextConfig,
    OverlayConfig,
    render_preview_jpeg,
    render_preview_layers,
)
from app.video_renderer import TEXT_ANIMATIONS, VIDEO_EXTENSIONS


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DEFAULT_OUTPUT_DIR = Path(
    os.environ.get("ROKINA_OUTPUT_DIR") or (BASE_DIR / "output_reels")
).expanduser()
UPLOADS_DIR = Path(
    os.environ.get("ROKINA_UPLOADS_DIR") or (BASE_DIR / "uploads")
).expanduser()

DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
(UPLOADS_DIR / "video").mkdir(parents=True, exist_ok=True)
(UPLOADS_DIR / "audio").mkdir(parents=True, exist_ok=True)
(UPLOADS_DIR / "voiceover").mkdir(parents=True, exist_ok=True)

VOICEOVER_EXTENSIONS = AUDIO_EXTENSIONS | {".aif", ".aiff"}

app = FastAPI(title="Rokina Reels Auto-Generator")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

batch_manager = BatchManager()
_native_browse_folder = None  # Optional native macOS WKWebView folder picker hook
_native_browse_file = None    # Optional native macOS WKWebView audio file picker hook


class BrowseRequest(BaseModel):
    title: str = "Select Folder"
    initial_dir: Optional[str] = None


class ScanFolderRequest(BaseModel):
    folder_path: str
    kind: str  # "video" or "audio"


class OverlayPayload(BaseModel):
    top_text: str = "ROKINA MUSIC"
    top_font_size: int = Field(default=38, ge=16, le=96)
    top_letter_spacing: int = Field(default=12, ge=0, le=32)
    top_margin_pct: float = Field(default=12.0, ge=4.0, le=35.0)
    bottom_text: str = "FULL 1H MIX ON YOUTUBE"
    bottom_font_size: int = Field(default=32, ge=16, le=80)
    bottom_letter_spacing: int = Field(default=6, ge=0, le=28)
    bottom_margin_pct: float = Field(default=22.0, ge=8.0, le=45.0)
    append_session_title: bool = False
    session_title_font_size: int = Field(default=24, ge=14, le=56)
    vignette_strength: float = Field(default=0.65, ge=0.0, le=1.0)
    uppercase: bool = True

    def to_config(self) -> OverlayConfig:
        return OverlayConfig(**self.model_dump())


class ExtraTextPayload(BaseModel):
    text: str = ""
    start_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    end_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    y_pct: float = Field(default=50.0, ge=8.0, le=90.0)
    font_size: int = Field(default=40, ge=16, le=96)
    letter_spacing: int = Field(default=8, ge=0, le=32)

    def to_config(self) -> ExtraTextConfig:
        return ExtraTextConfig(**self.model_dump())


class PreviewRequest(BaseModel):
    overlay: OverlayPayload
    video_path: Optional[str] = None
    session_title: Optional[str] = None
    show_safe_zones: bool = False
    extra_texts: List[ExtraTextPayload] = Field(default_factory=list)


class AnalyzeAudioRequest(BaseModel):
    audio_path: str
    clips_per_audio: int = Field(default=3, ge=1, le=20)
    clip_duration: float = Field(default=20.0, ge=5.0, le=60.0)


class BatchRenderRequest(BaseModel):
    audio_paths: List[str]
    video_paths: List[str]
    clips_per_audio: int = Field(default=3, ge=1, le=20)
    clip_duration: float = Field(default=20.0, ge=15.0, le=30.0)
    loop_mode: str = Field(default="crossfade")  # crossfade | pingpong | loop
    enable_zoom: bool = True
    fade_in_sec: float = Field(default=1.2, ge=0.0, le=4.0)
    fade_out_sec: float = Field(default=1.5, ge=0.0, le=4.0)
    parallel_workers: int = Field(default=2, ge=1, le=4)
    output_dir: Optional[str] = None
    overlay: OverlayPayload = Field(default_factory=OverlayPayload)
    text_animation: str = Field(default="none")
    top_text_start_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    top_text_end_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    bottom_text_start_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    bottom_text_end_sec: float = Field(default=0.0, ge=0.0, le=30.0)
    extra_texts: List[ExtraTextPayload] = Field(default_factory=list)
    voiceover_path: Optional[str] = None
    vo_delay_sec: float = Field(default=1.5, ge=0.0, le=20.0)
    vo_volume_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    vo_duck_db: float = Field(default=-8.0, ge=-18.0, le=0.0)
    video_trims: Optional[Dict[str, Dict[str, float]]] = None
    merge_videos: bool = False


class OpenFolderRequest(BaseModel):
    folder_path: Optional[str] = None


def _scan_media_files(folder: Path, kind: str) -> List[dict]:
    exts = VIDEO_EXTENSIONS if kind == "video" else AUDIO_EXTENSIONS
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=400, detail=f"Folder not found: {folder}")
    items = []
    for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_file() and entry.suffix.lower() in exts:
            size_mb = round(entry.stat().st_size / (1024 * 1024), 2)
            items.append(
                {
                    "name": entry.name,
                    "path": str(entry.resolve()),
                    "size_mb": size_mb,
                }
            )
    return items


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/defaults")
def get_defaults():
    return {
        "output_dir": str(DEFAULT_OUTPUT_DIR),
        "base_dir": str(BASE_DIR),
    }


@app.post("/api/browse-folder")
def browse_folder(req: BrowseRequest):
    """Open native OS folder picker (macOS osascript or Linux zenity)."""
    if _native_browse_folder is not None:
        try:
            chosen = _native_browse_folder(req.title, req.initial_dir)
            return {"path": chosen, "supported": True}
        except Exception:
            pass

    if sys.platform == "darwin":
        prompt = req.title.replace("\\", "\\\\").replace('"', '\\"')
        default_loc = ""
        if req.initial_dir:
            init_p = Path(req.initial_dir).expanduser()
            if init_p.exists() and init_p.is_dir():
                safe_dir = str(init_p).replace("\\", "\\\\").replace('"', '\\"')
                default_loc = f' default location (POSIX file "{safe_dir}")'
        script = (
            'tell current application to activate\n'
            f'POSIX path of (choose folder with prompt "{prompt}"{default_loc})'
        )
        try:
            proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and proc.stdout.strip():
                return {"path": proc.stdout.strip().rstrip("/"), "supported": True}
            return {"path": None, "supported": True}
        except Exception:
            return {"path": None, "supported": False}

    zenity = shutil.which("zenity")
    if not zenity:
        return {"path": None, "supported": False}
    cmd = [zenity, "--file-selection", "--directory", f"--title={req.title}"]
    if req.initial_dir and Path(req.initial_dir).exists():
        cmd.append(f"--filename={req.initial_dir.rstrip('/')}/")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode == 0 and proc.stdout.strip():
            return {"path": proc.stdout.strip(), "supported": True}
        return {"path": None, "supported": True}
    except Exception:
        return {"path": None, "supported": False}


@app.post("/api/scan-folder")
def scan_folder(req: ScanFolderRequest):
    if req.kind not in {"video", "audio"}:
        raise HTTPException(status_code=400, detail="kind must be 'video' or 'audio'")
    folder = Path(req.folder_path).expanduser()
    files = _scan_media_files(folder, req.kind)
    return {"folder": str(folder.resolve()), "files": files}


@app.post("/api/browse-file")
def browse_file(req: BrowseRequest):
    """Open native OS single audio file picker (for WAV/MP3 voice-over)."""
    chosen: Optional[str] = None
    if _native_browse_file is not None:
        try:
            chosen = _native_browse_file(req.title, req.initial_dir)
        except Exception:
            chosen = None
    elif sys.platform == "darwin":
        prompt = req.title.replace("\\", "\\\\").replace('"', '\\"')
        script = (
            'tell current application to activate\n'
            f'POSIX path of (choose file with prompt "{prompt}" of type {{"wav", "mp3", "m4a", "flac", "aif", "aiff", "ogg"}})'
        )
        try:
            proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and proc.stdout.strip():
                chosen = proc.stdout.strip()
        except Exception:
            return {"file": None, "supported": False}
    else:
        zenity = shutil.which("zenity")
        if not zenity:
            return {"file": None, "supported": False}
        cmd = [
            zenity, "--file-selection", f"--title={req.title}",
            "--file-filter=Audio (*.wav *.mp3 *.m4a *.flac *.aif *.aiff *.ogg) | *.wav *.mp3 *.m4a *.flac *.aif *.aiff *.ogg",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and proc.stdout.strip():
                chosen = proc.stdout.strip()
        except Exception:
            return {"file": None, "supported": False}

    if not chosen:
        return {"file": None, "supported": True}
    p = Path(chosen).expanduser()
    if not p.is_file():
        return {"file": None, "supported": True}
    return {
        "supported": True,
        "file": {
            "name": p.name,
            "path": str(p.resolve()),
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
        },
    }


@app.post("/api/upload/{kind}")
async def upload_files(kind: str, files: List[UploadFile] = File(...)):
    if kind not in {"video", "audio", "voiceover"}:
        raise HTTPException(status_code=400, detail="kind must be 'video', 'audio', or 'voiceover'")
    exts = VIDEO_EXTENSIONS if kind == "video" else (VOICEOVER_EXTENSIONS if kind == "voiceover" else AUDIO_EXTENSIONS)
    target_dir = UPLOADS_DIR / kind
    target_dir.mkdir(parents=True, exist_ok=True)

    saved = []
    for uf in files:
        if not uf.filename:
            continue
        # Strip any relative directory prefix from folder drag-and-drop
        clean_name = Path(uf.filename).name
        if Path(clean_name).suffix.lower() not in exts:
            continue
        dest = target_dir / clean_name
        with dest.open("wb") as out_f:
            while chunk := await uf.read(1024 * 1024):
                out_f.write(chunk)
        saved.append(
            {
                "name": dest.name,
                "path": str(dest.resolve()),
                "size_mb": round(dest.stat().st_size / (1024 * 1024), 2),
            }
        )
    all_files = saved if kind == "voiceover" else _scan_media_files(target_dir, kind)
    return {"saved": saved, "all_files": all_files}


@app.delete("/api/uploads/{kind}")
def clear_uploads(kind: str):
    if kind not in {"video", "audio"}:
        raise HTTPException(status_code=400, detail="kind must be 'video' or 'audio'")
    target_dir = UPLOADS_DIR / kind
    if target_dir.exists():
        for f in target_dir.iterdir():
            if f.is_file():
                f.unlink(missing_ok=True)
    return {"cleared": True}


@app.post("/api/analyze-audio")
def analyze_audio(req: AnalyzeAudioRequest):
    p = Path(req.audio_path)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Audio file not found: {req.audio_path}")
    try:
        result = analyze_audio_drops(
            p,
            num_clips=req.clips_per_audio,
            clip_duration=req.clip_duration,
        )
        return result.to_dict()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/preview")
def generate_preview(req: PreviewRequest):
    try:
        jpeg_bytes = render_preview_jpeg(
            config=req.overlay.to_config(),
            video_path=req.video_path,
            session_title=req.session_title,
            show_safe_zones=req.show_safe_zones,
            preview_width=540,
            extra_texts=[ex.to_config() for ex in req.extra_texts],
        )
        return Response(content=jpeg_bytes, media_type="image/jpeg")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/preview-layers")
def generate_preview_layers(req: PreviewRequest):
    try:
        return render_preview_layers(
            config=req.overlay.to_config(),
            video_path=req.video_path,
            session_title=req.session_title,
            show_safe_zones=req.show_safe_zones,
            preview_width=540,
            extra_texts=[ex.to_config() for ex in req.extra_texts],
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/render")
def start_render(req: BatchRenderRequest):
    if not req.audio_paths:
        raise HTTPException(status_code=400, detail="Please add at least one audio track.")
    if not req.video_paths:
        raise HTTPException(status_code=400, detail="Please add at least one background video clip.")

    anim = req.text_animation if req.text_animation in TEXT_ANIMATIONS else "none"
    vo_path = req.voiceover_path.strip() if req.voiceover_path else None
    if vo_path and not Path(vo_path).expanduser().is_file():
        raise HTTPException(status_code=400, detail=f"Voice-over file not found: {vo_path}")

    out_dir = Path(req.output_dir).expanduser() if req.output_dir else DEFAULT_OUTPUT_DIR
    job = batch_manager.start_batch(
        audio_paths=req.audio_paths,
        video_paths=req.video_paths,
        output_dir=out_dir,
        clips_per_audio=req.clips_per_audio,
        clip_duration=req.clip_duration,
        overlay_config=req.overlay.to_config(),
        loop_mode=req.loop_mode,
        enable_zoom=req.enable_zoom,
        fade_in_sec=req.fade_in_sec,
        fade_out_sec=req.fade_out_sec,
        parallel_workers=req.parallel_workers,
        text_animation=anim,
        top_text_start_sec=req.top_text_start_sec,
        top_text_end_sec=req.top_text_end_sec,
        bottom_text_start_sec=req.bottom_text_start_sec,
        bottom_text_end_sec=req.bottom_text_end_sec,
        extra_texts=[ex.to_config() for ex in req.extra_texts],
        voiceover_path=str(Path(vo_path).expanduser()) if vo_path else None,
        vo_delay_sec=req.vo_delay_sec,
        vo_volume_db=req.vo_volume_db,
        vo_duck_db=req.vo_duck_db,
        video_trims=req.video_trims,
        merge_videos=req.merge_videos,
    )
    return job.to_dict()


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str):
    job = batch_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.to_dict()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    ok = batch_manager.cancel_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"cancelled": True}


@app.post("/api/open-output")
def open_output_folder(req: OpenFolderRequest):
    folder = Path(req.folder_path).expanduser() if req.folder_path else DEFAULT_OUTPUT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
        return {"opened": True, "path": str(folder)}
    opener = shutil.which("xdg-open")
    if opener:
        subprocess.Popen([opener, str(folder)])
        return {"opened": True, "path": str(folder)}
    return {"opened": False, "path": str(folder)}
