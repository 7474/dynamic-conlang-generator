"""Exports, bulk import and whole-language bundles (docs/design.md 2.7, 2.8, FR-01)."""

from __future__ import annotations

import csv
from io import StringIO
import json
from typing import Any, Iterable

from .lexicon import LexiconService
from .model import Entry, Lexicon

COLUMNS = ["term", "conlang", "gloss", "pos", "field", "status", "aliases", "introduced_in", "etymology", "structure", "origin", "note"]
DEFAULT_COLUMNS = ["term", "conlang", "gloss", "pos", "status", "aliases", "introduced_in", "etymology"]
SORTS = ("term", "conlang", "family")


def structure_note(entry: Entry) -> str:
    """Structural derivation without repeating the entry's narrative lore note."""
    if not entry.etymology:
        return ""
    steps = entry.etymology.get("steps") or []
    root = entry.etymology.get("root") or ""
    loan = entry.etymology.get("loan_from") or ""
    parts: list[str] = []
    if root:
        parts.append(f"語根 {root}")
    for step in steps:
        if not isinstance(step, dict):
            continue
        op = str(step.get("op", ""))
        form = str(step.get("form", ""))
        detail = str(step.get("detail", ""))
        if op == "root":
            if not root and form:
                parts.append(f"語根 {form}")
        elif op == "compound":
            if form:
                parts.append(f"複合 {form}")
        elif op == "affix":
            affix = detail.split(":", 1)[-1] if ":" in detail else detail
            parts.append(f"接辞 -{affix}" if affix else f"派生 {form}")
        elif op == "ablaut":
            change = detail.split(":", 1)[-1] if ":" in detail else detail
            parts.append(f"母音交替（{change}）" if change else "母音交替")
        elif op == "wear":
            parts.append(f"音変化 → {form}" if form else "音変化")
        elif op == "loan":
            src = loan or detail or "外語"
            parts.append(f"借用（{src}）")
        elif op == "map":
            parts.append(f"写像（{detail}）" if detail else f"写像 → {form}")
    return " ＋ ".join(parts)


def etymology_note(entry: Entry) -> str:
    """``form < part-part「meaning」`` style note from the recorded steps."""
    if not entry.etymology:
        return ""
    steps = entry.etymology.get("steps") or []
    if not steps:
        return ""
    forms = [str(step.get("form", "")) for step in steps if step.get("form")]
    meaning = next((str(step.get("meaning")) for step in steps if step.get("meaning")), "")
    detail = next((str(step.get("detail")) for step in steps if step.get("detail")), "")
    origin = forms[0] if forms else ""
    parts = []
    if len(forms) > 1 or detail:
        parts.append(f"＜ {detail or origin}")
    if meaning:
        parts.append(f"「{meaning}」")
    return " ".join(parts).strip()


def _cell(entry: Entry, term: str, column: str) -> str:
    if column == "term":
        return term
    if column == "gloss":
        return ";".join(entry.gloss)
    if column == "aliases":
        return ";".join(entry.aliases)
    if column == "etymology":
        return etymology_note(entry)
    if column == "structure":
        return structure_note(entry)
    if column == "conlang":
        return entry.conlang or ""
    value = getattr(entry, column, "")
    return "" if value is None else str(value)


def export_rows(
    entries: Lexicon,
    columns: Iterable[str] | None = None,
    sort: str = "term",
    statuses: Iterable[str] | None = None,
) -> tuple[list[str], list[list[str]]]:
    columns = [c for c in (columns or DEFAULT_COLUMNS)]
    unknown = [c for c in columns if c not in COLUMNS]
    if unknown:
        raise ValueError(f"unknown columns: {unknown}; choose from {COLUMNS}")
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {SORTS}")
    wanted = set(statuses) if statuses else {"canon"}

    items = [(term, entry) for term, entry in entries.items() if entry.status in wanted]
    if sort == "term":
        items.sort(key=lambda kv: kv[0])
    elif sort == "conlang":
        items.sort(key=lambda kv: ((kv[1].conlang or "").lower(), kv[0]))
    else:
        items.sort(key=lambda kv: ((kv[1].etymology or {}).get("root") or "", kv[1].field, kv[0]))
    return columns, [[_cell(entry, term, column) for column in columns] for term, entry in items]


