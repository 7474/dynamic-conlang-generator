from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ai_client import OpenAICompatibleConfig
from .speech import OpenAICompatibleTTSConfig


@dataclass(frozen=True)
class WorkerModelRequest:
    provider: str = "openai_compatible"
    model: str = "gpt-4o-mini"
    tts_model: str = "gpt-4o-mini-tts"
    tts_voice: str = "alloy"
    api_base: str = "https://api.openai.com/v1"
    api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "WorkerModelRequest":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("worker must be an object")
        api_base = str(data.get("api_base", "https://api.openai.com/v1"))
        if api_base != "https://api.openai.com/v1":
            api_base = "https://api.openai.com/v1"
        api_key_env = str(data.get("api_key_env", "OPENAI_API_KEY"))
        if api_key_env != "OPENAI_API_KEY":
            api_key_env = "OPENAI_API_KEY"
        return cls(
            provider=str(data.get("provider", "openai_compatible")),
            model=str(data.get("model", "gpt-4o-mini")),
            tts_model=str(data.get("tts_model", "gpt-4o-mini-tts")),
            tts_voice=str(data.get("tts_voice", "alloy")),
            api_base=api_base,
            api_key_env=api_key_env,
        )

    def as_text_config(self) -> OpenAICompatibleConfig:
        return OpenAICompatibleConfig(
            api_base=self.api_base,
            model=self.model,
            api_key_env=self.api_key_env,
        )

    def as_tts_config(self) -> OpenAICompatibleTTSConfig:
        return OpenAICompatibleTTSConfig(
            api_base=self.api_base,
            model=self.tts_model,
            voice=self.tts_voice,
            api_key_env=self.api_key_env,
        )
