from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib import request

from .ai_client import OpenAICompatibleConfig
from .jsonutil import extract_json


@dataclass
class DesignSupportResult:
    mode_used: str
    payload: dict[str, Any]


class ConlangDesignSupport:
    """Design proposals for CLI-standalone or CI use.

    When Skills run, Claude writes the design itself; this class is the
    OpenAI-compatible path with a rule-based fallback.
    """

    def __init__(self, config: OpenAICompatibleConfig | None = None, use_llm: bool = True) -> None:
        self.config = config or OpenAICompatibleConfig.from_env()
        self.use_llm = use_llm

    def propose_initial_design(self, settings: dict[str, Any]) -> DesignSupportResult:
        ai_result = self._call_ai("initial_design", settings)
        if ai_result is not None:
            return DesignSupportResult(mode_used="ai", payload=ai_result)

        genre = str(settings.get("genre", "fantasy"))
        tone = str(settings.get("tone", "mystic"))
        if "harsh" in tone:
            model_language = "zulu-like"
        elif "elegant" in tone:
            model_language = "finnish-like"
        else:
            model_language = "basque-like"

        payload = {
            "model_language": model_language,
            "phonology_changes": ["th->z", "w->v", "double vowels compact"],
            "derivational_rules": {
                "clan": "in",
                "trait": "is",
                "people": "or",
                "child": "el",
            },
            "naming_policy": {
                "genre": genre,
                "tone": tone,
                "compound_separator": "-",
            },
        }
        return DesignSupportResult(mode_used="fallback", payload=payload)

    def revise_design(self, current_design: dict[str, Any], revision_request: dict[str, Any]) -> DesignSupportResult:
        ai_result = self._call_ai(
            "revise_design",
            {"current_design": current_design, "revision_request": revision_request},
        )
        if ai_result is not None:
            return DesignSupportResult(mode_used="ai", payload=ai_result)

        revised = dict(current_design)
        notes = list(revised.get("revision_notes", []))
        notes.append(str(revision_request.get("request", "design review requested")))
        revised["revision_notes"] = notes
        return DesignSupportResult(mode_used="fallback", payload=revised)

    def review_lexicon(self, entries: list[dict[str, str]], review_request: dict[str, Any]) -> DesignSupportResult:
        ai_result = self._call_ai(
            "review_lexicon",
            {"entries": entries, "review_request": review_request},
        )
        if ai_result is not None:
            return DesignSupportResult(mode_used="ai", payload=ai_result)

        suggestions = []
        for item in entries:
            term = str(item.get("term", ""))
            conlang = str(item.get("conlang", ""))
            suggestions.append(
                {
                    "term": term,
                    "current": conlang,
                    "suggested": conlang,
                    "reason": "fallback review keeps existing mapping",
                }
            )
        return DesignSupportResult(mode_used="fallback", payload={"suggestions": suggestions})

    def _call_ai(self, task: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if not self.use_llm:
            return None

        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            return None

        endpoint = self.config.api_base.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "temperature": 0.2,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert conlang architect. Return JSON only. "
                        "Focus on model language choice, phonology changes, morphological rules, and lexicon consistency."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({"task": task, "payload": body}, ensure_ascii=False),
                },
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

        try:
            with request.urlopen(req, timeout=45) as resp:
                response = json.loads(resp.read().decode("utf-8"))
            text = response["choices"][0]["message"]["content"]
            return extract_json(text)
        except Exception:
            return None
