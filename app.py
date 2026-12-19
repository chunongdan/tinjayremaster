"""Cloud FastAPI entrypoint for Tín Jay Remaster (Hugging Face Spaces / Render / Docker)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.dsp_engine import (
    analyze_track_and_recommend_preset,
    decode_to_48k_stereo,
    process_remaster,
)
from backend.env_check import check_environment
from backend.presets import get_public_presets_payload
from backend.stats_store import get_stats, increment_tracks, increment_visit

PROJECT_ROOT = Path(__file__).resolve().parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
CLOUD_WORKDIR = Path(
    os.environ.get("TINJAY_WORKDIR")
    or (Path(tempfile.gettempdir()) / "tinjay_remaster_cloud")
)
ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"}
MAX_UPLOAD_MB = 60
MAX_FILE_BYTES = MAX_UPLOAD_MB * 1024 * 1024
JOB_TTL_MINUTES = 15.0
MAX_STORED_JOBS = 12


def cleanup_old_jobs(
    max_jobs: int = MAX_STORED_JOBS,
    max_age_minutes: float = JOB_TTL_MINUTES,
    workdir: Path = CLOUD_WORKDIR,
) -> int:
    """Remove expired or overflow job folders from system temp storage."""
    if not workdir.exists():
        return 0
    now = time.time()
    job_dirs = [p for p in workdir.iterdir() if p.is_dir()]
    job_dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    removed = 0
    for idx, job_path in enumerate(job_dirs):
        age_minutes = (now - job_path.stat().st_mtime) / 60.0
        if idx >= max_jobs or age_minutes > max_age_minutes:
            shutil.rmtree(job_path, ignore_errors=True)
            removed += 1
    return removed


async def _periodic_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(180)
        cleanup_old_jobs()


@asynccontextmanager
async def lifespan(_: FastAPI):
    CLOUD_WORKDIR.mkdir(parents=True, exist_ok=True)
    cleanup_old_jobs()
    cleanup_task = asyncio.create_task(_periodic_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Tín Jay Remaster — Võ Chánh Tín / Tín Jay Official MV AI",
    description="Ứng dụng web Cloud làm sạch & Mastering nhạc Suno AI",
    version="1.0.0-cloud",
    lifespan=lifespan,
)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


def _validate_job_id(job_id: str) -> Path:
    if not job_id or any(ch not in "abcdef0123456789-" for ch in job_id):
        raise HTTPException(status_code=400, detail="Mã phiên xử lý không hợp lệ.")
    job_dir = CLOUD_WORKDIR / job_id
    if not job_dir.exists() or not job_dir.is_dir():
        raise HTTPException(
            status_code=404,
            detail="Phiên làm việc đã hết hạn (hệ thống tự dọn file sau 15 phút). Vui lòng remaster lại.",
        )
    return job_dir


async def _save_upload(upload: UploadFile, dest_path: Path, label_vi: str) -> Path:
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"{label_vi} phải có định dạng MP3, WAV, FLAC, M4A, OGG hoặc AAC (nhận được '{ext or 'không rõ'}').",
        )
    target = dest_path.with_suffix(ext)
    total = 0
    with target.open("wb") as out:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"{label_vi} vượt quá giới hạn Cloud {MAX_UPLOAD_MB}MB.",
                )
            out.write(chunk)
    if total == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"{label_vi} bị rỗng (0 bytes).")
    return target


@app.get("/", response_class=HTMLResponse)
async def serve_index() -> FileResponse:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy giao diện frontend/index.html.")
    return FileResponse(str(index_file), media_type="text/html; charset=utf-8")


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    report = check_environment()
    report["mode"] = "cloud"
    report["max_upload_mb"] = MAX_UPLOAD_MB
    report["ttl_minutes"] = int(JOB_TTL_MINUTES)
    return report


@app.get("/api/presets")
async def api_presets() -> dict[str, Any]:
    return get_public_presets_payload()


@app.get("/api/stats")
async def api_stats() -> dict[str, Any]:
    return await asyncio.to_thread(get_stats)


@app.post("/api/stats/visit")
async def api_stats_visit() -> dict[str, Any]:
    return await asyncio.to_thread(increment_visit)


@app.post("/api/auto-detect")
async def api_auto_detect(file: UploadFile = File(...)) -> dict[str, Any]:
    env = check_environment()
    if not env["ok"]:
        raise HTTPException(status_code=500, detail=env["message_vi"])

    CLOUD_WORKDIR.mkdir(parents=True, exist_ok=True)
    detect_dir = CLOUD_WORKDIR / f"detect-{uuid.uuid4()}"
    detect_dir.mkdir(parents=True, exist_ok=True)
    try:
        input_path = await _save_upload(file, detect_dir / "source_input", "File nhạc gốc")
        decoded_wav = detect_dir / "_decoded_detect.wav"

        def _run_detect() -> dict[str, Any]:
            audio, sr, _ = decode_to_48k_stereo(input_path, decoded_wav, env["ffmpeg"]["path"])
            return analyze_track_and_recommend_preset(audio, sr)

        return await asyncio.to_thread(_run_detect)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể phân tích file nhạc: {exc}") from exc
    finally:
        shutil.rmtree(detect_dir, ignore_errors=True)


@app.post("/api/remaster")
async def api_remaster(
    file: UploadFile = File(...),
    reference_file: Optional[UploadFile] = File(None),
    mode: str = Form("preset"),
    preset_id: str = Form("ballad_acoustic"),
    warmth_db: float = Form(0.0),
    air_db: float = Form(0.0),
    stereo_width: Optional[float] = Form(None),
    target_lufs: Optional[float] = Form(None),
    override_reference_tweaks: bool = Form(False),
) -> dict[str, Any]:
    env = check_environment()
    if not env["ok"]:
        raise HTTPException(status_code=500, detail=env["message_vi"])

    if mode not in ("preset", "reference", "auto"):
        raise HTTPException(
            status_code=400,
            detail="Chế độ remaster không hợp lệ ('preset', 'auto' hoặc 'reference').",
        )

    if mode == "reference" and reference_file is None:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng tải thêm 1 bài hát mẫu chất lượng cao cho chế độ Match Reference.",
        )

    CLOUD_WORKDIR.mkdir(parents=True, exist_ok=True)
    cleanup_old_jobs()

    job_id = str(uuid.uuid4())
    job_dir = CLOUD_WORKDIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    input_path: Optional[Path] = None
    ref_path: Optional[Path] = None

    try:
        orig_stem = Path(file.filename or "Suno_Track").stem
        input_path = await _save_upload(file, job_dir / "source_input", "File nhạc gốc")

        if mode == "reference" and reference_file is not None:
            ref_path = await _save_upload(reference_file, job_dir / "reference_input", "File nhạc mẫu (Reference)")

        result = await asyncio.to_thread(
            process_remaster,
            input_path=input_path,
            job_dir=job_dir,
            ffmpeg_exe=env["ffmpeg"]["path"],
            original_stem=orig_stem,
            mode=mode,
            preset_id=preset_id,
            warmth_db=warmth_db,
            air_db=air_db,
            stereo_width=stereo_width,
            target_lufs=target_lufs,
            reference_path=ref_path,
            override_reference_tweaks=override_reference_tweaks,
        )

        # Immediately remove raw uploads to conserve cloud disk
        if input_path:
            input_path.unlink(missing_ok=True)
        if ref_path:
            ref_path.unlink(missing_ok=True)

        (job_dir / "metadata.json").write_text(
            json.dumps(result["files"], ensure_ascii=False),
            encoding="utf-8",
        )
        try:
            stats_payload = await asyncio.to_thread(increment_tracks)
        except Exception:
            stats_payload = {"ok": False, "provider": "error", "visits": None, "tracks": None}
        result["stats"] = stats_payload
        return result
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý âm thanh: {exc}") from exc


@app.get("/api/jobs/{job_id}/audio/{version}")
async def api_stream_audio(job_id: str, version: str) -> FileResponse:
    job_dir = _validate_job_id(job_id)
    if version == "original":
        target = job_dir / "original_preview.wav"
    elif version == "remastered":
        target = job_dir / "remastered_preview.wav"
    else:
        raise HTTPException(status_code=400, detail="Phiên bản nghe thử không hợp lệ.")

    if not target.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file nghe thử.")

    return FileResponse(
        str(target),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/jobs/{job_id}/download/{fmt}")
async def api_download_output(job_id: str, fmt: str) -> FileResponse:
    job_dir = _validate_job_id(job_id)
    meta_path = job_dir / "metadata.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy thông tin file đã xuất.")
    meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))

    if fmt == "wav":
        target = job_dir / "remastered_24bit_48khz.wav"
        filename = meta.get("wav_filename", "TinJay_Remaster_24bit48k.wav")
        media_type = "audio/wav"
    elif fmt == "mp3":
        target = job_dir / "remastered_320kbps.mp3"
        filename = meta.get("mp3_filename", "TinJay_Remaster_320kbps.mp3")
        media_type = "audio/mpeg"
    else:
        raise HTTPException(status_code=400, detail="Định dạng xuất không hợp lệ ('wav' hoặc 'mp3').")

    if not target.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file đã xuất (có thể đã tự dọn sau 15 phút).")

    return FileResponse(
        str(target),
        media_type=media_type,
        filename=filename,
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "7860"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, log_level="info")
