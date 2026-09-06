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


_KANJI = r"々〇㐀-䶿一-鿿豈-﫿"
_KATAKANA = r"ァ-ヺーヿㇰ-ㇿｦ-ﾟ"
_HIRAGANA = r"ぁ-ゖゝゞ"
_LATIN = r"A-Za-z0-9"

_CONTENT_RUN = re.compile(f"[{_KANJI}]+|[{_KATAKANA}]+|[{_LATIN}]+")
_HIRAGANA_RUN = re.compile(f"[{_HIRAGANA}]+")

# Case-marking particles used to split all-hiragana input. Kept deliberately
# small: without a morphological analyser, splitting on more ambiguous kana
# (か, な, の ...) cuts real words apart.
_CASE_PARTICLES = "はがをにへと"


class RuleBasedTextResolver:
    """Low-cost fallback resolver for Japanese narrative text.

    Content units are kanji / katakana / latin runs. Runs are split against a
    small seed vocabulary so that known words keep their curated gloss, and any
    remaining chunk becomes a term whose word is synthesized deterministically
    by the generator. Nothing is silently dropped: every content chunk of the
    input produces exactly one token in the translation.

    All-hiragana input has no content run, so hiragana chunks are used instead
    (case particles removed). ``strict=True`` restores the earlier behaviour of
    refusing any input that is not fully covered by the seed vocabulary.
    """

    #: surface form -> (canonical dictionary key, English gloss parts)
    _seed_vocabulary: dict[str, tuple[str, list[str]]] = {
        "昨日": ("昨日", ["yesterday"]),
        "竜騎士": ("竜騎士", ["dragon", "knight"]),
        "森": ("森", ["forest"]),
        "狼": ("狼", ["wolf"]),
        "見": ("見る", ["see"]),
    }

    #: canonical dictionary key -> (semantic slot, slot value)
    _seed_semantics: dict[str, tuple[str, str]] = {
        "昨日": ("time", "yesterday"),
        "森": ("location", "forest"),
        "狼": ("object", "wolf"),
        "見る": ("verb", "see"),
    }

    def __init__(self, strict: bool = False) -> None:
        self.strict = strict
        self._surfaces = sorted(self._seed_vocabulary, key=len, reverse=True)

    def resolve(self, text: str) -> ResolvedText:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Unsupported input for rule-based translation; text is empty")

        chunks = self._segment(text)
        if not chunks:
            raise ValueError("Unsupported input for rule-based translation; no content term found")

        if self.strict and any(gloss is None for _, gloss in chunks):
            raise ValueError("Unsupported input for rule-based translation; use an AI worker")

        semantics: Dict[str, Any] = {"past": self._is_past(text)}
        required_terms: list[dict[str, Any]] = []
        ordered_terms: list[str] = []
        seen: set[str] = set()
        for jp, gloss in chunks:
            ordered_terms.append(jp)
            if jp not in seen:
                seen.add(jp)
                required_terms.append({"jp": jp, "gloss": gloss})
            slot = self._seed_semantics.get(jp)
            if slot is not None:
                semantics.setdefault(slot[0], slot[1])

        return ResolvedText(
            semantics=semantics,
            required_terms=required_terms,
            ordered_terms=ordered_terms,
        )

    def _segment(self, text: str) -> list[tuple[str, list[str] | None]]:
        chunks: list[tuple[str, list[str] | None]] = []
        for run in _CONTENT_RUN.findall(text):
            chunks.extend(self._split_run(run))
        if chunks:
            return chunks

        for run in _HIRAGANA_RUN.findall(text):
            for piece in re.split(f"[{_CASE_PARTICLES}]", run):
                if len(piece) >= 2:
                    chunks.extend(self._split_run(piece))
        return chunks

    def _split_run(self, run: str) -> list[tuple[str, list[str] | None]]:
        chunks: list[tuple[str, list[str] | None]] = []
        buffer = ""
        index = 0
        while index < len(run):
            matched = next((s for s in self._surfaces if run.startswith(s, index)), None)
            if matched is None:
                buffer += run[index]
                index += 1
                continue
            if buffer:
                chunks.append((buffer, None))
                buffer = ""
            jp, gloss = self._seed_vocabulary[matched]
            chunks.append((jp, list(gloss)))
            index += len(matched)
        if buffer:
            chunks.append((buffer, None))
        return chunks

    @staticmethod
    def _is_past(text: str) -> bool:
        return text.rstrip("。、．，.,!?！？ \t\r\n").endswith(("た", "だ"))


class DcgTextPipeline:
    def __init__(self, generator: DynamicConlangGenerator, resolver: TextResolver) -> None:
        self.generator = generator
        self.resolver = resolver

    def translate_text(self, text: str) -> dict[str, Any]:
        resolved = self.resolver.resolve(text)

        known = set(self.generator.dictionary)
        added_terms: list[dict[str, str]] = []

        def ensure(jp: str, gloss: list[str] | None) -> None:
            if not jp:
                return
            existed = jp in known
            if gloss:
                conlang = self.generator.register_term(jp, gloss)
            else:
                conlang = self.generator.register_generated_term(jp)
            known.add(jp)
            if not existed:
                added_terms.append({"term": jp, "conlang": conlang})

        for entry in resolved.required_terms:
            jp = str(entry.get("jp", "")).strip()
            raw_gloss = entry.get("gloss")
            gloss = (
                [str(part) for part in raw_gloss if str(part).strip()]
                if isinstance(raw_gloss, list)
                else None
            )
            ensure(jp, gloss or None)

        # A resolver may order a term it forgot to require; register it too so
        # the translation never silently drops a token.
        for jp in resolved.ordered_terms:
            ensure(str(jp).strip(), None)

        dictionary = self.generator.dictionary
        translated_tokens = [
            dictionary[jp] for jp in resolved.ordered_terms if jp in dictionary
        ]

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
