"""Automated verification suite for Tín Jay Remaster Cloud (D:\\TinJay-Remaster-Cloud)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

CLOUD_ROOT = Path(__file__).resolve().parent.parent
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

# Use an isolated temporary workdir during automated testing
TEST_WORKDIR = Path(tempfile.mkdtemp(prefix="tinjay_cloud_work_"))
os.environ["TINJAY_WORKDIR"] = str(TEST_WORKDIR)

from app import CLOUD_WORKDIR, MAX_FILE_BYTES, app, cleanup_old_jobs  # noqa: E402
from backend.dsp_engine import process_remaster  # noqa: E402
from backend.env_check import check_environment  # noqa: E402
from backend.presets import PRESET_ORDER  # noqa: E402


def _make_audio(sr: int = 44100, duration_sec: float = 4.0, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.linspace(0, duration_sec, int(sr * duration_sec), endpoint=False)
    bass = 0.22 * np.sin(2 * np.pi * 65.0 * t)
    mud = 0.16 * np.sin(2 * np.pi * 270.0 * t)
    mid = 0.12 * np.sin(2 * np.pi * 440.0 * t)
    harsh = 0.10 * np.sin(2 * np.pi * 5100.0 * t)
    noise = 0.02 * rng.standard_normal(len(t))
    left = bass + mud + mid * 1.05 + harsh + noise
    right = bass + mud * 0.95 + mid * 0.92 + harsh * 0.95 + 0.02 * rng.standard_normal(len(t))
    env = 0.55 + 0.45 * np.abs(np.sin(2 * np.pi * 1.5 * t))
    return np.clip(np.column_stack([left * env, right * env]) * 0.35, -0.95, 0.95)


def _encode_mp3(wav_path: Path, mp3_path: Path, ffmpeg_exe: str) -> None:
    proc = subprocess.run(
        [
            ffmpeg_exe,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(wav_path),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(mp3_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"FFmpeg encode failed: {proc.stderr}"


def run_all_tests() -> None:
    temp_inputs = Path(tempfile.mkdtemp(prefix="tinjay_cloud_inputs_"))
    try:
        print("1. Kiểm tra không còn tham chiếu ổ D: hoặc open-outputs trong source Cloud...")
        forbidden_targets = [
            CLOUD_ROOT / "app.py",
            CLOUD_ROOT / "Dockerfile",
            CLOUD_ROOT / "requirements.txt",
            CLOUD_ROOT / "backend" / "env_check.py",
            CLOUD_ROOT / "backend" / "presets.py",
            CLOUD_ROOT / "backend" / "dsp_engine.py",
            CLOUD_ROOT / "frontend" / "index.html",
            CLOUD_ROOT / "frontend" / "styles.css",
            CLOUD_ROOT / "frontend" / "app.js",
        ]
        for file_path in forbidden_targets:
            txt = file_path.read_text(encoding="utf-8")
            assert "D:\\" not in txt, f"Found D:\\ in {file_path}"
            assert "open-outputs" not in txt, f"Found open-outputs in {file_path}"
            assert "startfile" not in txt, f"Found startfile in {file_path}"
        print("   OK: Mã nguồn Cloud sạch 100%, không chứa đường dẫn cứng ổ D:")

        print("2. Kiểm tra môi trường & FFmpeg...")
        env = check_environment()
        assert env["ok"], f"Environment check failed: {env}"
        ffmpeg_exe = env["ffmpeg"]["path"]
        print(f"   OK: FFmpeg ({env['ffmpeg']['source']}) -> {ffmpeg_exe}")

        src_wav = temp_inputs / "suno_in.wav"
        src_mp3 = temp_inputs / "suno_in.mp3"
        ref_wav = temp_inputs / "ref.wav"
        sf.write(str(src_wav), _make_audio(44100, 4.0, 10), 44100, subtype="PCM_16")
        _encode_mp3(src_wav, src_mp3, ffmpeg_exe)
        sf.write(str(ref_wav), np.clip(_make_audio(48000, 4.0, 88) * 1.4, -0.95, 0.95), 48000, subtype="PCM_24")

        print("3. Kiểm tra 6 Preset + Match Reference trên DSP Cloud...")
        expected_targets = {
            "ballad_acoustic": -13.5,
            "pop_rock": -12.0,
            "bolero": -14.0,
            "vinahouse": -9.5,
            "chachacha_dance": -11.0,
            "clean_suno": -13.5,
        }
        for pid, target_lufs in expected_targets.items():
            jdir = TEST_WORKDIR / f"dsp_{pid}"
            res = process_remaster(
                input_path=src_mp3,
                job_dir=jdir,
                ffmpeg_exe=ffmpeg_exe,
                original_stem="Cloud_Track",
                mode="preset",
                preset_id=pid,
            )
            assert abs(res["metrics"]["after"]["lufs"] - target_lufs) <= 0.6
            assert res["metrics"]["after"]["true_peak_dbtp"] <= -0.95
            assert "wav_path" not in res["files"] and "mp3_path" not in res["files"]
            info = sf.info(str(jdir / "remastered_24bit_48khz.wav"))
            assert info.samplerate == 48000 and info.subtype == "PCM_24" and info.channels == 2
            assert (jdir / "remastered_320kbps.mp3").stat().st_size > 10000
            shutil.rmtree(jdir, ignore_errors=True)
            print(f"   OK [{pid}]: LUFS={res['metrics']['after']['lufs']}, Peak={res['metrics']['after']['true_peak_dbtp']} dBTP")

        print("4. Kiểm tra FastAPI Cloud, branding, 60MB limit & tự xóa tạm 15 phút...")
        with TestClient(app) as client:
            r_home = client.get("/")
            assert r_home.status_code == 200
            assert "Tín Jay Remaster" in r_home.text
            assert "Võ Chánh Tín / Tín Jay Official MV AI" in r_home.text
            assert "Mở thư mục Outputs" not in r_home.text

            r_health = client.get("/api/health")
            assert r_health.status_code == 200
            h = r_health.json()
            assert h["ok"] is True and h["mode"] == "cloud" and h["max_upload_mb"] == 60 and h["ttl_minutes"] == 15

            r_presets = client.get("/api/presets")
            assert r_presets.status_code == 200
            assert [p["id"] for p in r_presets.json()["presets"]] == list(PRESET_ORDER)

            with src_mp3.open("rb") as f:
                r_detect = client.post("/api/auto-detect", files={"file": ("detect.mp3", f, "audio/mpeg")})
            assert r_detect.status_code == 200 and r_detect.json()["preset_id"] in PRESET_ORDER

            with src_mp3.open("rb") as f:
                r_auto = client.post(
                    "/api/remaster",
                    files={"file": ("cloud_auto.mp3", f, "audio/mpeg")},
                    data={"mode": "auto"},
                )
            assert r_auto.status_code == 200, r_auto.text
            auto_data = r_auto.json()
            jid = auto_data["job_id"]
            jpath = CLOUD_WORKDIR / jid
            assert jpath.exists()
            # Raw uploaded input must be deleted immediately after processing
            assert not (jpath / "source_input.mp3").exists()

            r_a = client.get(f"/api/jobs/{jid}/audio/original")
            r_b = client.get(f"/api/jobs/{jid}/audio/remastered")
            r_wav = client.get(f"/api/jobs/{jid}/download/wav")
            r_mp3 = client.get(f"/api/jobs/{jid}/download/mp3")
            assert r_a.status_code == 200 and len(r_a.content) > 1000
            assert r_b.status_code == 200 and len(r_b.content) > 1000
            assert r_wav.status_code == 200 and len(r_wav.content) > 1000
            assert r_mp3.status_code == 200 and len(r_mp3.content) > 1000

            # Test Match Reference route
            with src_mp3.open("rb") as f1, ref_wav.open("rb") as f2:
                r_ref = client.post(
                    "/api/remaster",
                    files={
                        "file": ("cloud_src.mp3", f1, "audio/mpeg"),
                        "reference_file": ("cloud_ref.wav", f2, "audio/wav"),
                    },
                    data={"mode": "reference"},
                )
            assert r_ref.status_code == 200, r_ref.text
            ref_jid = r_ref.json()["job_id"]
            assert not (CLOUD_WORKDIR / ref_jid / "source_input.mp3").exists()
            assert not (CLOUD_WORKDIR / ref_jid / "reference_input.wav").exists()

            # Test 15-minute TTL cleanup
            stale_dir = CLOUD_WORKDIR / "00000000-0000-0000-0000-000000000000"
            stale_dir.mkdir(parents=True, exist_ok=True)
            old_ts = time.time() - (20 * 60)
            os.utime(stale_dir, (old_ts, old_ts))
            removed = cleanup_old_jobs(max_jobs=12, max_age_minutes=15.0, workdir=CLOUD_WORKDIR)
            assert removed >= 1 and not stale_dir.exists()
            assert MAX_FILE_BYTES == 60 * 1024 * 1024

            print(f"   OK [Cloud FastAPI]: Auto, Match Reference, Downloads & 15m TTL cleanup verified")

        print("\nTẤT CẢ KIỂM TRA BẢN CLOUD ĐÃ VƯỢT QUA THÀNH CÔNG!")
    finally:
        shutil.rmtree(temp_inputs, ignore_errors=True)
        shutil.rmtree(TEST_WORKDIR, ignore_errors=True)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run_all_tests()
