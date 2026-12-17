"""Ultra-low-RAM FFmpeg streaming DSP mastering engine for Tín Jay Remaster Cloud."""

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


def _run_ffmpeg(ffmpeg_exe: str, args: list[str], error_prefix: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run([ffmpeg_exe, *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        tail = detail[-500:] if len(detail) > 500 else detail
        raise RuntimeError(f"{error_prefix}: {tail}")
    return proc


def _db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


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
) -> dict[str, Any]:
    af = f"loudnorm=I={target_lufs:.2f}:TP={ceiling_dbtp:.2f}:LRA=11:print_format=json"
    proc = _run_ffmpeg(
        ffmpeg_exe,
        ["-hide_banner", "-nostats", "-i", str(wav_path), "-af", af, "-f", "null", "-"],
        "Không thể đo LUFS/True Peak bằng FFmpeg",
    )
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr or "", flags=re.DOTALL)
    data: dict[str, Any] = {}
    if matches:
        try:
            data = json.loads(matches[-1])
        except json.JSONDecodeError:
            data = {}
    return {
        "lufs": round(_safe_float(data.get("input_i"), -70.0), 2),
        "true_peak_dbtp": round(_safe_float(data.get("input_tp"), -70.0), 2),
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
    _run_ffmpeg(
        ffmpeg_exe,
        [
            "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(input_path), "-vn",
            "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_f32le",
            str(temp_wav_path),
        ],
        "Không thể giải mã file âm thanh bằng FFmpeg",
    )
    with sf.SoundFile(str(temp_wav_path)) as f:
        sr = int(f.samplerate)
        total_frames = int(len(f))
        if total_frames == 0:
            raise ValueError("File âm thanh rỗng hoặc không có dữ liệu audio hợp lệ.")
        max_frames = sr * 45
        if total_frames > max_frames:
            f.seek((total_frames - max_frames) // 2)
            audio = f.read(max_frames, dtype="float32", always_2d=True)
        else:
            audio = f.read(total_frames, dtype="float32", always_2d=True)

    np.nan_to_num(audio, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    return audio, sr, {"duration_sec": float(total_frames / sr), "samples": total_frames}


def _calc_dr(block_rms: list[float], block_peaks: list[float]) -> float:
    if not block_rms:
        return 0.0
    sorted_rms = sorted(block_rms, reverse=True)
    top_count = max(1, int(math.ceil(0.2 * len(sorted_rms))))
    rms_top20 = math.sqrt(sum(r * r for r in sorted_rms[:top_count]) / top_count)
    sorted_peaks = sorted(block_peaks, reverse=True)
    ref_peak = sorted_peaks[1] if len(sorted_peaks) > 1 else sorted_peaks[0]
    if rms_top20 < 1e-12 or ref_peak < 1e-12:
        return 0.0
    dr = 20.0 * math.log10(ref_peak) - 20.0 * math.log10(rms_top20)
    return round(float(np.clip(dr, 0.0, 30.0)), 2)


def measure_dynamic_range_db_from_file(wav_path: Path) -> float:
    rms_list: list[float] = []
    peak_list: list[float] = []
    with sf.SoundFile(str(wav_path)) as f:
        block_len = max(1, int(f.samplerate * 3))
        while True:
            blk = f.read(block_len, dtype="float32", always_2d=True)
            if blk.shape[0] == 0:
                break
            if blk.shape[0] < block_len and rms_list:
                break
            rms_list.append(math.sqrt(float(np.mean(np.square(blk, dtype=np.float32)))))
            peak_list.append(float(np.max(np.abs(blk))))
    return _calc_dr(rms_list, peak_list)


def measure_dynamic_range_db(audio: np.ndarray, sr: int) -> float:
    n = audio.shape[0]
    if n == 0:
        return 0.0
    block_len = max(1, int(sr * 3))
    num_blocks = max(1, n // block_len)
    rms_list = []
    peak_list = []
    for i in range(num_blocks):
        blk = audio[i * block_len : (i + 1) * block_len]
        rms_list.append(math.sqrt(float(np.mean(np.square(blk, dtype=np.float32)))))
        peak_list.append(float(np.max(np.abs(blk))))
    return _calc_dr(rms_list, peak_list)


def compute_spectrum_from_file(wav_path: Path, num_bands: int = 64) -> dict[str, list[float]]:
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
        mono, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg // 2, scaling="spectrum"
    )
    del mono

    centers = np.geomspace(25.0, 19000.0, num_bands)
    log_centers = np.log10(centers)
    half_step = 0.5 * (log_centers[1] - log_centers[0])
    band_db = np.zeros(num_bands, dtype=np.float64)
    for i, lc in enumerate(log_centers):
        mask = (freqs >= 10.0 ** (lc - half_step)) & (freqs <= 10.0 ** (lc + half_step))
        val = float(np.mean(psd[mask])) if np.any(mask) else float(psd[int(np.argmin(np.abs(freqs - centers[i])))])
        band_db[i] = 10.0 * math.log10(max(val, 1e-15))

    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float64)
    smoothed = np.convolve(np.pad(band_db, 1, mode="edge"), kernel, mode="valid")
    return {
        "freqs": [round(float(f), 1) for f in centers],
        "db": [round(float(v), 2) for v in smoothed],
    }


def compute_waveform_peaks_from_file(wav_path: Path, num_buckets: int = 220) -> list[float]:
    peaks = [0.0] * num_buckets
    with sf.SoundFile(str(wav_path)) as f:
        total = len(f)
        if total == 0:
            return peaks
        bucket_size = total / num_buckets
        pos = 0
        while True:
            chunk = f.read(TARGET_SR * 5, dtype="float32", always_2d=True)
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

    env = np.sqrt(np.mean(kick_band[: num_frames * hop].reshape(num_frames, hop) ** 2, axis=1))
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
    best_lag = int(lags[int(np.argmax(ac[min_lag : max_lag + 1] * (0.75 + 0.25 * prior)))])
    return round(float(60.0 * fps / best_lag), 1), round(float(np.clip(ac[best_lag], 0.0, 1.0)), 3)


def analyze_track_and_recommend_preset(audio: np.ndarray, sr: int) -> dict[str, Any]:
    mono = 0.5 * (audio[:, 0] + audio[:, 1])
    nperseg = min(8192, max(256, len(mono)))
    freqs, psd = signal.welch(
        mono, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg // 2, scaling="spectrum"
    )
    del mono

    total_e = float(np.sum(psd[(freqs >= 30.0) & (freqs <= 16000.0)])) + 1e-15
    bass_ratio = float(np.sum(psd[(freqs >= 35.0) & (freqs <= 130.0)])) / total_e
    mid_ratio = float(np.sum(psd[(freqs >= 350.0) & (freqs <= 3500.0)])) / total_e
    high_ratio = float(np.sum(psd[(freqs >= 4000.0) & (freqs <= 12000.0)])) / total_e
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
            "lufs": approx_lufs,
        },
    }


def _build_ffmpeg_filtergraph(
    preset_cfg: dict[str, Any] | None,
    warmth_db: float,
    air_db: float,
    width_percent: float,
    include_comp_and_sat: bool = True,
) -> str:
    chain: list[str] = []
    if preset_cfg:
        chain.append(f"highpass=f={float(preset_cfg['hpf_hz']):.1f}:p=2")
        for band in preset_cfg["eq_bands"]:
            btype = band["type"]
            freq, gain, q = float(band["freq"]), float(band["gain_db"]), float(band["q"])
            if btype == "low_shelf":
                chain.append(f"lowshelf=f={freq:.1f}:g={gain:.2f}:w={q:.3f}:t=q")
            elif btype == "high_shelf":
                chain.append(f"highshelf=f={freq:.1f}:g={gain:.2f}:w={q:.3f}:t=q")
            elif btype == "peak":
                chain.append(f"equalizer=f={freq:.1f}:t=q:w={q:.3f}:g={gain:.2f}")

    if abs(warmth_db) >= 0.05:
        chain.append(f"lowshelf=f=110.0:g={warmth_db:.2f}:w=0.707:t=q")
    if abs(air_db) >= 0.05:
        chain.append(f"highshelf=f=9500.0:g={air_db:.2f}:w=0.707:t=q")

    if include_comp_and_sat and preset_cfg:
        comp = preset_cfg["compressor"]
        th_lin = _db_to_linear(float(comp["threshold_db"]))
        chain.append(
            f"acompressor=threshold={th_lin:.5f}:ratio={float(comp['ratio']):.2f}"
            f":attack={float(comp['attack_ms']):.1f}:release={float(comp['release_ms']):.1f}:knee=2.8"
        )
        sat_drive = float(preset_cfg.get("saturation_drive", 0.0))
        if sat_drive > 0.0:
            g_pre = 1.0 + sat_drive * 1.6
            g_post = 1.0 / math.tanh(g_pre)
            chain.append(f"volume={g_pre:.3f},asoftclip=type=tanh,volume={g_post:.3f}")

    scale = float(np.clip(width_percent / 100.0, 0.05, 1.8))
    xo = float(preset_cfg.get("mono_bass_hz", 140.0)) if preset_cfg else 140.0
    strict_mono = bool(preset_cfg.get("strict_mono_bass", False)) if preset_cfg else False
    pre = ",".join(chain) if chain else "anull"

    if strict_mono or abs(scale - 1.0) >= 0.01:
        lo = (
            f"lowpass=f={xo:.1f}:p=2,"
            + (
                "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1"
                if strict_mono
                else f"stereotools=mlev=1:slev={min(1.0, scale):.3f}"
            )
        )
        hi = f"highpass=f={xo:.1f}:p=2,stereotools=mlev=1:slev={scale:.3f}"
        return f"{pre},asplit=2[__lo][__hi];[__lo]{lo}[__lo_o];[__hi]{hi}[__hi_o];[__lo_o][__hi_o]amix=inputs=2:normalize=0"
    return pre


def _apply_loudnorm_pass(
    ffmpeg_exe: str,
    src_wav: Path,
    dst_wav: Path,
    lufs_goal: float,
    ceiling: float,
) -> None:
    p1 = _measure_lufs_tp_ffmpeg(ffmpeg_exe, src_wav, lufs_goal, ceiling)
    lim_lin = _db_to_linear(ceiling)
    ln_af = (
        f"loudnorm=I={lufs_goal:.2f}:TP={ceiling:.2f}:LRA=11"
        f":measured_I={p1['input_i_raw']}:measured_TP={p1['input_tp_raw']}"
        f":measured_LRA={p1['input_lra_raw']}:measured_thresh={p1['input_thresh_raw']}"
        f":offset={p1['target_offset_raw']}:linear=true,"
        f"alimiter=limit={lim_lin:.5f}:attack=5:release=60:level=false"
    )
    _run_ffmpeg(
        ffmpeg_exe,
        [
            "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_wav), "-af", ln_af,
            "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_s24le",
            str(dst_wav),
        ],
        "Lỗi chuẩn hóa LUFS & Limiter bằng FFmpeg",
    )


def _sanitize_stem(stem: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in stem).strip()
    return "_".join(cleaned.split())[:64] or "TinJay_Audio"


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
    job_dir.mkdir(parents=True, exist_ok=True)
    decoded_orig_wav = job_dir / "_decoded_original.wav"
    dsp_stage_wav = job_dir / "_dsp_stage.wav"
    temp_artifacts: list[Path] = [decoded_orig_wav, dsp_stage_wav]

    try:
        sample_slice, sr, meta = decode_to_48k_stereo(input_path, decoded_orig_wav, ffmpeg_exe)
        orig_stats = _measure_lufs_tp_ffmpeg(ffmpeg_exe, decoded_orig_wav)
        before_metrics = {
            "lufs": orig_stats["lufs"],
            "true_peak_dbtp": orig_stats["true_peak_dbtp"],
            "dynamic_range_db": measure_dynamic_range_db_from_file(decoded_orig_wav),
        }
        spec_before = compute_spectrum_from_file(decoded_orig_wav)
        wave_before = compute_waveform_peaks_from_file(decoded_orig_wav)

        orig_preview_path = job_dir / "original_preview.wav"
        _run_ffmpeg(
            ffmpeg_exe,
            [
                "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(decoded_orig_wav),
                "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_s16le",
                str(orig_preview_path),
            ],
            "Lỗi tạo file nghe thử gốc",
        )

        warmth_db = float(np.clip(warmth_db, -6.0, 6.0))
        air_db = float(np.clip(air_db, -6.0, 6.0))
        auto_detected: dict[str, Any] | None = None
        wav_24_path = job_dir / "remastered_24bit_48khz.wav"
        remaster_preview_path = job_dir / "remastered_preview.wav"
        mp3_320_path = job_dir / "remastered_320kbps.mp3"

        if mode == "reference":
            if reference_path is None or not reference_path.exists():
                raise ValueError("Chế độ Match Reference yêu cầu tải lên bài hát mẫu.")
            import matchering as mg

            decoded_ref_wav = job_dir / "_decoded_reference.wav"
            mg_out_wav = job_dir / "_mg_matched.wav"
            temp_artifacts.extend([decoded_ref_wav, mg_out_wav])

            _run_ffmpeg(
                ffmpeg_exe,
                [
                    "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(reference_path), "-vn",
                    "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_s24le",
                    str(decoded_ref_wav),
                ],
                "Không thể giải mã bài hát mẫu (Reference)",
            )
            del sample_slice
            gc.collect()

            mg.process(
                target=str(decoded_orig_wav),
                reference=str(decoded_ref_wav),
                results=[mg.pcm24(str(mg_out_wav))],
                config=mg.Config(internal_sample_rate=TARGET_SR),
            )
            gc.collect()

            if override_reference_tweaks:
                w = float(np.clip(stereo_width if stereo_width is not None else 100.0, 50.0, 160.0))
                lg = float(np.clip(target_lufs if target_lufs is not None else -14.0, -18.0, -7.0))
                fg = _build_ffmpeg_filtergraph(None, warmth_db, air_db, w, include_comp_and_sat=False)
                _run_ffmpeg(
                    ffmpeg_exe,
                    [
                        "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(mg_out_wav), "-filter_complex", fg,
                        "-c:a", "pcm_f32le", str(dsp_stage_wav),
                    ],
                    "Lỗi tinh chỉnh Match Reference bằng FFmpeg",
                )
                _apply_loudnorm_pass(ffmpeg_exe, dsp_stage_wav, wav_24_path, lg, -1.0)
            else:
                lim_lin = _db_to_linear(-0.5)
                _run_ffmpeg(
                    ffmpeg_exe,
                    [
                        "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(mg_out_wav),
                        "-af", f"alimiter=limit={lim_lin:.5f}:attack=5:release=60:level=false",
                        "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_s24le",
                        str(wav_24_path),
                    ],
                    "Lỗi xuất file Match Reference",
                )
            effective_preset_id = "reference"
        else:
            if mode == "auto":
                auto_detected = analyze_track_and_recommend_preset(sample_slice, sr)
                canonical_id = auto_detected["preset_id"]
                preset_cfg = PRESETS[canonical_id]
                w = float(preset_cfg["default_width"])
                lg = float(preset_cfg["target_lufs"])
                warmth_db = float(preset_cfg.get("default_warmth_db", 0.0))
                air_db = float(preset_cfg.get("default_air_db", 0.0))
            else:
                canonical_id = resolve_preset_id(preset_id)
                if canonical_id not in PRESETS:
                    raise ValueError(f"Preset '{preset_id}' không tồn tại.")
                preset_cfg = PRESETS[canonical_id]
                w = float(np.clip(stereo_width if stereo_width is not None else preset_cfg["default_width"], 50.0, 160.0))
                lg = float(np.clip(target_lufs if target_lufs is not None else preset_cfg["target_lufs"], -18.0, -7.0))
            del sample_slice
            gc.collect()

            fg = _build_ffmpeg_filtergraph(preset_cfg, warmth_db, air_db, w, include_comp_and_sat=True)
            _run_ffmpeg(
                ffmpeg_exe,
                [
                    "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(decoded_orig_wav), "-filter_complex", fg,
                    "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_f32le",
                    str(dsp_stage_wav),
                ],
                "Lỗi xử lý bộ lọc âm thanh FFmpeg",
            )
            _apply_loudnorm_pass(ffmpeg_exe, dsp_stage_wav, wav_24_path, lg, float(preset_cfg["ceiling_dbtp"]))
            effective_preset_id = canonical_id

        after_stats = _measure_lufs_tp_ffmpeg(ffmpeg_exe, wav_24_path)
        after_metrics = {
            "lufs": after_stats["lufs"],
            "true_peak_dbtp": after_stats["true_peak_dbtp"],
            "dynamic_range_db": measure_dynamic_range_db_from_file(wav_24_path),
        }
        spec_after = compute_spectrum_from_file(wav_24_path)
        wave_after = compute_waveform_peaks_from_file(wav_24_path)

        _run_ffmpeg(
            ffmpeg_exe,
            [
                "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(wav_24_path),
                "-ar", str(TARGET_SR), "-ac", "2", "-c:a", "pcm_s16le",
                str(remaster_preview_path),
            ],
            "Lỗi tạo file nghe thử sau remaster",
        )
        _run_ffmpeg(
            ffmpeg_exe,
            [
                "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(wav_24_path),
                "-c:a", "libmp3lame", "-b:a", "320k",
                "-ar", str(TARGET_SR), "-ac", "2",
                str(mp3_320_path),
            ],
            "Lỗi xuất file MP3 320kbps bằng FFmpeg",
        )

        safe_stem = _sanitize_stem(original_stem)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        mode_tag = "MatchRef" if effective_preset_id == "reference" else effective_preset_id

        return {
            "job_id": job_dir.name,
            "duration_sec": round(meta["duration_sec"], 2),
            "sample_rate": sr,
            "mode": mode,
            "preset_id": effective_preset_id,
            "auto_detected": auto_detected,
            "metrics": {"before": before_metrics, "after": after_metrics},
            "spectrum": {
                "freqs": spec_before["freqs"],
                "before_db": spec_before["db"],
                "after_db": spec_after["db"],
            },
            "waveform": {"before": wave_before, "after": wave_after},
            "files": {
                "wav_size_bytes": wav_24_path.stat().st_size,
                "mp3_size_bytes": mp3_320_path.stat().st_size,
                "wav_filename": f"{safe_stem}_{mode_tag}_{stamp}_24bit48k.wav",
                "mp3_filename": f"{safe_stem}_{mode_tag}_{stamp}_320kbps.mp3",
            },
        }
    finally:
        for artifact in temp_artifacts:
            artifact.unlink(missing_ok=True)
        gc.collect()