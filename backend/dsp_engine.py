"""Ultra-low-RAM FFmpeg streaming DSP mastering engine for Tín Jay Remaster Cloud (Render Free 512MB)."""

from __future__ import annotations

import gc
import json
import math
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy import signal

from backend.presets import PRESETS, resolve_preset_id

TARGET_SR = 48000


def _run_ffmpeg(
    ffmpeg_exe: str,
    args: list[str],
    error_prefix: str,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [ffmpeg_exe, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        tail = detail[-500:] if len(detail) > 500 else detail
        raise RuntimeError(f"{error_prefix}: {tail}")
    return proc


def _db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def _extract_loudnorm_json(stderr_text: str) -> dict[str, Any]:
    """Extract the JSON block printed by FFmpeg loudnorm filter."""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr_text, flags=re.DOTALL)
    if not matches:
        return {}
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return {}


def _safe_float(val: Any, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _measure_lufs_tp_ffmpeg(
    ffmpeg_exe: str,
    wav_path: Path,
    target_lufs: float = -14.0,
    ceiling_dbtp: float = -1.0,
) -> dict[str, float]:
    """Measure integrated LUFS & True Peak dBTP via FFmpeg streaming (few MB RAM)."""
    af = f"loudnorm=I={target_lufs:.2f}:TP={ceiling_dbtp:.2f}:LRA=11:print_format=json"
    proc = _run_ffmpeg(
        ffmpeg_exe,
        [
            "-hide_banner",
            "-nostats",
            "-i",
            str(wav_path),
            "-af",
            af,
            "-f",
            "null",
            "-",
        ],
        "Không thể đo LUFS/True Peak bằng FFmpeg",
    )
    data = _extract_loudnorm_json(proc.stderr or "")
    lufs = _safe_float(data.get("input_i"), -70.0)
    tp = _safe_float(data.get("input_tp"), -70.0)
    return {
        "lufs": round(lufs, 2),
        "true_peak_dbtp": round(tp, 2),
        "input_i_raw": str(data.get("input_i", "-24.0")),
        "input_tp_raw": str(data.get("input_tp", "-2.0")),
        "input_lra_raw": str(data.get("input_lra", "7.0")),
        "input_thresh_raw": str(data.get("input_thresh", "-34.0")),
        "target_offset_raw": str(data.get("target_offset", "0.0")),
    }


def decode_to_48k_stereo(
    input_path: Path,
    temp_wav_path: Path,
    ffmpeg_exe: str,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    """Decode audio to 48kHz stereo float32 WAV on disk; return short slice for compatibility."""
    _run_ffmpeg(
        ffmpeg_exe,
        [
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_path),
            "-vn",
            "-ar",
            str(TARGET_SR),
            "-ac",
            "2",
            "-c:a",
            "pcm_f32le",
            str(temp_wav_path),
        ],
        "Không thể giải mã file âm thanh bằng FFmpeg",
    )

    with sf.SoundFile(str(temp_wav_path)) as f:
        sr = int(f.samplerate)
        total_frames = int(len(f))
        if total_frames == 0:
            raise ValueError("File âm thanh rỗng hoặc không có dữ liệu audio hợp lệ.")
        # Read at most 45s from the center for /api/auto-detect so RAM stays < 20 MB
        max_frames = sr * 45
        if total_frames > max_frames:
            f.seek((total_frames - max_frames) // 2)
            audio = f.read(max_frames, dtype="float32", always_2d=True)
        else:
            audio = f.read(total_frames, dtype="float32", always_2d=True)

    np.nan_to_num(audio, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    duration_sec = float(total_frames / sr)
    return audio, sr, {"duration_sec": duration_sec, "samples": total_frames}


def measure_dynamic_range_db_from_file(wav_path: Path) -> float:
    """Compute TT-DR dynamic range block-by-block from disk."""
    block_rms_list: list[float] = []
    block_peaks_list: list[float] = []

    with sf.SoundFile(str(wav_path)) as f:
        sr = int(f.samplerate)
        block_len = max(1, int(sr * 3))
        while True:
            blk = f.read(block_len, dtype="float32", always_2d=True)
            if blk.shape[0] == 0:
                break
            if blk.shape[0] < block_len and block_rms_list:
                break
            rms = math.sqrt(float(np.mean(np.square(blk, dtype=np.float32))))
            peak = float(np.max(np.abs(blk)))
            block_rms_list.append(rms)
            block_peaks_list.append(peak)

    if not block_rms_list:
        return 0.0

    sorted_rms = sorted(block_rms_list, reverse=True)
    top_count = max(1, int(math.ceil(0.2 * len(sorted_rms))))
    rms_top20 = math.sqrt(sum(r * r for r in sorted_rms[:top_count]) / top_count)

    sorted_peaks = sorted(block_peaks_list, reverse=True)
    ref_peak = sorted_peaks[1] if len(sorted_peaks) > 1 else sorted_peaks[0]

    if rms_top20 < 1e-12 or ref_peak < 1e-12:
        return 0.0

    dr = 20.0 * math.log10(ref_peak) - 20.0 * math.log10(rms_top20)
    return round(float(np.clip(dr, 0.0, 30.0)), 2)


def measure_dynamic_range_db(audio: np.ndarray, sr: int) -> float:
    """In-memory TT-DR helper for short audio slices (e.g. auto-detect)."""
    n = audio.shape[0]
    if n == 0:
        return 0.0
    block_len = max(1, int(sr * 3))
    num_blocks = max(1, n // block_len)
    if num_blocks == 1:
        rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float32))))
        peak = float(np.max(np.abs(audio)))
        if rms < 1e-12 or peak < 1e-12:
            return 0.0
        dr = 20.0 * math.log10(peak) - 20.0 * math.log10(rms)
        return round(float(np.clip(dr, 0.0, 30.0)), 2)

    block_rms = []
    block_peaks = []
    for i in range(num_blocks):
        blk = audio[i * block_len : (i + 1) * block_len]
        block_rms.append(math.sqrt(float(np.mean(np.square(blk, dtype=np.float32)))))
        block_peaks.append(float(np.max(np.abs(blk))))

    sorted_rms = sorted(block_rms, reverse=True)
    top_count = max(1, int(math.ceil(0.2 * len(sorted_rms))))
    rms_top20 = math.sqrt(sum(r * r for r in sorted_rms[:top_count]) / top_count)
    sorted_peaks = sorted(block_peaks, reverse=True)
    ref_peak = sorted_peaks[1] if len(sorted_peaks) > 1 else sorted_peaks[0]
    if rms_top20 < 1e-12 or ref_peak < 1e-12:
        return 0.0
    dr = 20.0 * math.log10(ref_peak) - 20.0 * math.log10(rms_top20)
    return round(float(np.clip(dr, 0.0, 30.0)), 2)


def compute_spectrum_from_file(wav_path: Path, num_bands: int = 64) -> dict[str, list[float]]:
    """Compute smoothed 64-band log spectrum from disk using a centered 60s window."""
    with sf.SoundFile(str(wav_path)) as f:
        sr = int(f.samplerate)
        total = len(f)
        max_frames = sr * 60
        if total > max_frames:
            f.seek((total - max_frames) // 2)
            audio = f.read(max_frames, dtype="float32", always_2d=True)
        else:
            audio = f.read(total, dtype="float32", always_2d=True)

    mono = 0.5 * (audio[:, 0] + audio[:, 1])
    del audio
    nperseg = min(8192, max(256, len(mono)))
    freqs, psd = signal.welch(
        mono,
        fs=sr,
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        scaling="spectrum",
    )
    del mono

    centers = np.geomspace(25.0, 19000.0, num_bands)
    log_centers = np.log10(centers)
    half_step = 0.5 * (log_centers[1] - log_centers[0])

    band_db = np.zeros(num_bands, dtype=np.float64)
    for i, lc in enumerate(log_centers):
        f_low = 10.0 ** (lc - half_step)
        f_high = 10.0 ** (lc + half_step)
        mask = (freqs >= f_low) & (freqs <= f_high)
        if np.any(mask):
            val = float(np.mean(psd[mask]))
        else:
            idx = int(np.argmin(np.abs(freqs - centers[i])))
            val = float(psd[idx])
        band_db[i] = 10.0 * math.log10(max(val, 1e-15))

    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float64)
    padded = np.pad(band_db, 1, mode="edge")
    smoothed = np.convolve(padded, kernel, mode="valid")

    return {
        "freqs": [round(float(f), 1) for f in centers],
        "db": [round(float(v), 2) for v in smoothed],
    }


def compute_waveform_peaks_from_file(wav_path: Path, num_buckets: int = 220) -> list[float]:
    """Compute normalized peak envelope buckets by streaming chunks from disk."""
    peaks = [0.0] * num_buckets
    with sf.SoundFile(str(wav_path)) as f:
        total = len(f)
        if total == 0:
            return peaks
        bucket_size = total / num_buckets
        pos = 0
        chunk_frames = 48000 * 5
        while True:
            chunk = f.read(chunk_frames, dtype="float32", always_2d=True)
            n = chunk.shape[0]
            if n == 0:
                break
            b_start = min(num_buckets - 1, int(pos / bucket_size))
            b_end = min(num_buckets, int(math.ceil((pos + n) / bucket_size)))
            for b in range(b_start, b_end):
                f_lo = max(0, int(b * bucket_size) - pos)
                f_hi = min(n, int(math.ceil((b + 1) * bucket_size)) - pos)
                if f_hi > f_lo:
                    p = float(np.max(np.abs(chunk[f_lo:f_hi])))
                    if p > peaks[b]:
                        peaks[b] = p
            pos += n
    return [round(float(np.clip(v, 0.0, 1.0)), 4) for v in peaks]


def _estimate_bpm_and_pulse(audio: np.ndarray, sr: int) -> tuple[float, float]:
    n = audio.shape[0]
    if n < sr * 2:
        return 100.0, 0.0
    max_samples = sr * 45
    seg = audio[(n - max_samples) // 2 : (n - max_samples) // 2 + max_samples] if n > max_samples else audio
    mono = 0.5 * (seg[:, 0] + seg[:, 1])
    sos_bp = signal.butter(3, [45.0, 220.0], btype="bandpass", fs=sr, output="sos")
    kick_band = signal.sosfiltfilt(sos_bp, mono)

    hop = max(1, int(sr * 0.01))
    num_frames = len(kick_band) // hop
    if num_frames < 200:
        return 100.0, 0.0

    frames = kick_band[: num_frames * hop].reshape(num_frames, hop)
    env = np.sqrt(np.mean(frames ** 2, axis=1))
    onset = np.maximum(0.0, np.diff(env, prepend=env[0]))
    onset = onset - np.mean(onset)
    norm = float(np.dot(onset, onset))
    if norm < 1e-12:
        return 100.0, 0.0

    ac = signal.correlate(onset, onset, mode="full")[len(onset) - 1 :] / norm
    fps = sr / hop
    min_lag = max(1, int(round(fps * 60.0 / 165.0)))
    max_lag = min(len(ac) - 1, int(round(fps * 60.0 / 65.0)))
    if max_lag <= min_lag:
        return 100.0, 0.0

    lags = np.arange(min_lag, max_lag + 1)
    bpms = 60.0 * fps / lags
    prior = np.exp(-0.5 * ((bpms - 112.0) / 42.0) ** 2)
    scores = ac[min_lag : max_lag + 1] * (0.75 + 0.25 * prior)
    best_lag = int(lags[int(np.argmax(scores))])
    return round(float(60.0 * fps / best_lag), 1), round(float(np.clip(ac[best_lag], 0.0, 1.0)), 3)


def analyze_track_and_recommend_preset(audio: np.ndarray, sr: int) -> dict[str, Any]:
    """Analyze bass/mid/high energy, DR, and BPM to auto-select the best 1-touch preset."""
    mono = 0.5 * (audio[:, 0] + audio[:, 1])
    nperseg = min(8192, max(256, len(mono)))
    freqs, psd = signal.welch(
        mono,
        fs=sr,
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        scaling="spectrum",
    )
    del mono

    total_energy = float(np.sum(psd[(freqs >= 30.0) & (freqs <= 16000.0)])) + 1e-15
    bass_ratio = float(np.sum(psd[(freqs >= 35.0) & (freqs <= 130.0)])) / total_energy
    mid_ratio = float(np.sum(psd[(freqs >= 350.0) & (freqs <= 3500.0)])) / total_energy
    high_ratio = float(np.sum(psd[(freqs >= 4000.0) & (freqs <= 12000.0)])) / total_energy
    dr_db = measure_dynamic_range_db(audio, sr)
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float32))))
    approx_lufs = round(20.0 * math.log10(max(rms, 1e-12)) - 0.69, 2)
    bpm, pulse = _estimate_bpm_and_pulse(audio, sr)

    if (bass_ratio >= 0.34 and bpm >= 122.0) or (bpm >= 130.0 and bass_ratio >= 0.27):
        rec_id = "vinahouse"
        reason_vi = f"Phát hiện dải trầm mạnh ({bass_ratio * 100:.0f}%) và nhịp nhanh (~{bpm:.0f} BPM)"
    elif 112.0 <= bpm <= 132.0 and pulse >= 0.24 and 0.16 <= bass_ratio < 0.34:
        rec_id = "chachacha_dance"
        reason_vi = f"Phát hiện nhịp điệu nảy rõ (~{bpm:.0f} BPM, pulse {pulse:.2f})"
    elif bpm <= 96.0 and high_ratio < 0