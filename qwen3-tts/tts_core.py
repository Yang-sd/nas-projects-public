"""Shared, dependency-light audio and request normalization helpers.

The Mac demo and NAS service use different model runtimes and persistence
adapters.  This module keeps the shared voice/language contract and audio
conversion in one place without importing either runtime.
"""

from __future__ import annotations

import io
import wave
from collections.abc import Mapping
from typing import Any

import numpy as np


SAMPLE_RATE = 24_000

VOICE_OPTIONS = {
    "Serena / 苏瑶": "serena",
    "Vivian / 十三": "vivian",
    "Uncle Fu / 傅叔": "uncle_fu",
    "Ryan / 甜茶": "ryan",
    "Aiden / 艾登": "aiden",
    "Ono Anna / 小野杏": "ono_anna",
    "Sohee / 素熙": "sohee",
    "Eric / 四川-程川": "eric",
    "Dylan / 北京-晓东": "dylan",
}

NAS_VOICES = {
    "Serena": "温柔女声",
    "Vivian": "明亮女声",
    "Uncle_Fu": "成熟男声",
    "Ryan": "英文男声",
    "Aiden": "美式男声",
    "Ono_Anna": "日语女声",
    "Sohee": "韩语女声",
    "Eric": "四川男声",
    "Dylan": "北京男声",
}

LANGUAGES = (
    "Auto",
    "Chinese",
    "English",
    "Japanese",
    "Korean",
    "German",
    "French",
    "Russian",
    "Portuguese",
    "Spanish",
    "Italian",
)

LANGUAGE_MAP = {
    "Auto": None,
    "auto": None,
    "Auto / 自动": None,
    "English / 英文": "English",
    "Chinese / 中文": "Chinese",
    "German / 德语": "German",
    "Italian / 意大利语": "Italian",
    "Portuguese / 葡萄牙语": "Portuguese",
    "Spanish / 西班牙语": "Spanish",
    "Japanese / 日语": "Japanese",
    "Korean / 韩语": "Korean",
    "French / 法语": "French",
    "Russian / 俄语": "Russian",
}


def resolve_voice_id(value: str | None, options: Mapping[str, str] = VOICE_OPTIONS) -> str:
    """Resolve a UI label or voice id to the model's voice id."""

    candidate = (value or next(iter(options.values()))).strip()
    candidate = options.get(candidate, candidate)
    if candidate not in options.values():
        raise ValueError(f"unsupported voice: {candidate}")
    return candidate


def resolve_named_voice(value: str | None, voices: Mapping[str, str] = NAS_VOICES) -> str:
    """Resolve a case-insensitive NAS speaker name."""

    candidate = (value or next(iter(voices))).strip()
    for name in voices:
        if name.lower() == candidate.lower():
            return name
    raise ValueError(f"unsupported speaker: {candidate}")


def normalize_language(value: str | None) -> str | None:
    """Return the model language or ``None`` for automatic detection."""

    candidate = (value or "Auto").strip()
    normalized = LANGUAGE_MAP.get(candidate, candidate)
    if normalized is not None and normalized not in LANGUAGES:
        raise ValueError(f"unsupported language: {candidate}")
    return normalized


def resample_audio(audio: Any, speed: float = 1.0) -> np.ndarray:
    """Normalize a model waveform and apply simple speed adjustment."""

    samples = np.asarray(audio.tolist() if hasattr(audio, "tolist") else audio, dtype=np.float32)
    samples = np.squeeze(samples)
    if samples.ndim != 1:
        raise ValueError("audio waveform must be one-dimensional")
    if speed != 1.0 and samples.size > 1:
        target_size = max(1, round(samples.size / speed))
        samples = np.interp(
            np.linspace(0, samples.size - 1, target_size),
            np.arange(samples.size),
            samples,
        ).astype(np.float32)
    return np.clip(samples, -1.0, 1.0)


def wav_bytes(audio: Any, speed: float = 1.0, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Encode a model waveform as mono PCM16 WAV bytes."""

    samples = resample_audio(audio, speed)
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes((samples * 32767).astype(np.int16).tobytes())
    return output.getvalue()
