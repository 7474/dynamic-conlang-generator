"""Registration policy and term resolution over a language store.

Resolution order (docs/design.md 3.1): passthrough -> gap -> own lexicon and
aliases -> parent mapping -> unresolved. Every write goes through the store's
file lock and is rewritten in the one-entry-per-line format.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .dcg import RuleSet, WordGenerator
from .design import field_for_gloss
from .model import Entry, Gap, Lexicon, alias_index, conlang_index, now_iso
from .store import LanguageStore


@dataclass
class Resolution:
    kind: str  # passthrough | gap | word | parent | unresolved
    term: str
    headword: str | None = None
    form: str | None = None
    entry: Entry | None = None
    gap: Gap | None = None
    parent_form: str | None = None


class LexiconService:
    def __init__(self, store: LanguageStore, persist: bool = True) -> None:
        self.store = store
        self.persist = persist
        self.info = store.load_language()
        self.design = store.load_design()
        self.rules = RuleSet.from_design(self.design)
        self.generator = WordGenerator(self.rules)
        self.entries: Lexicon = store.load_lexicon()
        self._parent: "LexiconService | None" = None
        self._parent_loaded = False

    # --- lookups -----------------------------------------------------------

    @property
    def language_id(self) -> str:
        return self.store.language_id

    @property
    def design_version(self) -> int:
        return int(self.design.get("version", 1))

    def parent(self) -> "LexiconService | None":
        if not self._parent_loaded:
            parent_store = self.store.parent()
            self._parent = LexiconService(parent_store, persist=False) if parent_store and parent_store.exists() else None
            self._parent_loaded = True
        return self._parent

    def find(self, term: str) -> tuple[str, Entry] | None:
        headword = alias_index(self.entries).get(term)
        if headword is None:
            return None
        return headword, self.entries[headword]

    def taken_forms(self) -> set[str]:
        return {form for form in conlang_index(self.entries)}

    def gap_for(self, term: str) -> tuple[str, Gap] | None:
        found = self.find(term)
        if found is not None:
            headword, entry = found
            if entry.status == "absent" and entry.gap is not None:
                return headword, entry.gap
            return None
        parent = self.parent()
        if parent is not None:
            return parent.gap_for(term)
        return None

    def field_gap(self, field: str) -> Gap | None:
        spec = (self.design.get("absent_fields") or {}).get(field)
        if not isinstance(spec, dict):
            return None
        return Gap.from_dict(spec)

    def map_from_parent(self, form: str) -> str:
        derivation = self.info.derivation or {}
        out = form
        for pair in derivation.get("phonology_map", []):
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                out = out.replace(str(pair[0]), str(pair[1]))
        for old, new in (derivation.get("suffix_map") or {}).items():
            if out.endswith(str(old)):
                out = out[: -len(str(old))] + str(new)
                break
        return out

    def resolve(self, term: str) -> Resolution:
        found = self.find(term)
        if found is not None:
            headword, entry = found
            if entry.passthrough:
                return Resolution("passthrough", term, headword, term, entry)
            if entry.status == "absent" and entry.gap is not None:
                return Resolution("gap", term, headword, None, entry, entry.gap)
            if entry.status != "deprecated" and entry.conlang:
                return Resolution("word", term, headword, entry.conlang, entry)
        parent = self.parent()
        if parent is not None:
            parent_gap = parent.gap_for(term)
            if parent_gap is not None and found is None:
                headword, gap = parent_gap
                return Resolution("gap", term, headword, None, None, gap)
            parent_found = parent.find(term)
            if parent_found is not None:
                headword, entry = parent_found
                if entry.status == "canon" and entry.conlang and not entry.passthrough:
                    return Resolution("parent", term, headword, self.map_from_parent(entry.conlang), None, None, entry.conlang)
        return Resolution("unresolved", term)

    # --- mutations ---------------------------------------------------------

    def _save(self) -> None:
        if self.persist:
            self.store.save_lexicon(self.entries)

    def _etymology(self, op: str, form: str, meaning: str = "", detail: str = "") -> dict[str, Any]:
        step: dict[str, Any] = {"op": op, "form": form}
        if meaning:
            step["meaning"] = meaning
        if detail:
            step["detail"] = detail
        return {"root": None, "steps": [step], "loan_from": None}

    def register(
        self,
        term: str,
        gloss: Iterable[str] | None = None,
        conlang: str | None = None,
        *,
        pos: str = "",
        field: str = "",
        origin: str | None = None,
        status: str = "canon",
        introduced_in: str = "",
        note: str = "",
        aliases: Iterable[str] = (),
        passthrough: bool = False,
    ) -> Entry:
        """Register a term. Returns the existing entry unchanged if present."""
        if not isinstance(term, str) or not term.strip():
            raise ValueError("term must be a non-empty string")
        found = self.find(term)
        if found is not None:
            return found[1]

        gloss_list = [str(g).strip() for g in (gloss or []) if str(g).strip()]
        if passthrough:
            entry = Entry(conlang=None, gloss=gloss_list, pos=pos or "proper", field=field, origin="manual",
                          status=status, passthrough=True, aliases=list(aliases), introduced_in=introduced_in,
                          note=note, design_version=self.design_version)
        elif conlang is not None:
            form = str(conlang).strip()
            if not form:
                raise ValueError("conlang must be a non-empty string")
            if form.lower() in self.taken_forms() or form.lower() in {r.lower() for r in self.rules.reserved_forms}:
                raise ValueError(f"conlang form already in use or reserved: {form}")
            entry = Entry(conlang=form, gloss=gloss_list, pos=pos, field=field, origin=origin or "manual", status=status,
                          aliases=list(aliases), introduced_in=introduced_in, note=note, design_version=self.design_version)
        elif gloss_list:
            taken = self.taken_forms()
            base = self.generator.word_from_gloss_parts(gloss_list)
            form = self.generator.unique_form(
                lambda attempt: base if attempt == 0 else self.generator.generate_word_from_term(f"{term}#{attempt}"),
                taken,
            )
            op = "compound" if len(gloss_list) > 1 else "root"
            entry = Entry(conlang=form, gloss=gloss_list, pos=pos, field=field or field_for_gloss(self.design, gloss_list[0]) or "",
                          origin=origin or "gloss", status=status, etymology=self._etymology(op, form, " ".join(gloss_list)),
                          aliases=list(aliases), introduced_in=introduced_in, note=note, design_version=self.design_version)
        else:
            taken = self.taken_forms()
            form = self.generator.unique_form(
                lambda attempt: self.generator.generate_word_from_term(term if attempt == 0 else f"{term}#{attempt}"),
                taken,
            )
            entry = Entry(conlang=form, gloss=[], pos=pos, field=field, origin=origin or "synthetic", status=status,
                          etymology=self._etymology("root", form), aliases=list(aliases), introduced_in=introduced_in,
                          note=note, design_version=self.design_version)

        problems = entry.problems(term)
        if problems:
            raise ValueError("; ".join(problems))
        self.entries[term] = entry
        self._save()
        return entry

    def register_inherited(self, term: str, form: str, parent_form: str, introduced_in: str = "") -> Entry:
        found = self.find(term)
        if found is not None:
            return found[1]
        if form.lower() in self.taken_forms():
            form = self.generator.unique_form(
                lambda attempt: form if attempt == 0 else self.generator.generate_word_from_term(f"{term}#{attempt}"),
                self.taken_forms(),
            )
        parent_id = self.info.parent_language_id or ""
        entry = Entry(conlang=form, origin="inherited", status="provisional", introduced_in=introduced_in,
                      etymology={"root": None, "steps": [{"op": "map", "form": form, "detail": f"{parent_id}:{parent_form}"}], "loan_from": None},
                      design_version=self.design_version)
        self.entries[term] = entry
        self._save()
        return entry

    def set_gap(
        self,
        term: str,
        strategy: str,
        expression: Iterable[str] = (),
        source_language: str | None = None,
        note: str = "",
        gloss: Iterable[str] = (),
        field: str = "",
        introduced_in: str = "",
    ) -> Entry:
        found = self.find(term)
        if found is not None and found[1].status != "absent":
            raise ValueError(f"{term} already has a word; deprecate it before marking the concept absent")
        gap = Gap(strategy=strategy, expression=[str(x) for x in expression if str(x).strip()],
                  source_language=source_language, note=note)
        entry = Entry(conlang=None, gloss=[str(g) for g in gloss if str(g).strip()], field=field, origin="manual",
                      status="absent", gap=gap, introduced_in=introduced_in, design_version=self.design_version)
        problems = entry.problems(term)
        if problems:
            raise ValueError("; ".join(problems))
        self.entries[term] = entry
        self._save()
        return entry

    def clear_gap(self, term: str) -> None:
        found = self.find(term)
        if found is None or found[1].status != "absent":
            raise ValueError(f"{term} is not registered as an absent concept")
        del self.entries[found[0]]
        self._save()

    def _require(self, term: str) -> tuple[str, Entry]:
        found = self.find(term)
        if found is None:
            raise ValueError(f"unknown term: {term}")
        return found

    def confirm(self, terms: Iterable[str] = (), introduced_in: str | None = None) -> list[str]:
        changed: list[str] = []
        targets = [self._require(t)[0] for t in terms]
        if introduced_in is not None:
            targets += [t for t, e in self.entries.items() if e.introduced_in == introduced_in]
        for headword in dict.fromkeys(targets):
            entry = self.entries[headword]
            if entry.status == "provisional":
                entry.status = "canon"
                changed.append(headword)
        if changed:
            self._save()
        return changed

    def reject(self, terms: Iterable[str] = (), introduced_in: str | None = None) -> list[str]:
        removed: list[str] = []
        targets = [self._require(t)[0] for t in terms]
        if introduced_in is not None:
            targets += [t for t, e in self.entries.items() if e.introduced_in == introduced_in]
        for headword in dict.fromkeys(targets):
            if self.entries[headword].status == "provisional":
                del self.entries[headword]
                removed.append(headword)
        if removed:
            self._save()
        return removed

    def revise(self, term: str, new_form: str) -> Entry:
        headword, entry = self._require(term)
        if entry.locked:
            raise ValueError(f"{headword} is locked")
        if entry.status == "absent":
            raise ValueError(f"{headword} is an absent concept; clear the gap first")
        new_form = new_form.strip()
        if not new_form:
            raise ValueError("new form must be a non-empty string")
        if new_form.lower() in self.taken_forms() - {(entry.conlang or "").lower()}:
            raise ValueError(f"conlang form already in use: {new_form}")
        if entry.conlang and entry.conlang != new_form and entry.conlang not in entry.aliases:
            entry.aliases.append(entry.conlang)
        entry.conlang = new_form
        self._save()
        return entry

    def deprecate(self, term: str) -> Entry:
        headword, entry = self._require(term)
        if entry.locked:
            raise ValueError(f"{headword} is locked")
        entry.status = "deprecated"
        self._save()
        return entry

    def lock(self, term: str, locked: bool = True) -> Entry:
        _, entry = self._require(term)
        entry.locked = locked
        self._save()
        return entry

    def add_alias(self, term: str, alias: str) -> Entry:
        headword, entry = self._require(term)
        alias = alias.strip()
        if not alias:
            raise ValueError("alias must be a non-empty string")
        other = alias_index(self.entries).get(alias)
        if other is not None and other != headword:
            raise ValueError(f"alias already points to {other}")
        if alias not in entry.aliases and alias != headword:
            entry.aliases.append(alias)
            self._save()
        return entry

    def same_root(self, term: str) -> list[str]:
        _, entry = self._require(term)
        root = (entry.etymology or {}).get("root")
        if not root:
            return []
        return sorted(t for t, e in self.entries.items() if (e.etymology or {}).get("root") == root and t != term)

    def touch(self) -> None:
        """Rewrite the lexicon file in canonical form (used by migration)."""
        self._save()

    def snapshot(self) -> Lexicon:
        return {term: Entry.from_dict(entry.to_dict()) for term, entry in self.entries.items()}

    def stamp(self, term: str) -> None:
        if term in self.entries:
            self.entries[term].created_at = now_iso()
