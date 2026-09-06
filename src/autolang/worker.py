from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from .ai_client import OpenAICompatibleConfig
from .speech import OpenAICompatibleTTSConfig

DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TTS_MODEL = "gpt-4o-mini-tts"
DEFAULT_TTS_VOICE = "alloy"


def _split_env(name: str) -> set[str]:
    return {value.strip() for value in os.getenv(name, "").split(",") if value.strip()}


def default_api_base() -> str:
    """Operator-configured OpenAI-compatible endpoint (`DCG_API_BASE`)."""
    return os.getenv("DCG_API_BASE") or DEFAULT_API_BASE


def default_api_key_env() -> str:
    """Operator-configured API key variable name (`DCG_API_KEY_ENV`)."""
    return os.getenv("DCG_API_KEY_ENV") or DEFAULT_API_KEY_ENV


def allowed_api_bases() -> set[str]:
    return {default_api_base()} | _split_env("DCG_ALLOWED_API_BASES")


def allowed_api_key_envs() -> set[str]:
    return {default_api_key_env()} | _split_env("DCG_ALLOWED_API_KEY_ENVS")


@dataclass(frozen=True)
class WorkerModelRequest:
    provider: str = "openai_compatible"
    model: str = field(default_factory=lambda: os.getenv("DCG_MODEL") or DEFAULT_MODEL)
    tts_model: str = field(default_factory=lambda: os.getenv("DCG_TTS_MODEL") or DEFAULT_TTS_MODEL)
    tts_voice: str = field(default_factory=lambda: os.getenv("DCG_TTS_VOICE") or DEFAULT_TTS_VOICE)
    api_base: str = field(default_factory=default_api_base)
    api_key_env: str = field(default_factory=default_api_key_env)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "WorkerModelRequest":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("worker must be an object")

        # Endpoint and key variable are operator configuration, not caller input:
        # anything outside the configured allow-list falls back to the default so
        # a request can never redirect the API key elsewhere.
        api_base = str(data.get("api_base", default_api_base()))
        if api_base not in allowed_api_bases():
            api_base = default_api_base()
        api_key_env = str(data.get("api_key_env", default_api_key_env()))
        if api_key_env not in allowed_api_key_envs():
            api_key_env = default_api_key_env()

        return cls(
            provider=str(data.get("provider", "openai_compatible")),
            model=str(data.get("model", os.getenv("DCG_MODEL") or DEFAULT_MODEL)),
            tts_model=str(data.get("tts_model", os.getenv("DCG_TTS_MODEL") or DEFAULT_TTS_MODEL)),
            tts_voice=str(data.get("tts_voice", os.getenv("DCG_TTS_VOICE") or DEFAULT_TTS_VOICE)),
            api_base=api_base,
            api_key_env=api_key_env,
        )

    def as_text_config(self) -> OpenAICompatibleConfig:
        return OpenAICompatibleConfig(
            api_base=self.api_base,
            model=self.model,
            api_key_env=self.api_key_env,
        )

    def tts_config_or_none(self) -> OpenAICompatibleTTSConfig | None:
        """TTS config when a remote provider is configured, else None."""
        if self.provider != "openai_compatible":
            return None
        return self.as_tts_config()

    def as_tts_config(self) -> OpenAICompatibleTTSConfig:
        return OpenAICompatibleTTSConfig(
            api_base=self.api_base,
            model=self.tts_model,
            voice=self.tts_voice,
            api_key_env=self.api_key_env,
        )
