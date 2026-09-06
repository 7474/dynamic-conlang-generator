from __future__ import annotations

import io
import json
import math
import os
import wave
from dataclasses import dataclass
from urllib import request


@dataclass
class OpenAICompatibleTTSConfig:
    """External TTS settings. Environment only (NFR-04); CI passes secrets."""

    api_base: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini-tts"
    voice: str = "alloy"
    api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def from_env(cls) -> "OpenAICompatibleTTSConfig":
        return cls(
            api_base=os.getenv("DCG_TTS_API_BASE") or os.getenv("DCG_API_BASE") or cls.api_base,
            model=os.getenv("DCG_TTS_MODEL") or cls.model,
            voice=os.getenv("DCG_TTS_VOICE") or cls.voice,
            api_key_env=os.getenv("DCG_TTS_API_KEY_ENV") or os.getenv("DCG_API_KEY_ENV") or cls.api_key_env,
        )


def to_phonetic(text: str) -> str:
    cleaned = text.replace("-", " ")
    pieces = []
    for token in cleaned.split():
        pieces.append(".".join(token))
    return " | ".join(pieces)


def is_wav(data: bytes) -> bool:
    """Check the RIFF/WAVE container so callers never serve unplayable audio."""
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def synthesize_tone_wav(text: str) -> bytes:
    sample_rate = 8000
    char_duration = 0.055
    amplitude = 10000

    frames = bytearray()
    for index, ch in enumerate(text or "na"):
        freq = 320 + ((ord(ch) + index * 17) % 260)
        samples = int(sample_rate * char_duration)
        for i in range(samples):
            value = int(amplitude * math.sin(2 * math.pi * freq * i / sample_rate))
            frames += int(value).to_bytes(2, "little", signed=True)

    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return out.getvalue()


def synthesize_openai_compatible(text: str, cfg: OpenAICompatibleTTSConfig | None = None) -> bytes:
    cfg = cfg or OpenAICompatibleTTSConfig.from_env()
    api_key = os.getenv(cfg.api_key_env)
    if not api_key:
        raise RuntimeError(f"{cfg.api_key_env} is not set")

    endpoint = cfg.api_base.rstrip("/") + "/audio/speech"
    payload = {
        "model": cfg.model,
        "voice": cfg.voice,
        "input": text,
        "response_format": "wav",
    }
    req = request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
        },
        method="POST",
    )
    with request.urlopen(req, timeout=60) as resp:
        audio = resp.read()

    if not is_wav(audio):
        raise RuntimeError("TTS response is not a playable wav payload")
    return audio


def synthesize_with_fallback(
    text: str, engine: str, tts_config: OpenAICompatibleTTSConfig | None
) -> tuple[bytes, str]:
    """Synthesize wav audio, always degrading to the local engine on failure.

    Returns the audio and the engine that actually produced it.
    """
    if engine in {"openai", "auto"} and tts_config is not None:
        try:
            return synthesize_openai_compatible(text, tts_config), "openai"
        except Exception:
            return synthesize_tone_wav(text), "local"
    return synthesize_tone_wav(text), "local"
