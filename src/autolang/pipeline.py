"""Japanese text -> conlang translation (docs/design.md 3.1).

``RuleBasedTextResolver`` segments text without an LLM. ``Translator``
resolves every content term through the lexicon service, completes what is
missing as provisional entries (unless ``dictionary_only``), applies gap
strategies, adds syntax markers and records the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Dict, List, Protocol

from .dcg import detect_markers
from .lexicon import LexiconService
from .model import TranslationRecord
from .speech import to_phonetic


@dataclass
class ResolvedText:
    semantics: Dict[str, Any]
    required_terms: List[dict[str, Any]]
    ordered_terms: List[str]


class TextResolver(Protocol):
    def resolve(self, text: str) -> ResolvedText:
        ...


_KANJI = r"々〇㐀-䶿一-鿿豈-﫿"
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
    """Low-cost resolver for Japanese narrative text.

    Content units are kanji / katakana / latin runs. Runs are split against a
    small seed vocabulary so that known words keep their curated gloss; any
    remaining chunk becomes a term without a gloss. Nothing is silently
    dropped. All-hiragana input falls back to hiragana chunks split on case
    particles. ``strict=True`` refuses input not fully covered by the seed
    vocabulary.
    """

    _seed_vocabulary: dict[str, tuple[str, list[str]]] = {
        "昨日": ("昨日", ["yesterday"]),
        "竜騎士": ("竜騎士", ["dragon", "knight"]),
        "森": ("森", ["forest"]),
        "狼": ("狼", ["wolf"]),
        "見": ("見る", ["see"]),
    }

    _seed_semantics: dict[str, tuple[str, str]] = {
        "昨日": ("time", "yesterday"),
        "森": ("location", "forest"),
        "狼": ("object", "wolf"),
        "見る": ("verb", "see"),
    }

    def __init__(self, strict: bool = False, known_terms: set[str] | None = None) -> None:
        self.strict = strict
        self.known_terms = known_terms or set()
        self._surfaces = sorted(self._seed_vocabulary, key=len, reverse=True)

    def resolve(self, text: str) -> ResolvedText:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Unsupported input for rule-based translation; text is empty")

        chunks = self._segment(text)
        if not chunks:
            raise ValueError("Unsupported input for rule-based translation; no content term found")

        if self.strict and any(gloss is None for _, gloss in chunks):
            raise ValueError("Unsupported input for rule-based translation; use an LLM resolver")

        semantics: Dict[str, Any] = dict(detect_markers(text))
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

        return ResolvedText(semantics=semantics, required_terms=required_terms, ordered_terms=ordered_terms)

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
        """Longest match against known dictionary terms first, then the seed
        vocabulary, then leftover chunks."""
        surfaces = sorted(set(self._surfaces) | {t for t in self.known_terms if t}, key=len, reverse=True)
        chunks: list[tuple[str, list[str] | None]] = []
        buffer = ""
        index = 0
        while index < len(run):
            matched = next((s for s in surfaces if run.startswith(s, index)), None)
            if matched is None:
                buffer += run[index]
                index += 1
                continue
            if buffer:
                chunks.append((buffer, None))
                buffer = ""
            if matched in self._seed_vocabulary:
                jp, gloss = self._seed_vocabulary[matched]
                chunks.append((jp, list(gloss)))
            else:
                chunks.append((matched, None))
            index += len(matched)
        if buffer:
            chunks.append((buffer, None))
        return chunks


class GapForbiddenError(ValueError):
    def __init__(self, gaps: list[dict[str, Any]]) -> None:
        super().__init__("translation contains forbidden concepts: " + ", ".join(g["term"] for g in gaps))
        self.gaps = gaps


@dataclass
class SentenceResult:
    source_text: str
    translation: str
    phonetic: str
    semantics: Dict[str, Any]
    used_terms: List[str]
    added_terms: List[dict[str, Any]]
    gaps: List[dict[str, Any]]
    unresolved: List[str]
    mode_used: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_text": self.source_text,
            "translation": self.translation,
            "phonetic": self.phonetic,
            "semantics": self.semantics,
            "used_terms": list(self.used_terms),
            "added_terms": list(self.added_terms),
            "gaps": list(self.gaps),
            "unresolved": list(self.unresolved),
            "mode_used": self.mode_used,
        }


class Translator:
    def __init__(self, service: LexiconService, resolver: TextResolver | None = None) -> None:
        self.service = service
        self.resolver = resolver or RuleBasedTextResolver(known_terms=set(service.entries) | {
            alias for entry in service.entries.values() for alias in entry.aliases
        })
        self.gap_marker = str(service.design.get("gap_marker", "—"))

    # --- one sentence --------------------------------------------------------

    def _added(self, term: str, entry, added: list[dict[str, Any]]) -> None:
        added.append({
            "term": term,
            "conlang": entry.conlang,
            "status": entry.status,
            "origin": entry.origin,
            "field": entry.field,
            "root": (entry.etymology or {}).get("root"),
        })

    def _complete(self, jp: str, gloss: list[str] | None, introduced_in: str, added: list[dict[str, Any]]) -> str:
        entry = self.service.register(jp, gloss or None, status="provisional", introduced_in=introduced_in)
        self._added(jp, entry, added)
        return entry.conlang or ""

    def translate_sentence(
        self,
        text: str,
        *,
        dictionary_only: bool = False,
        introduced_in: str = "",
        dry_run: bool = False,
    ) -> SentenceResult:
        resolved = self.resolver.resolve(text)
        glosses = {str(item.get("jp", "")): item.get("gloss") for item in resolved.required_terms}

        tokens: list[str] = []
        used: list[str] = []
        added: list[dict[str, Any]] = []
        gaps: list[dict[str, Any]] = []
        unresolved: list[str] = []
        completed = False

        for jp in resolved.ordered_terms:
            res = self.service.resolve(jp)
            if res.kind == "passthrough":
                tokens.append(jp)
                used.append(res.headword or jp)
            elif res.kind == "word":
                tokens.append(res.form or "")
                used.append(res.headword or jp)
            elif res.kind == "parent":
                if dry_run:
                    tokens.append(res.form or "")
                else:
                    entry = self.service.register_inherited(jp, res.form or "", res.parent_form or "", introduced_in)
                    self._added(jp, entry, added)
                    tokens.append(entry.conlang or "")
                used.append(jp)
                completed = True
            elif res.kind == "gap":
                gap = res.gap
                assert gap is not None
                rendered = ""
                if gap.strategy == "circumlocution":
                    pieces: list[str] = []
                    for part in gap.expression:
                        sub = self.service.resolve(part)
                        if sub.kind in ("word", "passthrough"):
                            pieces.append(sub.form or part)
                            used.append(sub.headword or part)
                        elif dictionary_only or dry_run:
                            if sub.kind == "parent":
                                pieces.append(sub.form or "")
                            else:
                                unresolved.append(part)
                                pieces.append(f"[{part}]")
                        else:
                            pieces.append(self._complete(part, None, introduced_in, added))
                            completed = True
                    rendered = " ".join(pieces)
                    tokens.extend(pieces)
                elif gap.strategy == "untranslatable":
                    rendered = self.gap_marker
                    tokens.append(self.gap_marker)
                elif gap.strategy == "forbid":
                    rendered = self.gap_marker
                    tokens.append(self.gap_marker)
                elif gap.strategy == "borrow":
                    raise ValueError(f"{jp}: borrow strategy needs the borrow tool (not available yet)")
                used.append(res.headword or jp)
                gaps.append({"term": res.headword or jp, "strategy": gap.strategy, "rendered": rendered})
            else:
                if dictionary_only or dry_run:
                    unresolved.append(jp)
                    tokens.append(f"[{jp}]")
                else:
                    tokens.append(self._complete(jp, glosses.get(jp), introduced_in, added))
                    used.append(jp)
                    completed = True

        for marker in self.service.generator.markers(resolved.semantics):
            tokens.append(marker)

        translation = " ".join(t for t in tokens if t)
        mode_used = "dictionary" if not completed and not unresolved else "rule"
        return SentenceResult(
            source_text=text,
            translation=translation,
            phonetic=to_phonetic(translation.replace(self.gap_marker, "")),
            semantics=resolved.semantics,
            used_terms=list(dict.fromkeys(used)),
            added_terms=added,
            gaps=gaps,
            unresolved=list(dict.fromkeys(unresolved)),
            mode_used=mode_used,
        )

    # --- a request of several sentences ----------------------------------

    def translate(
        self,
        sentences: list[str],
        *,
        dictionary_only: bool = False,
        introduced_in: str = "",
        dry_run: bool = False,
        record: bool = True,
    ) -> dict[str, Any]:
        if not sentences:
            raise ValueError("at least one sentence is required")

        results = [
            self.translate_sentence(text, dictionary_only=dictionary_only, introduced_in=introduced_in, dry_run=dry_run)
            for text in sentences
        ]

        added: dict[str, dict[str, Any]] = {}
        gaps: dict[tuple[str, str], dict[str, Any]] = {}
        unresolved: list[str] = []
        for result in results:
            for item in result.added_terms:
                added.setdefault(item["term"], item)
            for gap in result.gaps:
                gaps.setdefault((gap["term"], gap["strategy"]), gap)
            unresolved.extend(result.unresolved)

        forbidden = [gap for gap in gaps.values() if gap["strategy"] == "forbid"]
        if forbidden and not dry_run:
            raise GapForbiddenError(forbidden)

        recorded: list[str] = []
        if record and not dry_run and not unresolved:
            for result in results:
                rec = TranslationRecord(
                    id=self.service.store.next_translation_id(),
                    language_id=self.service.language_id,
                    design_version=self.service.design_version,
                    introduced_in=introduced_in,
                    source_text=result.source_text,
                    translation=result.translation,
                    phonetic=result.phonetic,
                    semantics=result.semantics,
                    used_terms=result.used_terms,
                    added_terms=result.added_terms,
                    gaps=result.gaps,
                    mode_used=result.mode_used,
                )
                self.service.store.append_translation(rec)
                recorded.append(rec.id)

        mode = "dictionary" if all(r.mode_used == "dictionary" for r in results) else "rule"
        payload: dict[str, Any] = {
            "language_id": self.service.language_id,
            "design_version": self.service.design_version,
            "introduced_in": introduced_in,
            "dry_run": dry_run,
            "mode_used": mode,
            "sentences": [r.to_dict() for r in results],
            "gaps": list(gaps.values()),
            "unresolved": list(dict.fromkeys(unresolved)),
            "recorded": recorded,
        }
        if dry_run:
            payload["candidates"] = list(added.values())
        else:
            payload["added_terms"] = list(added.values())
        return payload


def retranslate(service: LexiconService, record: TranslationRecord) -> SentenceResult:
    """Re-run a stored translation with the current dictionary only."""
    return Translator(service).translate_sentence(record.source_text, dictionary_only=True, dry_run=True)


def retranslate_records(service: LexiconService, introduced_in: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """Refresh stored translations whose words are all canon (FR-10).

    Records with unresolved words or non-canon words are left untouched and
    reported under ``skipped``.
    """
    store = service.store
    translator = Translator(service)
    changed: list[dict[str, Any]] = []
    skipped: list[str] = []
    files: dict[str, list[TranslationRecord]] = {}
    for record in store.iter_translations(introduced_in):
        files.setdefault(record.introduced_in, []).append(record)

    for episode, records in files.items():
        touched = False
        for record in records:
            try:
                again = translator.translate_sentence(record.source_text, dictionary_only=True, dry_run=True)
            except ValueError:
                skipped.append(record.id)
                continue
            if again.unresolved:
                skipped.append(record.id)
                continue
            if again.translation != record.translation:
                changed.append({"id": record.id, "before": record.translation, "after": again.translation})
                record.translation = again.translation
                record.phonetic = again.phonetic
                record.used_terms = again.used_terms
                record.gaps = again.gaps
                record.design_version = service.design_version
                touched = True
        if touched and not dry_run:
            store.save_translations(episode, records)
    return {"changed": changed, "skipped": skipped, "dry_run": dry_run}