def export_table(entries: Lexicon, fmt: str, **options: Any) -> str:
    if fmt == "json":
        columns, rows = export_rows(entries, **options)
        return json.dumps([dict(zip(columns, row)) for row in rows], ensure_ascii=False, indent=2) + "\n"
    if fmt not in {"csv", "tsv"}:
        raise ValueError("format must be csv, tsv or json")
    columns, rows = export_rows(entries, **options)
    output = StringIO()
    writer = csv.writer(output, delimiter="," if fmt == "csv" else "\t", lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return output.getvalue()


def export_dictionary(dictionary: dict[str, str], fmt: str) -> str:
    """Two-column export of a flat mapping (kept for the low-level CLI)."""
    entries = {term: Entry.legacy(form) for term, form in dictionary.items()}
    return export_table(entries, fmt, columns=["term", "conlang"], statuses=["canon"])


def gaps_list(service: LexiconService) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for term, entry in sorted(service.entries.items()):
        if entry.status == "absent" and entry.gap is not None:
            out.append({
                "term": term,
                "gloss": entry.gloss,
                "field": entry.field,
                "strategy": entry.gap.strategy,
                "expression": entry.gap.expression,
                "source_language": entry.gap.source_language,
                "note": entry.gap.note,
                "introduced_in": entry.introduced_in,
                "scope": "term",
            })
    for name, spec in sorted((service.design.get("absent_fields") or {}).items()):
        out.append({
            "term": None,
            "field": name,
            "strategy": spec.get("strategy"),
            "expression": spec.get("expression", []),
            "source_language": spec.get("source_language"),
            "note": spec.get("note", ""),
            "scope": "field",
        })
    return out


# --- bulk import -----------------------------------------------------------

IMPORT_COLUMNS = ["term", "gloss", "pos", "field", "conlang", "introduced_in", "aliases", "passthrough", "note"]


def parse_import(text: str, fmt: str) -> list[dict[str, Any]]:
    if fmt == "json":
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("import JSON must be an array of row objects")
        return [dict(row) for row in data]
    if fmt not in {"csv", "tsv"}:
        raise ValueError("format must be csv, tsv or json")
    reader = csv.DictReader(StringIO(text), delimiter="," if fmt == "csv" else "\t")
    return [dict(row) for row in reader]


def _split(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(";") if part.strip()]


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def import_entries(service: LexiconService, rows: list[dict[str, Any]], dry_run: bool = False,
                   status: str = "canon", word_kind: str = "default") -> list[dict[str, Any]]:
    """Register rows one by one. Existing terms are skipped, errors are per row."""
    if dry_run:
        service = LexiconService(service.store, persist=False)
    results: list[dict[str, Any]] = []
    for number, row in enumerate(rows, start=1):
        term = str(row.get("term", "")).strip()
        if not term:
            results.append({"row": number, "term": term, "result": "error", "reason": "term is empty"})
            continue
        if service.find(term) is not None:
            results.append({"row": number, "term": term, "result": "skipped", "reason": "already registered"})
            continue
        try:
            conlang = str(row.get("conlang", "") or "").strip() or None
            entry = service.register(
                term,
                _split(row.get("gloss")),
                conlang,
                pos=str(row.get("pos", "") or ""),
                field=str(row.get("field", "") or ""),
                status=status,
                introduced_in=str(row.get("introduced_in", "") or ""),
                note=str(row.get("note", "") or ""),
                aliases=_split(row.get("aliases")),
                passthrough=_truthy(row.get("passthrough")),
                word_kind=word_kind,
            )
            results.append({"row": number, "term": term, "result": "registered", "conlang": entry.conlang,
                            "status": entry.status, "origin": entry.origin})
        except ValueError as exc:
            results.append({"row": number, "term": term, "result": "error", "reason": str(exc)})
    return results
