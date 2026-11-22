"""Invariant checks over a language (docs/design.md 3.11).

Errors block a merge; warnings are advisory. ``base_ref`` enables the
git-diff checks (locked entries must not change).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import subprocess
from typing import Any

from .dcg import edit_distance
from .design import validate_design
from .lexicon import LexiconService
from .model import Lexicon, alias_index, conlang_index, parse_lexicon
from .store import LanguageStore

PROVISIONAL_MAX_AGE_DAYS = 30


@dataclass
class LintReport:
    language_id: str
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def error(self, check: str, message: str, term: str | None = None) -> None:
        item = {"check": check, "message": message}
        if term is not None:
            item["term"] = term
        self.errors.append(item)

    def warn(self, check: str, message: str, term: str | None = None) -> None:
        item = {"check": check, "message": message}
        if term is not None:
            item["term"] = term
        self.warnings.append(item)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "language_id": self.language_id,
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
            "counts": self.counts,
        }


def _git_show(repo_root: Path, ref: str, relpath: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "show", f"{ref}:{relpath.as_posix()}"],
            cwd=repo_root, capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    if out.returncode != 0:
        return None
    return out.stdout


def _base_lexicon(store: LanguageStore, base_ref: str, repo_root: Path) -> Lexicon | None:
    for path in (store.lexicon_path, store.legacy_lexicon_path):
        try:
            rel = path.resolve().relative_to(repo_root.resolve())
        except ValueError:
            continue
        text = _git_show(repo_root, base_ref, rel)
        if text is not None:
            try:
                return parse_lexicon(text)[1]
            except ValueError:
                return None
    return None


def lint_language(
    store: LanguageStore,
    *,
    base_ref: str | None = None,
    repo_root: Path | None = None,
    allow_provisional: bool = False,
) -> LintReport:
    report = LintReport(language_id=store.language_id)
    repo_root = repo_root or Path.cwd()

    # -- design ---------------------------------------------------------------
    try:
        design = store.load_design()
        for problem in validate_design(design):
            report.error("design", problem)
    except ValueError as exc:
        report.error("design", str(exc))
        design = {}

    # -- lexicon shape --------------------------------------------------------
    try:
        service = LexiconService(store, persist=False)
    except ValueError as exc:
        report.error("schema", f"lexicon.json could not be parsed: {exc}")
        return report
    entries = service.entries

    for term, entry in entries.items():
        for problem in entry.problems(term):
            report.error("schema", problem, term)

    for form, terms in conlang_index(entries).items():
        if len(terms) > 1:
            report.error("uniqueness", f"conlang form {form!r} is shared by {sorted(terms)}", terms[0])

    seen_alias: dict[str, str] = {}
    for term, entry in entries.items():
        for alias in entry.aliases:
            if alias in entries and alias != term:
                report.error("alias", f"alias {alias!r} of {term!r} is also a headword", term)
            elif alias in seen_alias and seen_alias[alias] != term:
                report.error("alias", f"alias {alias!r} points to both {seen_alias[alias]!r} and {term!r}", term)
            seen_alias.setdefault(alias, term)

    reserved = {str(r).lower() for r in design.get("reserved_forms", [])} if design else set()
    for term, entry in entries.items():
        if entry.conlang and entry.conlang.lower() in reserved and entry.origin != "manual":
            report.error("reserved", f"{term!r} uses reserved form {entry.conlang!r}", term)

    index = alias_index(entries)
    for term, entry in entries.items():
        if entry.status == "absent" and entry.gap is not None and entry.gap.strategy == "circumlocution":
            for part in entry.gap.expression:
                if part not in index:
                    report.warn("gap", f"circumlocution for {term!r} uses unregistered word {part!r}", term)

    # -- provisional on the protected branch ---------------------------------
    now = datetime.now(timezone.utc)
    for term, entry in entries.items():
        if entry.status != "provisional":
            continue
        if allow_provisional:
            report.warn("provisional", f"{term!r} is still provisional", term)
        else:
            report.error("provisional", f"{term!r} is provisional; confirm or reject it before merging", term)
        try:
            created = datetime.fromisoformat(entry.created_at.replace("Z", "+00:00"))
            if now - created > timedelta(days=PROVISIONAL_MAX_AGE_DAYS):
                report.warn("provisional-age", f"{term!r} has been provisional for over {PROVISIONAL_MAX_AGE_DAYS} days", term)
        except ValueError:
            report.warn("schema", f"{term!r} has an unparsable created_at", term)

    # -- locked entries must not change against the base -----------------------
    if base_ref:
        base = _base_lexicon(store, base_ref, repo_root)
        if base is None:
            report.warn("locked", f"could not read lexicon at {base_ref}; skipped locked-entry diff")
        else:
            for term, old in base.items():
                if not old.locked:
                    continue
                new = entries.get(term)
                if new is None:
                    report.error("locked", f"locked entry {term!r} was removed", term)
                elif (new.conlang, new.status) != (old.conlang, old.status):
                    report.error("locked", f"locked entry {term!r} changed ({old.conlang}/{old.status} -> {new.conlang}/{new.status})", term)

    # -- near collisions outside a family -------------------------------------
    forms = [(term, entry.conlang.lower(), (entry.etymology or {}).get("root"), entry.field)
             for term, entry in entries.items() if entry.conlang]
    for i, (term_a, form_a, root_a, field_a) in enumerate(forms):
        for term_b, form_b, root_b, field_b in forms[i + 1:]:
            if abs(len(form_a) - len(form_b)) > 1:
                continue
            same_family = (root_a and root_a == root_b) or (field_a and field_a == field_b)
            if not same_family and edit_distance(form_a, form_b) == 1:
                report.warn("near-collision", f"{term_a!r} ({form_a}) and {term_b!r} ({form_b}) differ by one letter", term_a)

    # -- root crowding balance check ------------------------------------------
    root_members: dict[str, list[str]] = {}
    for term, entry in entries.items():
        root_name = (entry.etymology or {}).get("root")
        if root_name and entry.status in ("canon", "provisional"):
            root_members.setdefault(str(root_name), []).append(term)
    for root_name, members in sorted(root_members.items()):
        if len(members) > 8:
            report.warn(
                "root-crowding",
                f"root {root_name!r} has {len(members)} derived words; consider splitting a secondary root or adding a root note",
                sorted(members)[0],
            )

    # -- translations -----------------------------------------------------------
    from .pipeline import Translator  # local import: pipeline depends on lexicon

    translator = Translator(service)
    checked = 0
    for record in store.iter_translations():
        for used in record.used_terms:
            entry = entries.get(index.get(used, used))
            if entry is not None and entry.status == "absent" and entry.conlang:
                report.error("gap", f"translation {record.id} renders absent concept {used!r} as a word", used)
        # 透過語と欠落概念も既登録で決定的に訳せるので、再翻訳一致の検査対象に入れる
        # （FR-10「既登録語だけの訳文が再翻訳で一致すること」）。除くと、透過語や欠落を
        # 含む訳文が検査から漏れる。借用方針の欠落は照合翻訳で未解決になるので、
        # 下の `again.unresolved` で自然に飛ばされる。
        resolvable = all(
            (e := entries.get(index.get(u, u))) is not None and e.status in ("canon", "absent")
            for u in record.used_terms
        )
        if not record.used_terms or not resolvable:
            continue
        try:
            again = translator.translate_sentence(record.source_text, dictionary_only=True, dry_run=True)
        except ValueError as exc:
            report.warn("retranslate", f"{record.id}: {exc}")
            continue
        checked += 1
        if again.unresolved:
            continue
        if again.translation != record.translation:
            report.error("retranslate", f"{record.id}: stored {record.translation!r} but dictionary now yields {again.translation!r}")

    # -- legacy file ------------------------------------------------------------
    if store.language_id == "default" and store.lexicon_path.exists() and store.legacy_lexicon_path.exists():
        report.warn("legacy", "dictionary/lexicon.json (flat legacy file) still exists next to dictionary/default/lexicon.json")

    report.counts = {
        "entries": len(entries),
        "canon": sum(1 for e in entries.values() if e.status == "canon"),
        "provisional": sum(1 for e in entries.values() if e.status == "provisional"),
        "absent": sum(1 for e in entries.values() if e.status == "absent"),
        "translations_checked": checked,
        "errors": len(report.errors),
        "warnings": len(report.warnings),
    }
    return report


_MANUSCRIPT_PHRASE_RE = re.compile(r"(?<![|｜])(?:《(?![《])([^》\n]+)》|〈([^〉\n]+)〉)")
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z'-]*|—")


def check_manuscripts(root: Path, paths: list[Path], *, language_id: str | None = None) -> dict[str, Any]:
    """Scan novel manuscripts for conlang phrases and check them against lexicons and translation records."""
    languages = [language_id] if language_id else LanguageStore.list_languages(root)
    services = [LexiconService(LanguageStore(root, lang), persist=False) for lang in languages if LanguageStore(root, lang).exists()]
    form_map: dict[str, list[dict[str, Any]]] = {}
    record_map: dict[str, dict[str, Any]] = {}
    for svc in services:
        for term, entry in svc.entries.items():
            if entry.conlang:
                form_map.setdefault(entry.conlang.lower(), []).append({
                    "language_id": svc.language_id,
                    "term": term,
                    "conlang": entry.conlang,
                    "status": entry.status,
                })
        syntax = (svc.design.get("syntax") or {})
        for key in ("past", "negation", "question", "plural"):
            marker = str(syntax.get(key) or "").strip().lstrip("-")
            if marker:
                form_map.setdefault(marker.lower(), []).append({
                    "language_id": svc.language_id,
                    "term": f"[{key}]",
                    "conlang": marker,
                    "status": "marker",
                })
        for rec in svc.store.iter_translations():
            if rec.translation:
                record_map.setdefault(rec.translation.strip().lower(), {
                    "language_id": svc.language_id,
                    "id": rec.id,
                    "source_text": rec.source_text,
                    "natural_translation": rec.natural_translation,
                })

    targets: list[Path] = []
    for p in paths:
        if p.is_dir():
            targets.extend(sorted(p.rglob("*.md")))
            targets.extend(sorted(p.rglob("*.txt")))
        elif p.is_file():
            targets.append(p)

    phrases: list[dict[str, Any]] = []
    unknown_tokens: list[dict[str, Any]] = []
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        # Strip standard Kakuyomu ruby `|漢字《ルビ》` first
        stripped = re.sub(r"[|｜][^|｜\n《]+《[^》]+》", "", text)
        for line_no, line in enumerate(stripped.splitlines(), start=1):
            for match in _MANUSCRIPT_PHRASE_RE.finditer(line):
                raw = (match.group(1) or match.group(2) or "").strip()
                if not raw or not re.search(r"[A-Za-z]", raw):
                    continue
                tokens = _LATIN_TOKEN_RE.findall(raw)
                if not tokens:
                    continue
                resolved_tokens = []
                missing = []
                for tok in tokens:
                    if tok == "—":
                        resolved_tokens.append({"token": tok, "matches": [{"term": "[gap]", "status": "absent"}]})
                        continue
                    hits = form_map.get(tok.lower(), [])
                    resolved_tokens.append({"token": tok, "matches": hits})
                    if not hits:
                        missing.append(tok)
                        unknown_tokens.append({
                            "file": str(file_path),
                            "line": line_no,
                            "phrase": raw,
                            "token": tok,
                        })
                rec = record_map.get(raw.lower())
                phrases.append({
                    "file": str(file_path),
                    "line": line_no,
                    "phrase": raw,
                    "recorded_id": rec["id"] if rec else None,
                    "language_id": rec["language_id"] if rec else (
                        resolved_tokens[0]["matches"][0]["language_id"]
                        if resolved_tokens and resolved_tokens[0]["matches"] and "language_id" in resolved_tokens[0]["matches"][0]
                        else None
                    ),
                    "unknown_tokens": missing,
                })

    return {
        "ok": len(unknown_tokens) == 0,
        "files_checked": len(targets),
        "phrase_count": len(phrases),
        "unknown_tokens": unknown_tokens,
        "phrases": phrases,
    }
