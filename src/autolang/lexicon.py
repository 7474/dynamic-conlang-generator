"""Registration policy and term resolution over a language store.

Resolution order (docs/design.md 3.1): passthrough -> gap -> own lexicon and
aliases -> parent mapping -> unresolved. Every write goes through the store's
file lock and is rewritten in the one-entry-per-line format.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .dcg import RuleSet, WordGenerator
from .etymology import Candidate, EtymologyEngine
from .model import Entry, Gap, Lexicon, Root, alias_index, conlang_index, now_iso
from .store import LanguageStore

WORD_KINDS = ("proper", "basic", "default")
_MATCH_ORDER = {"term": 0, "conlang": 1, "gloss": 2, "alias": 3}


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
        # 語根は語生成のたびに読み直さず、サービスが持つ 1 つの写しを使う（docs/design.md 3.3-4）。
        self.roots: dict[str, Root] = store.load_roots()
        self._roots_dirty = False
        # 直近の register が出した語族外・編集距離1 の警告（docs/design.md 3.3-8）。
        self.last_warnings: list[str] = []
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

    @staticmethod
    def _match_kind(term: str, entry: Entry, needle: str) -> str | None:
        """一致した箇所（見出し語 / 架空語 / グロス / 別名）。空の検索語は全件に当たる。"""
        if not needle:
            return "term"
        if needle in term.lower():
            return "term"
        if entry.conlang and needle in entry.conlang.lower():
            return "conlang"
        if any(needle in str(g).lower() for g in entry.gloss):
            return "gloss"
        if any(needle in str(a).lower() for a in entry.aliases):
            return "alias"
        return None

    def search(
        self,
        query: str,
        *,
        status: str | None = None,
        pos: str | None = None,
        introduced_in: str | None = None,
        field: str | None = None,
        root: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """見出し語・架空語・グロス・別名の部分一致（FR-01、UC-15）。

        別名で当たっても返るのは現行エントリ（見出し語）。並びは一致種別
        （見出し語 → 架空語 → グロス → 別名）、次に見出し語の辞書順で決定的。
        絞込は状態・品詞・導入位置・意味場・語族（語根）。
        """
        needle = str(query or "").strip().lower()
        out: list[dict[str, Any]] = []
        for term in sorted(self.entries):
            entry = self.entries[term]
            entry_root = (entry.etymology or {}).get("root")
            if status and entry.status != status:
                continue
            if pos and entry.pos != pos:
                continue
            if introduced_in and entry.introduced_in != introduced_in:
                continue
            if field and (entry.field or "") != field:
                continue
            if root and entry_root != root:
                continue
            matched = self._match_kind(term, entry, needle)
            if matched is None:
                continue
            out.append({
                "term": term,
                "conlang": entry.conlang,
                "gloss": list(entry.gloss),
                "pos": entry.pos,
                "field": entry.field,
                "origin": entry.origin,
                "status": entry.status,
                "aliases": list(entry.aliases),
                "introduced_in": entry.introduced_in,
                "root": entry_root,
                "note": entry.note,
                "matched": matched,
            })
        out.sort(key=lambda row: (_MATCH_ORDER[row["matched"]], row["term"]))
        if limit is not None and int(limit) >= 0:
            out = out[: int(limit)]
        return out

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
        """辞書を書く。新しい語根があれば同じ書き込みで roots.json も書く（docs/design.md 7）。"""
        if not self.persist:
            return
        self.store.save_lexicon(self.entries)
        if self._roots_dirty:
            self.store.save_roots(self.roots)
            self._roots_dirty = False

    def add_roots(self, roots: dict[str, Root]) -> list[str]:
        """生成に伴う新しい語根を写しに足す。書き出しは `_save` が語の登録と一緒に行う。"""
        added: list[str] = []
        for form, root in sorted((roots or {}).items()):
            if not form or form in self.roots:
                continue
            self.roots[form] = root
            self._roots_dirty = True
            added.append(form)
        return added

    def save_roots(self) -> None:
        """語根だけを書き出す（辞書の書き込みを伴わない移行・修復用）。"""
        if self.persist:
            self.store.save_roots(self.roots)
            self._roots_dirty = False

    def _engine(self) -> EtymologyEngine:
        """語生成用の engine（docs/design.md 3.3）。

        語根は `store.load_roots()` ではなくサービスの写しを渡す。まだ書き出していない
        新語根も同じ要求の中で語族の起点になり、`persist=False` でも一貫する。
        """
        lookup: dict[str, str] = {}
        for headword in sorted(self.entries):
            entry = self.entries[headword]
            # 複合語の語形は構成語 1 語の訳ではないので、単一グロスの語だけを索引に入れる。
            if not entry.conlang or entry.status == "absent" or entry.passthrough or len(entry.gloss) != 1:
                continue
            lookup.setdefault(entry.gloss[0].strip().lower(), entry.conlang)
        engine = EtymologyEngine(self.design, self.roots, self.taken_forms(), lookup)
        engine.entries = dict(self.entries)
        return engine

    def _apply_phonology(self, token: str) -> str:
        """`phonology_replacements` を適用し、同じ字の重なりを畳む（docs/design.md 3.3-7）。"""
        out = token
        for src, dest in self.rules.phonology_replacements:
            out = out.replace(src, dest)
        compact: list[str] = []
        for ch in out:
            if not compact or compact[-1] != ch:
                compact.append(ch)
        return "".join(compact)

    def _wear_level(self, word_kind: str, pos: str) -> int:
        """語種の摩耗度（docs/design.md 3.3-6）。品詞 `proper` は固有名詞として扱う。"""
        kind = str(word_kind or "default").strip().lower() or "default"
        if pos == "proper":
            kind = "proper"
        if kind not in WORD_KINDS:
            raise ValueError(f"word_kind must be one of {WORD_KINDS}")
        levels = (self.design.get("wear_rules") or {}).get("levels") or {}
        try:
            return int(levels.get(kind, 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _generate(self, engine: EtymologyEngine, term: str, gloss_list: list[str], field: str) -> tuple[Candidate, str]:
        """語を作る（docs/design.md 3.3 の手順 1〜5）。候補と決まった意味場を返す。"""
        field_name = engine.field_for(gloss_list, field)
        if len(gloss_list) > 1:  # 2. 複合語
            candidate = engine.compound([engine.form_for_gloss(g) for g in gloss_list], gloss_list)
        elif gloss_list or field_name:
            # 3. 語族派生（未分類の意味場は語族を作らない）。4. 語根が無ければ新語根。
            root = engine.default_root(field_name) if field_name else None
            if root:
                candidate = engine.derive_from_root(root, gloss_list[0] if gloss_list else "", field_name)
            else:
                candidate = engine.new_stem(gloss_list, field_name)
        else:  # 5. グロスも意味場も無いときだけ見出し語の SHA-256 から合成する
            candidate = engine.from_headword(term)
        return candidate, field_name or candidate.field_name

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
        word_kind: str = "default",
    ) -> Entry:
        """Register a term. Returns the existing entry unchanged if present.

        語形を指定しない登録は docs/design.md 3.3 の手順 1〜8 で作る。意味場に語根が
        あれば語族から派生し、無ければ音象徴で新語根を合成する。見出し語の SHA-256 は
        グロスも意味場も無いときの最後の手段。語族外・編集距離1 の警告は
        `last_warnings` に残す。`word_kind` は `proper` / `basic` / `default`。
        """
        if not isinstance(term, str) or not term.strip():
            raise ValueError("term must be a non-empty string")
        self.last_warnings = []
        found = self.find(term)
        if found is not None:
            return found[1]

        gloss_list = [str(g).strip() for g in (gloss or []) if str(g).strip()]
        level = self._wear_level(word_kind, pos)
        new_roots: dict[str, Root] = {}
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
        else:
            engine = self._engine()
            candidate, field_name = self._generate(engine, term, gloss_list, field)
            steps = [dict(step) for step in candidate.steps]

            worn, wear_steps = engine.wear(candidate.form, level)  # 6. 語種の摩耗
            steps.extend(wear_steps)

            base = self._apply_phonology(worn) if worn != candidate.form else worn  # 7. 音韻規則と一意性
            form = self.generator.unique_form(
                lambda attempt: base if attempt == 0 else self.generator.generate_word_from_term(f"{term}#{attempt}"),
                self.taken_forms(),
            )
            if form != candidate.form and (not steps or steps[-1].get("form") != form):
                steps.append({"op": "affix", "form": form, "detail": "unique"})

            # 8. 語族外・編集距離1 の警告は戻り値と別に持つ（CLI が読む）。
            self.last_warnings = list(candidate.warnings) + engine.near_collision_warnings(
                form, field=field_name, root=candidate.root
            )
            entry = Entry(conlang=form, gloss=gloss_list, pos=pos, field=field_name,
                          origin=origin or ("gloss" if gloss_list else "synthetic"), status=status,
                          etymology={"root": candidate.root, "steps": steps, "loan_from": candidate.loan_from},
                          aliases=list(aliases), introduced_in=introduced_in, note=note,
                          design_version=self.design_version)
            new_roots = candidate.new_roots

        problems = entry.problems(term)
        if problems:
            raise ValueError("; ".join(problems))
        self.entries[term] = entry
        self.add_roots(new_roots)  # 語根は語と同じ書き込みで保存する（docs/design.md 7）
        self._save()
        return entry

    def register_inherited(
        self,
        term: str,
        form: str,
        parent_form: str,
        introduced_in: str = "",
        *,
        parent_entry: Entry | None = None,
    ) -> Entry:
        found = self.find(term)
        if found is not None:
            return found[1]
        if form.lower() in self.taken_forms():
            form = self.generator.unique_form(
                lambda attempt: form if attempt == 0 else self.generator.generate_word_from_term(f"{term}#{attempt}"),
                self.taken_forms(),
            )
        parent = self.parent()
        if parent_entry is None and parent is not None:
            parent_found = parent.find(term)
            if parent_found is not None:
                parent_entry = parent_found[1]
        parent_id = self.info.parent_language_id or ""
        parent_root = ((parent_entry.etymology or {}).get("root") if parent_entry else None) or None
        mapped_root = self.map_from_parent(str(parent_root)) if parent_root else None
        if mapped_root and parent is not None and parent_root in parent.roots and mapped_root not in self.roots:
            src_root = parent.roots[str(parent_root)]
            self.add_roots({
                mapped_root: Root(
                    field=src_root.field,
                    meaning=src_root.meaning,
                    created_at=src_root.created_at,
                    design_version=self.design_version,
                    seq=src_root.seq,
                    note=getattr(src_root, "note", ""),
                )
            })
        entry = Entry(
            conlang=form,
            gloss=list(parent_entry.gloss) if parent_entry else [],
            pos=parent_entry.pos if parent_entry else "",
            field=parent_entry.field if parent_entry else "",
            origin="inherited",
            status="provisional",
            introduced_in=introduced_in or (parent_entry.introduced_in if parent_entry else ""),
            note=parent_entry.note if parent_entry else "",
            etymology={
                "root": mapped_root,
                "steps": [{"op": "map", "form": form, "detail": f"{parent_id}:{parent_form}"}],
                "loan_from": None,
            },
            design_version=self.design_version,
        )
        self.entries[term] = entry
        self._save()
        return entry

    def inherit(self, introduced_in: str = "", dry_run: bool = False) -> list[dict[str, Any]]:
        """親の更新を子に取り込む明示操作（docs/design.md 3.7-5）。

        親の `canon` 語のうち、子に語も `absent` エントリも無いものだけを写像して
        `provisional` / `inherited` で足す。2 回目以降は既にある語を飛ばすので増えない。
        `dry_run` では何も書かない。
        """
        parent = self.parent()
        if parent is None:
            return []
        out: list[dict[str, Any]] = []
        for term in sorted(parent.entries):
            entry = parent.entries[term]
            if entry.status != "canon" or not entry.conlang or entry.passthrough:
                continue
            if self.find(term) is not None:
                continue
            mapped = self.map_from_parent(entry.conlang)
            if dry_run:
                out.append({"term": term, "conlang": mapped, "parent_form": entry.conlang})
                continue
            added = self.register_inherited(term, mapped, entry.conlang, introduced_in, parent_entry=entry)
            out.append({"term": term, "conlang": added.conlang, "parent_form": entry.conlang})
        return out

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

    def confirm(self, terms: Iterable[str] = (), introduced_in: str | None = None, *, all_entries: bool = False) -> list[str]:
        changed: list[str] = []
        targets = [self._require(t)[0] for t in terms]
        if all_entries:
            targets += [t for t, e in self.entries.items() if e.status == "provisional"]
        elif introduced_in is not None:
            targets += [t for t, e in self.entries.items() if e.introduced_in == introduced_in]
        for headword in dict.fromkeys(targets):
            entry = self.entries[headword]
            if entry.status == "provisional":
                entry.status = "canon"
                changed.append(headword)
        if changed:
            self._save()
        return changed

    def reject(self, terms: Iterable[str] = (), introduced_in: str | None = None, *, all_entries: bool = False) -> list[str]:
        removed: list[str] = []
        targets = [self._require(t)[0] for t in terms]
        if all_entries:
            targets += [t for t, e in self.entries.items() if e.status == "provisional"]
        elif introduced_in is not None:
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
