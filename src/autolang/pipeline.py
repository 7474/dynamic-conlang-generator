from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Dict, List, Protocol

from .dcg import DynamicConlangGenerator


@dataclass
class ResolvedText:
    semantics: Dict[str, Any]
    required_terms: List[dict[str, Any]]
    ordered_terms: List[str]


class TextResolver(Protocol):
    def resolve(self, text: str) -> ResolvedText:
        ...


class RuleBasedTextResolver:
    """Low-cost fallback resolver for Japanese narrative text."""

    _patterns: list[tuple[str, str, list[str]]] = [
        ("昨日", "昨日", ["yesterday"]),
        ("森", "森", ["forest"]),
        ("狼", "狼", ["wolf"]),
        ("竜騎士", "竜騎士", ["dragon", "knight"]),
        ("見る", "見る", ["see"]),
        ("見た", "見る", ["see"]),
        ("見", "見る", ["see"]),
    ]

    def resolve(self, text: str) -> ResolvedText:
        remaining = re.sub("|".join(re.escape(pattern[0]) for pattern in self._patterns), "", text)
        if not text.strip() or not re.fullmatch(r"[\s、。！？!?.,がはをにでとのへも]*", remaining):
            raise ValueError("Unsupported input for rule-based translation; use an AI worker")
        semantics: Dict[str, Any] = {"past": text.endswith("た")}
        if "昨日" in text:
            semantics["time"] = "yesterday"
        if "森" in text:
            semantics["location"] = "forest"
        if "狼" in text:
            semantics["object"] = "wolf"
        if "見" in text:
            semantics["verb"] = "see"

        required_terms: list[dict[str, Any]] = []
        ordered_terms: list[str] = []
        seen = set()
        for needle, jp, gloss in self._patterns:
            if needle in text and jp not in seen:
                seen.add(jp)
                required_terms.append({"jp": jp, "gloss": gloss})
                ordered_terms.append(jp)

        if not required_terms:
            raise ValueError("Unsupported input for rule-based translation; use an AI worker")
        return ResolvedText(semantics=semantics, required_terms=required_terms, ordered_terms=ordered_terms)


class DcgTextPipeline:
    def __init__(self, generator: DynamicConlangGenerator, resolver: TextResolver) -> None:
        self.generator = generator
        self.resolver = resolver

    def translate_text(self, text: str) -> dict[str, Any]:
        resolved = self.resolver.resolve(text)

        added_terms: list[dict[str, str]] = []
        for entry in resolved.required_terms:
            jp = str(entry["jp"])
            gloss = [str(x) for x in entry["gloss"]]
            existed = jp in self.generator.dictionary
            conlang = self.generator.register_term(jp, gloss)
            if not existed:
                added_terms.append({"term": jp, "conlang": conlang})

        translated_tokens: list[str] = []
        for jp in resolved.ordered_terms:
            token = self.generator.dictionary.get(jp)
            if token:
                translated_tokens.append(token)

        if not translated_tokens:
            fallback = self.generator.translate_semantics(resolved.semantics)
            translated_tokens = fallback.split() if fallback else []

        if resolved.semantics.get("past") and (not translated_tokens or translated_tokens[-1] != "na"):
            translated_tokens.append("na")

        return {
            "source_text": text,
            "translation": " ".join(translated_tokens),
            "semantics": resolved.semantics,
            "added_terms": added_terms,
            "ordered_terms": resolved.ordered_terms,
        }
