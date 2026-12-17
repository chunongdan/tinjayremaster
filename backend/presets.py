"""Smart 1-touch mastering presets and slider metadata for Tín Jay Remaster Cloud."""

from __future__ import annotations

from typing import Any

SLIDER_METADATA: dict[str, dict[str, Any]] = {
    "warmth_db": {
        "label_vi": "Độ ấm (Warmth / Bass)",
        "hint_vi": "Tăng giảm độ dày dải trầm & ấm giọng (110Hz)",
        "min": -6.0,
        "max": 6.0,
        "step": 0.5,
        "unit": "dB",
        "default": 0.0,
    },
    "air_db": {
        "label_vi": "Độ sáng & chi tiết (Air / Clarity)",
        "hint_vi": "Làm thoáng vocal và sáng dải cao (9.5kHz)",
        "min": -6.0,
        "max": 6.0,
        "step": 0.5,
        "unit": "dB",
        "default": 0.0,
    },
    "stereo_width": {
        "label_vi": "Độ rộng không gian (Stereo Width)",
        "hint_vi": "Mở rộng trường âm M/S (giữ Mono dải siêu trầm)",
        "min": 50.0,
        "max": 160.0,
        "step": 1.0,
        "unit": "%",
        "default": 128.0,
    },
    "target_lufs": {
        "label_vi": "Độ căng / lớn (Loudness Target LUFS)",
        "hint_vi": "Chuẩn -14 đến -12 LUFS nghe mượt; -11 đến -9.5 LUFS cho Dance/Remix",
        "min": -18.0,
        "max": -7.0,
        "step": 0.5,
        "unit": "LUFS",
        "default": -13.5,
    },
}

PRESET_ORDER = (
    "ballad_acoustic",
    "pop_rock",
    "bolero",
    "vinahouse",
    "chachacha_dance",
    "clean_suno",
)

PRESET_ALIASES = {
    "ballad": "ballad_acoustic",
    "cham_acoustic_warm": "ballad_acoustic",
    "chachacha": "chachacha_dance",
}

