"""Cloud-native dependency and FFmpeg verification for Tín Jay Remaster."""

from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
from typing import Any

REQUIRED_PACKAGES = [
    ("pedalboard", "pedalboard", "Spotify Pedalboard (EQ/Comp/Limiter)"),
    ("pyloudnorm", "pyloudnorm", "pyloudnorm (Đo chuẩn LUFS EBU R128)"),
    ("matchering", "matchering", "Matchering (Đồng bộ bài mẫu Reference)"),
    ("numpy", "numpy", "NumPy (Xử lý ma trận âm thanh)"),
    ("scipy", "scipy", "SciPy (Lọc tần số & Phổ FFT)"),
    ("soundfile", "soundfile", "SoundFile (Đọc/ghi WAV 24-bit)"),
    ("fastapi", "fastapi", "FastAPI (Backend API)"),
    ("uvicorn", "uvicorn", "Uvicorn (ASGI Web Server)"),
    ("multipart", "python-multipart", "python-multipart (Tải file lên)"),
]


def _test_ffmpeg_binary(exe_path: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [exe_path, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            first_line = (proc.stdout or "").splitlines()[0] if proc.stdout else "ffmpeg OK"
            return True, first_line.strip()
        return False, proc.stderr.strip() or f"Exit code {proc.returncode}"
    except Exception as exc:
        return False, str(exc)


def resolve_ffmpeg() -> dict[str, Any]:
    """Locate system FFmpeg (or imageio-ffmpeg fallback if installed)."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        ok, version = _test_ffmpeg_binary(system_ffmpeg)
        if ok:
            return {
                "available": True,
                "path": system_ffmpeg,
                "source": "system",
                "version": version,
                "error_vi": "",
            }

    try:
        import imageio_ffmpeg  # type: ignore

        bundled_exe = imageio_ffmpeg.get_ffmpeg_exe()
        ok, version = _test_ffmpeg_binary(bundled_exe)
        if ok:
            return {
                "available": True,
                "path": bundled_exe,
                "source": "imageio_ffmpeg",
                "version": version,
                "error_vi": "",
            }
    except Exception:
        pass

    return {
        "available": False,
        "path": "",
        "source": "none",
        "version": "",
        "error_vi": "Thiếu FFmpeg trên hệ thống Cloud/Docker. Vui lòng kiểm tra lại Dockerfile (apt-get install ffmpeg).",
    }


def check_environment() -> dict[str, Any]:
    """Verify Python version, required packages, and FFmpeg availability."""
    py_ok = sys.version_info >= (3, 10)
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

    packages_status: list[dict[str, Any]] = []
    missing: list[str] = []

    for import_name, pip_name, label_vi in REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(import_name)
            ver = getattr(mod, "__version__", "đã cài")
            packages_status.append(
                {
                    "name": pip_name,
                    "label": label_vi,
                    "installed": True,
                    "version": str(ver),
                    "error": "",
                }
            )
        except Exception as exc:
            missing.append(pip_name)
            packages_status.append(
                {
                    "name": pip_name,
                    "label": label_vi,
                    "installed": False,
                    "version": "",
                    "error": str(exc),
                }
            )

    ffmpeg_info = resolve_ffmpeg()
    ok = py_ok and len(missing) == 0 and ffmpeg_info["available"]

    issues_vi: list[str] = []
    if not py_ok:
        issues_vi.append(f"Python {py_version} quá cũ, cần Python >= 3.10.")
    if missing:
        issues_vi.append("Thiếu thư viện Python: " + ", ".join(missing))
    if not ffmpeg_info["available"]:
        issues_vi.append(ffmpeg_info["error_vi"])

    message_vi = (
        "Hệ thống Cloud sẵn sàng (FFmpeg + DSP CPU)"
        if ok
        else " | ".join(issues_vi)
    )

    return {
        "ok": ok,
        "python_ok": py_ok,
        "python_version": py_version,
        "ffmpeg": ffmpeg_info,
        "packages": packages_status,
        "missing": missing,
        "message_vi": message_vi,
    }
