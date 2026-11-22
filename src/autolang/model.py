"""Data model for a language: lexicon entries, roots, gaps, translation records.

Shapes follow docs/design.md 2.2, 2.3 and 2.6. Serialization is tolerant on
input (missing fields get defaults) and strict on output (every field written)
so files in the repository always have the full shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
import json
from typing import Any

STATUSES = ("provisional", "canon", "deprecated", "absent")
ORIGINS = ("gloss", "synthetic", "ai", "manual", "inherited", "loan")
GAP_STRATEGIES = ("circumlocution", "borrow", "untranslatable", "forbid")
ETYMOLOGY_OPS = ("root", "compound", "affix", "ablaut", "wear", "loan", "map")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(item) for item in value if str(item).strip()]


@dataclass
class Gap:
    strategy: str
    expression: list[str] = dc_field(default_factory=list)
    source_language: str | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "expression": list(self.expression),
            "source_language": self.source_language,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Gap":
        return cls(
            strategy=str(data.get("strategy", "")),
            expression=_str_list(data.get("expression")),
            source_language=data.get("source_language") or None,
            note=str(data.get("note", "")),
        )

    def problems(self, term: str) -> list[str]:
        out: list[str] = []
        if self.strategy not in GAP_STRATEGIES:
            out.append(f"{term}: gap.strategy must be one of {GAP_STRATEGIES}")
        if self.strategy == "circumlocution" and not self.expression:
            out.append(f"{term}: circumlocution gap needs a non-empty expression")
        if self.strategy == "borrow" and not self.source_language:
            out.append(f"{term}: borrow gap needs source_language")
        return out


@dataclass
class Entry:
    conlang: str | None = None
    gloss: list[str] = dc_field(default_factory=list)
    pos: str = ""
    field: str = ""
    origin: str = "manual"
    status: str = "canon"
    locked: bool = False
    passthrough: bool = False
    aliases: list[str] = dc_field(default_factory=list)
    etymology: dict[str, Any] | None = None
    gap: Gap | None = None
    introduced_in: str = ""
    created_at: str = dc_field(default_factory=now_iso)
    design_version: int = 1
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "conlang": self.conlang,
            "gloss": list(self.gloss),
            "pos": self.pos,
            "field": self.field,
            "origin": self.origin,
            "status": self.status,
            "locked": self.locked,
            "passthrough": self.passthrough,
            "aliases": list(self.aliases),
            "etymology": self.etymology,
            "introduced_in": self.introduced_in,
            "created_at": self.created_at,
            "design_version": self.design_version,
            "note": self.note,
        }
        if self.gap is not None:
            data["gap"] = self.gap.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Entry":
        if not isinstance(data, dict):
            raise ValueError("entry must be an object")
        gap_data = data.get("gap")
        conlang = data.get("conlang")
        return cls(
            conlang=str(conlang) if conlang is not None else None,
            gloss=_str_list(data.get("gloss")),
            pos=str(data.get("pos", "")),
            field=str(data.get("field", "")),
            origin=str(data.get("origin", "manual")),
            status=str(data.get("status", "canon")),
            locked=bool(data.get("locked", False)),
            passthrough=bool(data.get("passthrough", False)),
            aliases=_str_list(data.get("aliases")),
            etymology=data.get("etymology") if isinstance(data.get("etymology"), dict) else None,
            gap=Gap.from_dict(gap_data) if isinstance(gap_data, dict) else None,
            introduced_in=str(data.get("introduced_in", "")),
            created_at=str(data.get("created_at") or now_iso()),
            design_version=int(data.get("design_version", 1)),
            note=str(data.get("note", "")),
        )

    @classmethod
    def legacy(cls, conlang: str) -> "Entry":
        """Entry for a value from a flat ``{term: conlang}`` file (design 2.1)."""
        return cls(conlang=conlang, origin="manual", status="canon", design_version=1)

    def problems(self, term: str) -> list[str]:
        out: list[str] = []
        if self.status not in STATUSES:
            out.append(f"{term}: status must be one of {STATUSES}")
        if self.origin not in ORIGINS:
            out.append(f"{term}: origin must be one of {ORIGINS}")
        if self.status == "absent":
            if self.conlang is not None:
                out.append(f"{term}: absent entry must not have a conlang form")
            if self.gap is None:
                out.append(f"{term}: absent entry needs a gap")
            else:
                out.extend(self.gap.problems(term))
        else:
            if self.gap is not None:
                out.append(f"{term}: only absent entries may carry a gap")
            if not self.passthrough and not self.conlang:
                out.append(f"{term}: entry needs a conlang form (or passthrough)")
        if self.passthrough and self.conlang:
            out.append(f"{term}: passthrough entry must not have a conlang form")
        if self.etymology is not None:
            steps = self.etymology.get("steps", [])
            if not isinstance(steps, list):
                out.append(f"{term}: etymology.steps must be a list")
            else:
                for step in steps:
                    if not isinstance(step, dict) or step.get("op") not in ETYMOLOGY_OPS:
                        out.append(f"{term}: etymology step op must be one of {ETYMOLOGY_OPS}")
                        break
        return out


@dataclass
class Root:
    field: str = ""
    meaning: str = ""
    created_at: str = dc_field(default_factory=now_iso)
    design_version: int = 1
    #: 登録順の連番。``created_at`` は秒精度なので、同じ秒に作られた語根の
    #: 前後をこれで決める。「意味場で最も古い語根」（docs/design.md 2.3）が
    #: 実行の速さで入れ替わらないようにするための不変の順序（NFR-02）。
    #: 連番を持たない既存ファイルは 0 のままで、常に新しい語根より前に来る。
    seq: int = 0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "field": self.field,
            "meaning": self.meaning,
            "created_at": self.created_at,
            "design_version": self.design_version,
            "seq": self.seq,
        }
        if self.note:
            data["note"] = self.note
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Root":
        return cls(
            field=str(data.get("field", "")),
            meaning=str(data.get("meaning", "")),
            created_at=str(data.get("created_at") or now_iso()),
            design_version=int(data.get("design_version", 1)),
            seq=int(data.get("seq", 0) or 0),
            note=str(data.get("note", "")),
        )

    @property
    def order(self) -> tuple[int, str]:
        """語根を古い順に並べるための鍵（docs/design.md 2.3）。"""
        return (self.seq, self.created_at)


@dataclass
class TranslationRecord:
    id: str
    language_id: str
    design_version: int
    introduced_in: str
    source_text: str
    translation: str
    phonetic: str
    semantics: dict[str, Any]
    used_terms: list[str]
    added_terms: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    mode_used: str
    at: str = dc_field(default_factory=now_iso)
    natural_translation: str = ""
    context_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "language_id": self.language_id,
            "design_version": self.design_version,
            "introduced_in": self.introduced_in,
            "source_text": self.source_text,
            "translation": self.translation,
            "phonetic": self.phonetic,
            "semantics": self.semantics,
            "used_terms": list(self.used_terms),
            "added_terms": list(self.added_terms),
            "gaps": list(self.gaps),
            "mode_used": self.mode_used,
            "at": self.at,
        }
        if self.natural_translation:
            data["natural_translation"] = self.natural_translation
        if self.context_note:
            data["context_note"] = self.context_note
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TranslationRecord":
        return cls(
            id=str(data.get("id", "")),
            language_id=str(data.get("language_id", "default")),
            design_version=int(data.get("design_version", 1)),
            introduced_in=str(data.get("introduced_in", "")),
            source_text=str(data.get("source_text", "")),
            translation=str(data.get("translation", "")),
            phonetic=str(data.get("phonetic", "")),
            semantics=dict(data.get("semantics") or {}),
            used_terms=_str_list(data.get("used_terms")),
            added_terms=list(data.get("added_terms") or []),
            gaps=list(data.get("gaps") or []),
            mode_used=str(data.get("mode_used", "")),
            at=str(data.get("at") or now_iso()),
            natural_translation=str(data.get("natural_translation", "")),
            context_note=str(data.get("context_note", "")),
        )


Lexicon = dict[str, Entry]


def is_legacy_lexicon(data: Any) -> bool:
    """True for the flat ``{term: conlang}`` file format."""
    return isinstance(data, dict) and "entries" not in data and all(
        isinstance(value, str) for value in data.values()
    )


def parse_lexicon(text: str) -> tuple[str | None, Lexicon]:
    """Parse lexicon.json in either the current or the legacy flat format."""
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("lexicon.json must contain an object")
    if is_legacy_lexicon(data):
        return None, {str(term): Entry.legacy(str(conlang)) for term, conlang in data.items()}
    entries = data.get("entries", {})
    if not isinstance(entries, dict):
        raise ValueError("lexicon.entries must be an object")
    language_id = data.get("language_id")
    return (str(language_id) if language_id else None), {
        str(term): Entry.from_dict(raw) for term, raw in entries.items()
    }


def dump_lexicon(language_id: str, entries: Lexicon) -> str:
    """One entry per line, keys sorted, so pull request diffs stay small."""
    lines = [
        f"    {json.dumps(term, ensure_ascii=False)}: {json.dumps(entry.to_dict(), ensure_ascii=False, sort_keys=True)}"
        for term, entry in sorted(entries.items())
    ]
    body = ",\n".join(lines)
    return (
        "{\n"
        f'  "language_id": {json.dumps(language_id, ensure_ascii=False)},\n'
        '  "entries": {\n'
        f"{body}\n"
        "  }\n"
        "}\n"
    )


def alias_index(entries: Lexicon) -> dict[str, str]:
    """Map every headword and alias to its headword."""
    index: dict[str, str] = {}
    for term, entry in entries.items():
        index.setdefault(term, term)
        for alias in entry.aliases:
            index.setdefault(alias, term)
    return index


def conlang_index(entries: Lexicon) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for term, entry in entries.items():
        if entry.conlang:
            index.setdefault(entry.conlang.lower(), []).append(term)
    return index
