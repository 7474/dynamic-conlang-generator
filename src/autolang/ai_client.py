from __future__ import annotations

import json
import os
from dataclasses import dataclass
from urllib import request

from .jsonutil import extract_json
from .pipeline import ResolvedText, TextResolver


@dataclass
class OpenAICompatibleConfig:
    """Connection settings for the optional OpenAI-compatible LLM path.

    Skills run with Claude as the model; this path is for the CLI on its own
    and for CI. Settings come from the environment only (NFR-04).
    """

    api_base: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def from_env(cls) -> "OpenAICompatibleConfig":
        return cls(
            api_base=os.getenv("DCG_API_BASE") or cls.api_base,
            model=os.getenv("DCG_MODEL") or cls.model,
            api_key_env=os.getenv("DCG_API_KEY_ENV") or cls.api_key_env,
        )


class OpenAICompatibleTextResolver(TextResolver):
    def __init__(self, config: OpenAICompatibleConfig | None = None) -> None:
        self.config = config or OpenAICompatibleConfig.from_env()

    def resolve(self, text: str) -> ResolvedText:
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise RuntimeError(f"{self.config.api_key_env} is not set")

        endpoint = self.config.api_base.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Extract required vocabulary and semantics from Japanese text for conlang translation. "
                        "Return JSON only with keys: semantics(object), required_terms(array of {jp, gloss[]}), ordered_terms(array of jp)."
                    ),
                },
                {"role": "user", "content": text},
            ],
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
        with request.urlopen(req, timeout=30) as resp:
            content = json.loads(resp.read().decode("utf-8"))

        message = content["choices"][0]["message"]["content"]
        data = extract_json(message)

        semantics = data.get("semantics", {})
        required_terms = data.get("required_terms", [])
        ordered_terms = data.get("ordered_terms", [])

        if not isinstance(semantics, dict):
            semantics = {}
        if not isinstance(required_terms, list):
            required_terms = []
        if not isinstance(ordered_terms, list):
            ordered_terms = []

        required_terms = [
            item
            for item in required_terms
            if isinstance(item, dict) and str(item.get("jp", "")).strip()
        ]

        return ResolvedText(
            semantics=semantics,
            required_terms=required_terms,
            ordered_terms=[str(x) for x in ordered_terms],
        )

