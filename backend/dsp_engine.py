"""Offline CPU DSP mastering engine for Tín Jay Remaster Cloud (low-RAM optimized for 512MB Render Free)."""

from __future__ import annotations

import gc
import math
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import matchering as mg
import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from pedalboard import (
    BrickwallLimiter,
    Compressor,
    HighShelfFilter,
    HighpassFilter,
    LowShelfFilter,
    PeakFilter,
    Pedalboard,
    Reverb,
)
from scipy import signal

from backend.presets import PRESETS, resolve_preset_id

TARGET_SR = 48000


def _run_ffmpeg(ffmpeg_exe: str, args: list[str], error_prefix: str) -> None:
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


def decode_to_48k_stereo(
    input_path: Path,
    temp_wav_path: Path,
    ffmpeg_exe: str,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    """Decode any supported audio file (MP3/WAV/etc.) to 48kHz stereo float32."""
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

    audio, sr = sf.read(str(temp_wav_path), dtype="float32", always_2d=True)
    if audio.shape[0] == 0:
        raise ValueError("File âm thanh rỗng hoặc không có dữ liệu audio hợp lệ.")
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    elif audio.shape[1] > 2:
        audio = np.ascontiguousarray(audio[:, :2], dtype=np.float32)

    np.nan_to_num(audio, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    duration_sec = float(audio.shape[0] / sr)
    return audio, sr, {"duration_sec": duration_sec, "samples": int(audio.shape[0])}


def measure_lufs(audio: np.ndarray, sr: int) -> float:
    """Measure integrated LUFS using ITU-R BS.1770 / EBU R128 via pyloudnorm."""
    min_samples = int(sr * 0.5)
    sample_audio = audio
    if audio.shape[0] < min_samples:
        pad = np.zeros((min_samples - audio.shape[0], audio.shape[1]), dtype=np.float32)
        sample_audio = np.vstack([audio, pad])

    meter = pyln.Meter(sr)
    lufs = float(meter.integrated_loudness(sample_audio))
    if not math.isfinite(lufs):
        return -70.0
    return round(lufs, 2)


def measure_true_peak_dbtp(audio: np.ndarray, chunk_samples: int = 96000) -> float:
    """Measure 4x oversampled True Peak in dBTP using small chunks (low RAM)."""
    n = audio.shape[0]
    if n == 0:
        return -70.0

    # 96000 samples = 2 seconds @ 48kHz -> ~3MB temp buffer instead of ~900MB
    overlap = 64
    max_peak = 0.0
    for start in range(0, n, chunk_samples):
        end = min(n, start + chunk_samples)
        c_start = max(0, start - overlap)
        c_end = min(n, end + overlap)
        chunk = audio[c_start:c_end]
        oversampled = signal.resample_poly(chunk, up=4, down=1, axis=0)
        p = float(np.max(np.abs(oversampled)))
        if p > max_peak:
            max_peak = p
        del oversampled

    dbtp = 20.0 * math.log10(max(max_peak, 1e-12))
    return round(dbtp, 2)


def measure_dynamic_range_db(audio: np.ndarray, sr: int) -> float:
    """Compute TT-DR style dynamic range block-by-block without copying full array."""
    n = audio.shape[0]
    if n == 0:
        return 0.0

    block_len = max(1, int(sr * 3))
    num_blocks = max(1, n // block_len)

    if num_blocks == 1:
        rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
        peak = float(np.max(np.abs(audio)))
        if rms < 1e-12 or peak < 1e-12:
            return 0.0
        dr = 20.0 * math.log10(peak) - 20.0 * math.log10(rms)
        return round(float(np.clip(dr, 0.0, 30.0)), 2)

    block_rms = np.empty(num_blocks, dtype=np.float64)
    block_peaks = np.empty(num_blocks, dtype=np.float64)
    for i in range(num_blocks):
        blk = audio[i * block_len : (i + 1) * block_len]
        block_rms[i] = math.sqrt(float(np.mean(np.square(blk, dtype=np.float32))))
        block_peaks[i] = float(np.max(np.abs(blk)))

    sorted_rms = np.sort(block_rms)[::-1]
    top_count = max(1, int(math.ceil(0.2 * len(sorted_rms))))
    rms_top20 = float(np.sqrt(np.mean(sorted_rms[:top_count] ** 2)))

    sorted_peaks = np.sort(block_peaks)[::-1]
    ref_peak = float(sorted_peaks[1] if len(sorted_peaks) > 1 else sorted_peaks[0])

    if rms_top20 < 1e-12 or ref_peak < 1e-12:
        return 0.0

    dr = 20.0 * math.log10(ref_peak) - 20.0 * math.log10(rms_top20)
    return round(float(np.clip(dr, 0.0, 30.0)), 2)


def compute_spectrum(audio: np.ndarray, sr: int, num_bands: int = 64) -> dict[str, list[float]]:
    """Compute smoothed 64-band logarithmic frequency spectrum (25Hz - 19kHz) in dB."""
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


def compute_waveform_peaks(audio: np.ndarray, num_buckets: int = 220) -> list[float]:
    """Compute normalized peak envelope buckets without allocating full mono copy."""
    n = audio.shape[0]
    if n == 0:
        return [0.0] * num_buckets
    if n < num_buckets:
        mono = np.max(np.abs(audio), axis=1)
        padded = np.interp(
            np.linspace(0, len(mono) - 1, num_buckets),
            np.arange(len(mono)),
            mono,
        )
        return [round(float(np.clip(v, 0.0, 1.0)), 4) for v in padded]

    edges = np.linspace(0, n, num_buckets + 1, dtype=int)
    peaks = [float(np.max(np.abs(audio[edges[i] : edges[i + 1]]))) for i in range(num_buckets)]
    return [round(float(np.clip(v, 0.0, 1.0)), 4) for v in peaks]


def apply_ms_stereo_width(
    audio: np.ndarray,
    sr: int,
    width_percent: float,
    crossover_hz: float = 140.0,
    strict_mono_low: bool = False,
) -> np.ndarray:
    """Adjust stereo width above crossover_hz in-place style (float32, low RAM)."""
    if not strict_mono_low and abs(width_percent - 100.0) < 0.5:
        return audio

    sos = signal.butter(4, float(crossover_hz), btype="lowpass", fs=sr, output="sos")
    low = signal.sosfiltfilt(sos, audio, axis=0).astype(np.float32, copy=False)
    # High band stored directly back into audio to avoid extra full copy
    audio -= low

    low_side_scale = (
        0.0
        if strict_mono_low
        else (0.7 if width_percent > 100.0 else min(1.0, width_percent / 100.0))
    )
    scale = float(np.clip(width_percent / 100.0, 0.0, 1.8))

    # Process in 10s chunks to keep temporary arrays tiny
    chunk_size = sr * 10
    n = audio.shape[0]
    for start in range(0, n, chunk_size):
        end = min(n, start + chunk_size)
        l_ch = low[start:end, 0]
        r_ch = low[start:end, 1]
        l_mid = 0.5 * (l_ch + r_ch)
        l_side = 0.5 * (l_ch - r_ch) * low_side_scale

        h_l = audio[start:end, 0]
        h_r = audio[start:end, 1]
        h_mid = 0.5 * (h_l + h_r)
        h_side = 0.5 * (h_l - h_r) * scale

        audio[start:end, 0] = (l_mid + l_side) + (h_mid + h_side)
        audio[start:end, 1] = (l_mid - l_side) + (h_mid - h_side)

    del low
    return audio


def apply_pedalboard_chain(audio: np.ndarray, sr: int, plugins: list[Any]) -> np.ndarray:
    """Run Spotify Pedalboard plugins on (samples, 2) float32 audio safely."""
    if not plugins:
        return audio
    board = Pedalboard(plugins)
    cs = np.ascontiguousarray(audio.T, dtype=np.float32)
    processed = board(cs, sr)
    del cs
    out = np.ascontiguousarray(processed.T, dtype=np.float32)
    del processed
    return out


def apply_soft_saturation(audio: np.ndarray, drive: float) -> np.ndarray:
    """Apply subtle tanh harmonic saturation in-place."""
    if drive <= 0.0:
        return audio
    k = np.float32(1.0 + float(drive) * 2.5)
    norm = np.float32(math.tanh(float(k)))
    audio *= k
    np.tanh(audio, out=audio)
    audio /= norm
    return audio


def _soft_clip_peaks_inplace(audio: np.ndarray, knee_start: float = 0.92) -> np.ndarray:
    """Softly round extreme transients above knee_start in-place (low RAM)."""
    knee = np.float32(knee_start)
    headroom = np.float32(max(1.0 - knee_start, 1e-6))
    abs_x = np.abs(audio)
    mask = abs_x > knee
    if np.any(mask):
        vals = audio[mask]
        excess = abs_x[mask] - knee
        shaped = knee + headroom * np.tanh(excess / headroom)
        audio[mask] = np.sign(vals) * shaped
    del abs_x, mask
    return audio


def loudness_normalize_and_limit(
    audio: np.ndarray,
    sr: int,
    target_lufs: float,
    ceiling_dbtp: float,
) -> np.ndarray:
    """Iteratively hit target LUFS while strictly respecting True Peak ceiling (low RAM)."""
    work = audio
    limiter_plugins = [
        BrickwallLimiter(ceiling_db=float(ceiling_dbtp), release_ms=60.0, true_peak=True)
    ]

    for _ in range(3):
        cur_lufs = measure_lufs(work, sr)
        if cur_lufs <= -65.0:
            break
        diff_db = float(np.clip(target_lufs - cur_lufs, -24.0, 24.0))
        gain_lin = np.float32(10.0 ** (diff_db / 20.0))
        work *= gain_lin
        work = _soft_clip_peaks_inplace(work, knee_start=0.92)
        work = apply_pedalboard_chain(work, sr, limiter_plugins)
        gc.collect()
        new_lufs = measure_lufs(work, sr)
        if abs(new_lufs - target_lufs) <= 0.25:
            break

    tp = measure_true_peak_dbtp(work)
    if tp > ceiling_dbtp:
        trim_db = (ceiling_dbtp - tp) - 0.05
        work *= np.float32(10.0 ** (trim_db / 20.0))

    return work


def _build_preset_plugins(preset_cfg: dict[str, Any], warmth_db: float, air_db: float) -> list[Any]:
    plugins: list[Any] = [HighpassFilter(cutoff_frequency_hz=float(preset_cfg["hpf_hz"]))]

    for band in preset_cfg["eq_bands"]:
        btype = band["type"]
        freq = float(band["freq"])
        gain = float(band["gain_db"])
        q = float(band["q"])
        if btype == "low_shelf":
            plugins.append(LowShelfFilter(cutoff_frequency_hz=freq, gain_db=gain, q=q))
        elif btype == "high_shelf":
            plugins.append(HighShelfFilter(cutoff_frequency_hz=freq, gain_db=gain, q=q))
        elif btype == "peak":
            plugins.append(PeakFilter(cutoff_frequency_hz=freq, gain_db=gain, q=q))

    if abs(warmth_db) >= 0.05:
        plugins.append(LowShelfFilter(cutoff_frequency_hz=110.0, gain_db=float(warmth_db), q=0.707))
    if abs(air_db) >= 0.05:
        plugins.append(HighShelfFilter(cutoff_frequency_hz=9500.0, gain_db=float(air_db), q=0.707))

    comp = preset_cfg["compressor"]
    plugins.append(
        Compressor(
            threshold_db=float(comp["threshold_db"]),
            ratio=float(comp["ratio"]),
            attack_ms=float(comp["attack_ms"]),
            release_ms=float(comp["release_ms"]),
        )
    )

    rev = preset_cfg.get("reverb")
    if rev:
        plugins.append(
            Reverb(
                room_size=float(rev["room_size"]),
                damping=float(rev["damping"]),
                wet_level=float(rev["wet_level"]),
                dry_level=float(rev["dry_level"]),
                width=float(rev["width"]),
            )
        )

    return plugins


def _match_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    if audio.shape[0] == target_samples:
        return audio
    if audio.shape[0] > target_samples:
        return np.ascontiguousarray(audio[:target_samples], dtype=np.float32)
    pad = np.zeros((target_samples - audio.shape[0], audio.shape[1]), dtype=np.float32)
    return np.vstack([audio, pad])


def _estimate_bpm_and_pulse(audio: np.ndarray, sr: int) -> tuple[float, float]:
    """Estimate BPM (65-165) and rhythmic pulse strength using scipy onset autocorrelation."""
    n = audio.shape[0]
    if n < sr * 2:
        return 100.0, 0.0

    max_samples = sr * 45
    if n > max_samples:
        start = (n - max_samples) // 2
        seg = audio[start : start + max_samples]
    else:
        seg = audio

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
    best_idx = int(np.argmax(scores))
    best_lag = int(lags[best_idx])
    bpm = round(float(60.0 * fps / best_lag), 1)
    pulse = round(float(np.clip(ac[best_lag], 0.0, 1.0)), 3)
    return bpm, pulse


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
    bass_e = float(np.sum(psd[(freqs >= 35.0) & (freqs <= 130.0)]))
    mid_e = float(np.sum(psd[(freqs >= 350.0) & (freqs <= 3500.0)]))
    high_e = float(np.sum(psd[(freqs >= 4000.0) & (freqs <= 12000.0)]))

    bass_ratio = bass_e / total_energy
    mid_ratio = mid_e / total_energy
    high_ratio = high_e / total_energy
    dr_db = measure_dynamic_range_db(audio, sr)
    lufs = measure_lufs(audio, sr)
    bpm, pulse = _estimate_bpm_and_pulse(audio, sr)

    if (bass_ratio >= 0.34 and bpm >= 122.0) or (bpm >= 130.0 and bass_ratio >= 0.27):
        rec_id = "vinahouse"
        reason_vi = f"Phát hiện dải trầm mạnh ({bass_ratio * 100:.0f}%) và nhịp nhanh (~{bpm:.0f} BPM)"
    elif 112.0 <= bpm <= 132.0 and pulse >= 0.24 and 0.16 <= bass_ratio < 0.34:
        rec_id = "chachacha_dance"
        reason_vi = f"Phát hiện nhịp điệu nảy rõ (~{bpm:.0f} BPM, pulse {pulse:.2f})"
    elif bpm <= 96.0 and high_ratio < 0.14 and bass_ratio < 0.26:
        rec_id = "bolero"
        reason_vi = f"Phát hiện tiết tấu chậm (~{bpm:.0f} BPM), tập trung trung âm mộc ({mid_ratio * 100:.0f}%)"
    elif bpm <= 106.0 or (dr_db >= 9.0 and bass_ratio < 0.24):
        rec_id = "ballad_acoustic"
        reason_vi = f"Phát hiện dải động thoáng ({dr_db:.1f} dB) & tiết tấu vừa (~{bpm:.0f} BPM)"
    else:
        rec_id = "pop_rock"
        reason_vi = f"Phát hiện phổ tần cân bằng, năng lượng hiện đại (~{bpm:.0f} BPM)"

    return {
        "preset_id": rec_id,
        "preset_name_vi": PRESETS[rec_id]["name_vi"],
        "reason_vi": reason_vi,
        "features": {
            "bpm": bpm,
            "pulse_strength": pulse,
            "bass_ratio_pct": round(bass_ratio * 100.0, 1),
            "mid_ratio_pct": round(mid_ratio * 100.0, 1),
            "high_ratio_pct": round(high_ratio * 100.0, 1),
            "dynamic_range_db": dr_db,
            "lufs": lufs,
        },
    }


def _sanitize_stem(stem: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in stem).strip()
    cleaned = "_".join(cleaned.split())
    return cleaned[:64] or "TinJay_Audio"


def process_remaster(
    input_path: Path,
    job_dir: Path,
    ffmpeg_exe: str,
    original_stem: str,
    mode: str = "preset",
    preset_id: str = "ballad_acoustic",
    warmth_db: float = 0.0,
    air_db: float = 0.0,
    stereo_width: float | None = None,
    target_lufs: float | None = None,
    reference_path: Path | None = None,
    override_reference_tweaks: bool = False,
) -> dict[str, Any]:
    """Run full remastering pipeline inside job_dir with minimal RAM footprint."""
    job_dir.mkdir(parents=True, exist_ok=True)

    decoded_orig_wav = job_dir / "_decoded_original.wav"
    temp_artifacts: list[Path] = [decoded_orig_wav]

    try:
        orig_audio, sr, meta = decode_to_48k_stereo(input_path, decoded_orig_wav, ffmpeg_exe)
        orig_samples = orig_audio.shape[0]

        # Measure original & write preview BEFORE remastering so we never hold 2 full copies in RAM
        before_metrics = {
            "lufs": measure_lufs(orig_audio, sr),
            "true_peak_dbtp": measure_true_peak_dbtp(orig_audio),
            "dynamic_range_db": measure_dynamic_range_db(orig_audio, sr),
        }
        spec_before = compute_spectrum(orig_audio, sr)
        wave_before = compute_waveform_peaks(orig_audio)

        orig_preview_path = job_dir / "original_preview.wav"
        np.clip(orig_audio, -1.0, 1.0, out=orig_audio)
        sf.write(str(orig_preview_path), orig_audio, sr, subtype="PCM_16")

        warmth_db = float(np.clip(warmth_db, -6.0, 6.0))
        air_db = float(np.clip(air_db, -6.0, 6.0))
        auto_detected: dict[str, Any] | None = None

        if mode == "reference":
            if reference_path is None or not reference_path.exists():
                raise ValueError("Chế độ Match Reference yêu cầu tải lên bài hát mẫu.")

            decoded_ref_wav = job_dir / "_decoded_reference.wav"
            mg_target_wav = job_dir / "_mg_target.wav"
            mg_ref_wav = job_dir / "_mg_ref.wav"
            mg_out_wav = job_dir / "_mg_matched.wav"
            temp_artifacts.extend([decoded_ref_wav, mg_target_wav, mg_ref_wav, mg_out_wav])

            sf.write(str(mg_target_wav), orig_audio, sr, subtype="PCM_24")
            del orig_audio
            gc.collect()

            ref_audio, _, _ = decode_to_48k_stereo(reference_path, decoded_ref_wav, ffmpeg_exe)
            sf.write(str(mg_ref_wav), ref_audio, sr, subtype="PCM_24")
            del ref_audio
            gc.collect()

            mg.process(
                target=str(mg_target_wav),
                reference=str(mg_ref_wav),
                results=[mg.pcm24(str(mg_out_wav))],
                config=mg.Config(internal_sample_rate=TARGET_SR),
            )
            remastered, matched_sr = sf.read(str(mg_out_wav), dtype="float32", always_2d=True)
            if matched_sr != sr:
                remastered = signal.resample_poly(
                    remastered, up=sr, down=matched_sr, axis=0
                ).astype(np.float32)
            remastered = _match_length(remastered, orig_samples)

            if override_reference_tweaks:
                eq_plugins: list[Any] = []
                if abs(warmth_db) >= 0.05:
                    eq_plugins.append(LowShelfFilter(cutoff_frequency_hz=110.0, gain_db=warmth_db, q=0.707))
                if abs(air_db) >= 0.05:
                    eq_plugins.append(HighShelfFilter(cutoff_frequency_hz=9500.0, gain_db=air_db, q=0.707))
                if eq_plugins:
                    remastered = apply_pedalboard_chain(remastered, sr, eq_plugins)
                width_val = float(np.clip(stereo_width if stereo_width is not None else 100.0, 50.0, 160.0))
                remastered = apply_ms_stereo_width(remastered, sr, width_val)
                lufs_goal = float(np.clip(target_lufs if target_lufs is not None else -14.0, -18.0, -7.0))
                remastered = loudness_normalize_and_limit(remastered, sr, lufs_goal, ceiling_dbtp=-1.0)
            else:
                tp = measure_true_peak_dbtp(remastered)
                if tp > -0.5:
                    remastered *= np.float32(10.0 ** ((-0.5 - tp) / 20.0))
            effective_preset_id = "reference"
        else:
            if mode == "auto":
                auto_detected = analyze_track_and_recommend_preset(orig_audio, sr)
                canonical_id = auto_detected["preset_id"]
                preset_cfg = PRESETS[canonical_id]
                width_val = float(preset_cfg["default_width"])
                lufs_goal = float(preset_cfg["target_lufs"])
                warmth_db = float(preset_cfg.get("default_warmth_db", 0.0))
                air_db = float(preset_cfg.get("default_air_db", 0.0))
            else:
                canonical_id = resolve_preset_id(preset_id)
                if canonical_id not in PRESETS:
                    raise ValueError(f"Preset '{preset_id}' không tồn tại.")
                preset_cfg = PRESETS[canonical_id]
                width_val = float(
                    np.clip(
                        stereo_width if stereo_width is not None else preset_cfg["default_width"],
                        50.0,
                        160.0,
                    )
                )
                lufs_goal = float(
                    np.clip(
                        target_lufs if target_lufs is not None else preset_cfg["target_lufs"],
                        -18.0,
                        -7.0,
                    )
                )
            ceiling = float(preset_cfg["ceiling_dbtp"])

            plugins = _build_preset_plugins(preset_cfg, warmth_db=warmth_db, air_db=air_db)
            remastered = apply_pedalboard_chain(orig_audio, sr, plugins)
            del orig_audio
            gc.collect()

            remastered = apply_ms_stereo_width(
                remastered,
                sr,
                width_val,
                crossover_hz=float(preset_cfg.get("mono_bass_hz", 140.0)),
                strict_mono_low=bool(preset_cfg.get("strict_mono_bass", False)),
            )
            remastered = apply_soft_saturation(remastered, float(preset_cfg.get("saturation_drive", 0.0)))
            remastered = loudness_normalize_and_limit(remastered, sr, lufs_goal, ceiling_dbtp=ceiling)
            remastered = _match_length(remastered, orig_samples)
            effective_preset_id = canonical_id

        after_metrics = {
            "lufs": measure_lufs(remastered, sr),
            "true_peak_dbtp": measure_true_peak_dbtp(remastered),
            "dynamic_range_db": measure_dynamic_range_db(remastered, sr),
        }

        spec_after = compute_spectrum(remastered, sr)
        wave_after = compute_waveform_peaks(remastered)

        np.clip(remastered, -1.0, 1.0, out=remastered)

        remaster_preview_path = job_dir / "remastered_preview.wav"
        sf.write(str(remaster_preview_path), remastered, sr, subtype="PCM_16")

        safe_stem = _sanitize_stem(original_stem)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        mode_tag = "MatchRef" if effective_preset_id == "reference" else effective_preset_id
        wav_filename = f"{safe_stem}_{mode_tag}_{stamp}_24bit48k.wav"
        mp3_filename = f"{safe_stem}_{mode_tag}_{stamp}_320kbps.mp3"

        wav_24_path = job_dir / "remastered_24bit_48khz.wav"
        mp3_320_path = job_dir / "remastered_320kbps.mp3"

        sf.write(str(wav_24_path), remastered, sr, subtype="PCM_24")
        del remastered
        gc.collect()

        _run_ffmpeg(
            ffmpeg_exe,
            [
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(wav_24_path),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "320k",
                "-ar",
                str(TARGET_SR),
                "-ac",
                "2",
                str(mp3_320_path),
            ],
            "Lỗi xuất file MP3 320kbps bằng FFmpeg",
        )

        return {
            "job_id": job_dir.name,
            "duration_sec": round(meta["duration_sec"], 2),
            "sample_rate": sr,
            "mode": mode,
            "preset_id": effective_preset_id,
            "auto_detected": auto_detected,
            "metrics": {
                "before": before_metrics,
                "after": after_metrics,
            },
            "spectrum": {
                "freqs": spec_before["freqs"],
                "before_db": spec_before["db"],
                "after_db": spec_after["db"],
            },
            "waveform": {
                "before": wave_before,
                "after": wave_after,
            },
            "files": {
                "wav_size_bytes": wav_24_path.stat().st_size,
                "mp3_size_bytes": mp3_320_path.stat().st_size,
                "wav_filename": wav_filename,
                "mp3_filename": mp3_filename,
            },
        }
    finally:
        for artifact in temp_artifacts:
            artifact.unlink(missing_ok=True)
        gc.collect()