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
from .etymology import EtymologyEngine, service_engine
from .lexicon import LexiconService
from .model import Gap, TranslationRecord
from .speech import to_phonetic
from .store import LanguageStore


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

    def _mixed_surfaces(self) -> list[str]:
        """字種をまたぐ既登録見出し語（送り仮名つきの「呪い」など）。

        内容語は字種の連続で切るので、漢字とひらがなにまたがる見出し語は run 単位の
        照合では決して当たらない。欠落概念（`absent`）がこれに当たると、方針が適用され
        ずに漢字部分だけが新語として補完されてしまう（docs/design.md 3.1-2、FR-12）。
        """
        out = {
            term
            for term in self.known_terms
            if term and len(term) >= 2
            and not _CONTENT_RUN.fullmatch(term)
            and not _HIRAGANA_RUN.fullmatch(term)
        }
        return sorted(out, key=len, reverse=True)

    def _scan_mixed(self, text: str) -> list[tuple[str, str | None]]:
        """字種をまたぐ見出し語で原文を切り分ける。戻りは (未処理の断片, 見出し語)。"""
        surfaces = self._mixed_surfaces()
        if not surfaces:
            return [(text, None)]
        out: list[tuple[str, str | None]] = []
        buffer = ""
        index = 0
        while index < len(text):
            matched = next((s for s in surfaces if text.startswith(s, index)), None)
            if matched is None:
                buffer += text[index]
                index += 1
                continue
            if buffer:
                out.append((buffer, None))
                buffer = ""
            out.append(("", matched))
            index += len(matched)
        if buffer:
            out.append((buffer, None))
        return out

    def _segment(self, text: str) -> list[tuple[str, list[str] | None]]:
        chunks: list[tuple[str, list[str] | None]] = []
        for piece, term in self._scan_mixed(text):
            if term is not None:
                chunks.append((term, None))
                continue
            for run in _CONTENT_RUN.findall(piece):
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


@dataclass
class _Draft:
    """1 文を組み立てる途中の状態（docs/design.md 3.1 の手順 5〜8）。"""

    tokens: List[str] = field(default_factory=list)
    used: List[str] = field(default_factory=list)
    added: List[dict[str, Any]] = field(default_factory=list)
    gaps: List[dict[str, Any]] = field(default_factory=list)
    unresolved: List[str] = field(default_factory=list)
    passthrough: List[str] = field(default_factory=list)
    completed: bool = False