PRESETS: dict[str, dict[str, Any]] = {
    "ballad_acoustic": {
        "id": "ballad_acoustic",
        "name_vi": "Ballad / Acoustic Pro (Rõ Vocal & Rộng Không Gian)",
        "badge_vi": "-13.5 LUFS • Rõ Vocal & Rộng",
        "description_vi": "HPF 35Hz, khử đục 240-320Hz, gọt chói 4.5-5.5kHz, sáng vocal 2.8kHz & air 10.5kHz, Mono <120Hz, Side +28%",
        "target_lufs": -13.5,
        "ceiling_dbtp": -1.0,
        "default_width": 128.0,
        "mono_bass_hz": 120.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 35.0,
        "eq_bands": [
            {"type": "peak", "freq": 280.0, "gain_db": -2.5, "q": 1.2},
            {"type": "peak", "freq": 2800.0, "gain_db": 1.0, "q": 1.5},
            {"type": "peak", "freq": 5000.0, "gain_db": -1.8, "q": 2.0},
            {"type": "high_shelf", "freq": 10500.0, "gain_db": 1.8, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -17.0,
            "ratio": 2.2,
            "attack_ms": 20.0,
            "release_ms": 180.0,
        },
        "reverb": None,
        "saturation_drive": 0.0,
    },
    "pop_rock": {
        "id": "pop_rock",
        "name_vi": "Pop / Pop-Rock (Cân Bằng & Bắt Tai)",
        "badge_vi": "-12.0 LUFS • Cân Bằng & Bắt Tai",
        "description_vi": "HPF 35Hz, chắc nhịp 90Hz, khử đục 250-300Hz, nổi 3kHz & air 11kHz, Mono <120Hz, Side +24%",
        "target_lufs": -12.0,
        "ceiling_dbtp": -1.0,
        "default_width": 124.0,
        "mono_bass_hz": 120.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 35.0,
        "eq_bands": [
            {"type": "peak", "freq": 90.0, "gain_db": 0.8, "q": 1.2},
            {"type": "peak", "freq": 275.0, "gain_db": -2.0, "q": 1.3},
            {"type": "peak", "freq": 3000.0, "gain_db": 1.2, "q": 1.2},
            {"type": "peak", "freq": 4800.0, "gain_db": -1.2, "q": 1.8},
            {"type": "high_shelf", "freq": 11000.0, "gain_db": 1.5, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -16.0,
            "ratio": 2.5,
            "attack_ms": 15.0,
            "release_ms": 130.0,
        },
        "reverb": None,
        "saturation_drive": 0.04,
    },
    "bolero": {
        "id": "bolero",
        "name_vi": "Bolero / Nhạc Xưa (Mộc, Ấm & Rõ Chữ)",
        "badge_vi": "-14.0 LUFS • Mộc, Ấm & Rõ Chữ",
        "description_vi": "HPF 40Hz, giảm ù nhẹ 220-280Hz, rõ chữ 2.2-2.8kHz, chống chói 5-6kHz, nén mềm 1.8:1, Mono <140Hz, Side +15%",
        "target_lufs": -14.0,
        "ceiling_dbtp": -1.0,
        "default_width": 115.0,
        "mono_bass_hz": 140.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 40.0,
        "eq_bands": [
            {"type": "peak", "freq": 250.0, "gain_db": -1.5, "q": 1.3},
            {"type": "peak", "freq": 2500.0, "gain_db": 0.8, "q": 1.2},
            {"type": "peak", "freq": 5500.0, "gain_db": -1.5, "q": 1.8},
            {"type": "high_shelf", "freq": 10000.0, "gain_db": 0.8, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -17.0,
            "ratio": 1.8,
            "attack_ms": 25.0,
            "release_ms": 200.0,
        },
        "reverb": None,
        "saturation_drive": 0.03,
    },
    "vinahouse": {
        "id": "vinahouse",
        "name_vi": "Vinahouse / EDM Remix (Căng Lực & Bén Synth)",
        "badge_vi": "-9.5 LUFS • Căng Lực & Bén Synth",
        "description_vi": "HPF 30Hz, kick/sub nảy 65-85Hz, sạch drop 220-300Hz, bén synth 11kHz, Glue 3:1, Mono <150Hz, Side +32%",
        "target_lufs": -9.5,
        "ceiling_dbtp": -1.0,
        "default_width": 132.0,
        "mono_bass_hz": 150.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 30.0,
        "eq_bands": [
            {"type": "peak", "freq": 75.0, "gain_db": 1.5, "q": 1.4},
            {"type": "peak", "freq": 260.0, "gain_db": -2.5, "q": 1.2},
            {"type": "peak", "freq": 4500.0, "gain_db": -1.5, "q": 1.8},
            {"type": "high_shelf", "freq": 11000.0, "gain_db": 2.0, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -14.0,
            "ratio": 3.0,
            "attack_ms": 10.0,
            "release_ms": 90.0,
        },
        "reverb": None,
        "saturation_drive": 0.14,
    },
    "chachacha_dance": {
        "id": "chachacha_dance",
        "name_vi": "Cha-cha-cha / Rumba / Dance (Nảy Nhịp & Thoáng Tiếng)",
        "badge_vi": "-11.0 LUFS • Nảy Nhịp & Thoáng",
        "description_vi": "HPF 35Hz, trống gõ gọn 85-110Hz, sạch 250-320Hz, sáng giọng/gõ 3-3.5kHz & air 11kHz, Mono <130Hz, Side +25%",
        "target_lufs": -11.0,
        "ceiling_dbtp": -1.0,
        "default_width": 125.0,
        "mono_bass_hz": 130.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 35.0,
        "eq_bands": [
            {"type": "peak", "freq": 98.0, "gain_db": 1.2, "q": 1.3},
            {"type": "peak", "freq": 285.0, "gain_db": -2.0, "q": 1.2},
            {"type": "peak", "freq": 3250.0, "gain_db": 1.0, "q": 1.3},
            {"type": "high_shelf", "freq": 11000.0, "gain_db": 1.5, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -15.5,
            "ratio": 2.5,
            "attack_ms": 15.0,
            "release_ms": 110.0,
        },
        "reverb": None,
        "saturation_drive": 0.06,
    },
    "clean_suno": {
        "id": "clean_suno",
        "name_vi": "Clean Suno AI (Cứu File Đục / Chói Số)",
        "badge_vi": "-13.5 LUFS • Cứu File Đục / Chói",
        "description_vi": "HPF 40Hz, cắt rõ đục -3.0dB ở 200-350Hz, gọt mạnh chói số -2.5dB ở 4.2-6kHz, air 11kHz, Mono <120Hz, Side +18%",
        "target_lufs": -13.5,
        "ceiling_dbtp": -1.0,
        "default_width": 118.0,
        "mono_bass_hz": 120.0,
        "strict_mono_bass": True,
        "default_warmth_db": 0.0,
        "default_air_db": 0.0,
        "hpf_hz": 40.0,
        "eq_bands": [
            {"type": "peak", "freq": 270.0, "gain_db": -3.0, "q": 1.1},
            {"type": "peak", "freq": 5000.0, "gain_db": -2.5, "q": 1.8},
            {"type": "high_shelf", "freq": 11000.0, "gain_db": 1.0, "q": 0.707},
        ],
        "compressor": {
            "threshold_db": -17.0,
            "ratio": 2.0,
            "attack_ms": 20.0,
            "release_ms": 160.0,
        },
        "reverb": None,
        "saturation_drive": 0.0,
    },
}


def resolve_preset_id(preset_id: str) -> str:
    """Resolve legacy aliases to canonical preset IDs."""
    return PRESET_ALIASES.get(preset_id, preset_id)


def get_public_presets_payload() -> dict[str, Any]:
    """Return UI-friendly preset definitions and slider metadata."""
    public_presets = []
    for key in PRESET_ORDER:
        p = PRESETS[key]
        public_presets.append(
            {
                "id": p["id"],
                "name_vi": p["name_vi"],
                "badge_vi": p["badge_vi"],
                "description_vi": p["description_vi"],
                "target_lufs": p["target_lufs"],
                "ceiling_dbtp": p["ceiling_dbtp"],
                "default_width": p["default_width"],
                "default_warmth_db": p["default_warmth_db"],
                "default_air_db": p["default_air_db"],
            }
        )
    return {
        "presets": public_presets,
        "sliders": SLIDER_METADATA,
    }