class Translator:
    def __init__(self, service: LexiconService, resolver: TextResolver | None = None) -> None:
        self.service = service
        self.resolver = resolver or RuleBasedTextResolver(known_terms=set(service.entries) | {
            alias for entry in service.entries.values() for alias in entry.aliases
        })
        self.gap_marker = str(service.design.get("gap_marker", "—"))
        # 借用元言語は読み取り専用で開き、要求の間だけ使い回す（docs/design.md 3.9）。
        self._sources: dict[str, LexiconService | None] = {}
        # 意味場の判定は設計にしか依らないので engine を 1 つ作って使い回す（docs/design.md 3.1-4）。
        self._fields: EtymologyEngine | None = None
        # 入力の解析結果。1 文を 2 度解析しない（LLM 解析を 1 回に保つ、docs/design.md 3.1-4）。
        self._resolved: dict[str, "ResolvedText | ValueError"] = {}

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

    # --- 欠落概念（docs/design.md 3.10、FR-12） -----------------------------

    def _field_of(self, gloss: list[str] | None) -> str:
        """未解決語の意味場（docs/design.md 3.1 手順 4）。作者指定が無いので組み込み表で決める。"""
        if self._fields is None:
            self._fields = service_engine(self.service)
        return self._fields.field_for(gloss or [])

    def _loan_term(self, headword: str, source_language: str) -> str:
        """外来語の見出し語。`absent` エントリを残したまま外来語だけを別見出しで持つ（3.10）。"""
        return f"{headword}（{source_language or '借用'}）"

    def _source_service(self, language_id: str) -> LexiconService | None:
        """借用元言語のサービス（同じ辞書ルート、書き込まない）。開けなければ None。"""
        if language_id not in self._sources:
            service: LexiconService | None = None
            if language_id and language_id != self.service.language_id:
                try:
                    store = LanguageStore(self.service.store.root, language_id)
                    service = LexiconService(store, persist=False) if store.exists() else None
                except ValueError:
                    service = None
            self._sources[language_id] = service
        return self._sources[language_id]

    def _borrow(
        self,
        jp: str,
        headword: str,
        gap: Gap,
        *,
        introduced_in: str,
        draft: _Draft,
        dictionary_only: bool,
        dry_run: bool,
    ) -> tuple[str, str]:
        """借用元の語を自言語の音韻に適応させて置く（docs/design.md 3.9 / 3.10）。

        訳文に置く語形と、置けなかった理由を返す。借用元に語が無いときは借用元で語を
        作らず、理由だけを返して辞書には何も書かない（docs/design.md 7 の部分更新の禁止）。
        """
        source_language = str(gap.source_language or "")
        loan_term = self._loan_term(headword, source_language)
        found = self.service.find(loan_term)
        if found is not None and found[1].conlang:
            draft.used.append(found[0])  # 2 度目以降は登録済みの外来語をそのまま使う
            return found[1].conlang, ""

        source = self._source_service(source_language)
        if source is None:
            return "", f"borrow source language is not available: {source_language}"
        source_form = ""
        for term in [headword, jp, *gap.expression]:
            resolution = source.resolve(term)
            if resolution.kind in ("word", "parent") and resolution.form:
                source_form = resolution.form
                break
        if not source_form:
            return "", f"{source_language} has no word for {headword}"

        absent = self.service.entries.get(headword)
        gloss = list(absent.gloss) if absent is not None else []
        field_name = (absent.field if absent is not None else "") or self._field_of(gloss)
        candidate = service_engine(self.service).borrow(
            source_form, source_language=source_language, source_design=source.design
        )
        if dictionary_only or dry_run:
            if dry_run:
                draft.added.append({"term": loan_term, "conlang": candidate.form, "status": "provisional",
                                    "origin": "loan", "field": field_name, "root": candidate.root})
            else:
                draft.unresolved.append(loan_term)
            return candidate.form, ""

        entry = self.service.register(loan_term, gloss, candidate.form, field=field_name, origin="loan",
                                      status="provisional", introduced_in=introduced_in, note=candidate.note)
        # 語形を指定する登録経路は語源を持たないので、借用の語源をここで入れて同じ書き込みに載せる。
        entry.etymology = candidate.etymology()
        self.service.touch()
        self._added(loan_term, entry, draft.added)
        draft.used.append(loan_term)
        draft.completed = True
        return entry.conlang or "", ""

    def _resolve_text(self, text: str) -> ResolvedText:
        """入力の解析結果。同じ文は解析し直さない（LLM 解析は 1 文 1 回、docs/design.md 3.1-4）。"""
        if text not in self._resolved:
            try:
                self._resolved[text] = self.resolver.resolve(text)
            except ValueError as exc:
                self._resolved[text] = exc
        cached = self._resolved[text]
        if isinstance(cached, ValueError):
            raise cached
        return cached

    def _forbidden_gaps(self, sentences: list[str]) -> list[dict[str, Any]]:
        """要求に `forbid` の欠落が含まれるか先に調べる（docs/design.md 3.10 / 7）。

        辞書には触れない。ここで見つけてから翻訳を始めることで、禁止概念を含む要求は
        登録も履歴保存も行わずにエラーで返せる。
        """
        found: dict[str, dict[str, Any]] = {}
        for text in sentences:
            try:
                resolved = self._resolve_text(text)
            except ValueError:
                continue  # 入力自体の誤りは翻訳本体が同じ例外で返す
            glosses = {str(item.get("jp", "")): item.get("gloss") for item in resolved.required_terms}
            for jp in resolved.ordered_terms:
                res = self.service.resolve(jp)
                if res.kind == "gap" and res.gap is not None:
                    term, gap, scope = res.headword or jp, res.gap, "term"
                elif res.kind == "unresolved":
                    field_name = self._field_of(glosses.get(jp))
                    gap = self.service.field_gap(field_name) if field_name else None
                    term, scope = jp, "field"
                    if gap is None:
                        continue
                else:
                    continue
                if gap.strategy == "forbid":
                    found.setdefault(term, {"term": term, "strategy": "forbid",
                                            "rendered": self.gap_marker, "scope": scope})
        return list(found.values())

    def _apply_gap(
        self,
        jp: str,
        headword: str,
        gap: Gap,
        *,
        scope: str,
        field_name: str,
        introduced_in: str,
        draft: _Draft,
        dictionary_only: bool,
        dry_run: bool,
    ) -> None:
        """欠落概念を方針どおりに処理し、訳語と `gaps` を積む（docs/design.md 3.10）。

        `scope` は `term`（`absent` エントリ）か `field`（設計の `absent_fields`）。
        いずれも補完はしない。
        """
        reason = ""
        if gap.strategy == "circumlocution":
            pieces: list[str] = []
            for part in gap.expression:
                sub = self.service.resolve(part)
                if sub.kind in ("word", "passthrough"):
                    pieces.append(sub.form or part)
                    draft.used.append(sub.headword or part)
                    if sub.kind == "passthrough":
                        draft.passthrough.append(sub.form or part)
                elif dictionary_only or dry_run:
                    if sub.kind == "parent":
                        pieces.append(sub.form or "")
                    else:
                        draft.unresolved.append(part)
                        pieces.append(f"[{part}]")
                else:
                    pieces.append(self._complete(part, None, introduced_in, draft.added))
                    draft.completed = True
            rendered = " ".join(pieces)
            draft.tokens.extend(pieces)
        elif gap.strategy == "borrow":
            form, reason = self._borrow(jp, headword, gap, introduced_in=introduced_in, draft=draft,
                                        dictionary_only=dictionary_only, dry_run=dry_run)
            rendered = form or self.gap_marker
            draft.tokens.append(rendered)
        elif gap.strategy in ("untranslatable", "forbid"):
            rendered = self.gap_marker
            draft.tokens.append(rendered)
        else:
            raise ValueError(f"{jp}: unknown gap strategy: {gap.strategy}")

        draft.used.append(headword)
        record: dict[str, Any] = {"term": headword, "strategy": gap.strategy, "rendered": rendered, "scope": scope}
        if scope == "field":
            record["field"] = field_name
        if gap.source_language:
            record["source_language"] = gap.source_language
        if gap.note:
            record["note"] = gap.note
        if reason:
            record["reason"] = reason
        draft.gaps.append(record)

    def translate_sentence(
        self,
        text: str,
        *,
        dictionary_only: bool = False,
        introduced_in: str = "",
        dry_run: bool = False,
    ) -> SentenceResult:
        resolved = self._resolve_text(text)
        glosses = {str(item.get("jp", "")): item.get("gloss") for item in resolved.required_terms}
        draft = _Draft()

        for jp in resolved.ordered_terms:
            res = self.service.resolve(jp)
            if res.kind == "passthrough":
                draft.tokens.append(jp)
                draft.used.append(res.headword or jp)
                draft.passthrough.append(jp)
            elif res.kind == "word":
                draft.tokens.append(res.form or "")
                draft.used.append(res.headword or jp)
            elif res.kind == "parent":
                if dry_run:
                    draft.tokens.append(res.form or "")
                else:
                    entry = self.service.register_inherited(jp, res.form or "", res.parent_form or "", introduced_in)
                    self._added(jp, entry, draft.added)
                    draft.tokens.append(entry.conlang or "")
                draft.used.append(jp)
                draft.completed = True
            elif res.kind == "gap":
                assert res.gap is not None
                self._apply_gap(jp, res.headword or jp, res.gap, scope="term", field_name="",
                                introduced_in=introduced_in, draft=draft,
                                dictionary_only=dictionary_only, dry_run=dry_run)
            else:
                # 手順 4 の末尾: 意味場が `absent_fields` に当たる語は補完せず欠落として扱う
                field_name = self._field_of(glosses.get(jp))
                field_gap = self.service.field_gap(field_name) if field_name else None
                if field_gap is not None:
                    self._apply_gap(jp, jp, field_gap, scope="field", field_name=field_name,
                                    introduced_in=introduced_in, draft=draft,
                                    dictionary_only=dictionary_only, dry_run=dry_run)
                elif dictionary_only or dry_run:
                    draft.unresolved.append(jp)
                    draft.tokens.append(f"[{jp}]")
                else:
                    draft.tokens.append(self._complete(jp, glosses.get(jp), introduced_in, draft.added))
                    draft.used.append(jp)
                    draft.completed = True

        for marker in self.service.generator.markers(resolved.semantics):
            draft.tokens.append(marker)

        translation = " ".join(t for t in draft.tokens if t)
        mode_used = "dictionary" if not draft.completed and not draft.unresolved else "rule"
        return SentenceResult(
            source_text=text,
            translation=translation,
            phonetic=to_phonetic(translation, self.service.design, gap_marker=self.gap_marker,
                                 passthrough=draft.passthrough),
            semantics=resolved.semantics,
            used_terms=list(dict.fromkeys(draft.used)),
            added_terms=draft.added,
            gaps=draft.gaps,
            unresolved=list(dict.fromkeys(draft.unresolved)),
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
        natural_translation: str = "",
        context_note: str = "",
    ) -> dict[str, Any]:
        if not sentences:
            raise ValueError("at least one sentence is required")

        if not dry_run:
            # 禁止概念は翻訳を始める前に返す（docs/design.md 7: 登録も履歴保存も行わない）
            forbidden = self._forbidden_gaps(sentences)
            if forbidden:
                raise GapForbiddenError(forbidden)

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
                    natural_translation=natural_translation,
                    context_note=context_note,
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
