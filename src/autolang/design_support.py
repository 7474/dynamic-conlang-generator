"""設計支援の OpenAI 互換経路とルールベース fallback（docs/design.md 3.4、FR-06）。

Skills 実行時は Claude が判断を担うので、ここは CLI 単体・CI 用の経路。LLM を 1 回だけ
呼び、失敗・未設定・応答不正のいずれでも決定的な fallback に落ちる（NFR-01 / NFR-02）。
fallback は `EtymologyEngine`・組み込み表・テンプレートだけで作り、乱数と時刻を使わない。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable
from urllib import request

from .ai_client import OpenAICompatibleConfig
from .dcg import DEFAULT_ONSETS, edit_distance
from .design import default_design, field_for_gloss, normalize_design
from .etymology import EtymologyEngine
from .jsonutil import extract_json
from .speech import syllabify

if TYPE_CHECKING:  # 循環 import を避ける（lexicon.py はこのモジュールを使わない）
    from .lexicon import LexiconService

#: 派生規則の子音交替表（docs/design.md 2.1 の `derivation.phonology_map`）。
DERIVATION_CONSONANT_SHIFT: dict[str, str] = {
    "p": "f",
    "b": "v",
    "t": "th",
    "d": "t",
    "k": "kh",
    "g": "k",
    "f": "h",
    "v": "w",
    "s": "z",
    "z": "s",
    "m": "n",
    "n": "m",
    "l": "r",
    "r": "l",
    "w": "v",
}
#: 派生接辞の母音ずらし（`in` → `en` など、docs/design.md 2.1 の `suffix_map`）。
DERIVATION_VOWEL_SHIFT: dict[str, str] = {"a": "o", "e": "a", "i": "e", "o": "u", "u": "i", "y": "i"}
#: 1 回の提案で出す音韻対応の上限（読める量に抑える）。
MAX_DERIVATION_PAIRS = 4
#: 見直しで「長い」と判断する音節数の既定（docs/design.md 3.4-7）。
DEFAULT_MAX_SYLLABLES = 3

#: 欠落候補の組み込み表（docs/design.md 3.4-8、FR-12）。LLM 不使用時のみ使う。
BUILTIN_GAP_CANDIDATES: tuple[dict[str, Any], ...] = (
    {"term": "電話", "gloss": ["telephone"], "field": "speech", "strategy": "circumlocution",
     "note": "遠くへ声を運ぶ道具が無い"},
    {"term": "写真", "gloss": ["photograph"], "field": "speech", "strategy": "circumlocution",
     "note": "像を写し取る術が無い"},
    {"term": "時計", "gloss": ["clock"], "field": "nature", "strategy": "circumlocution",
     "note": "時を刻む器具が無く、日の位置で測る"},
    {"term": "機械", "gloss": ["machine"], "field": "war", "strategy": "untranslatable",
     "note": "自ら動く道具の概念が無い"},
    {"term": "銀行", "gloss": ["bank"], "field": "person", "strategy": "borrow",
     "note": "貨幣を預ける制度が外から入る"},
    {"term": "汽車", "gloss": ["train"], "field": "war", "strategy": "borrow",
     "note": "鉄の獣として外から入る"},
)

#: 迂言案の組み込みテンプレート（グロス → 言い換えの語列、docs/design.md 3.4-8）。
BUILTIN_CIRCUMLOCUTIONS: dict[str, tuple[str, ...]] = {
    "telephone": ("speak", "far"),
    "photograph": ("light", "picture"),
    "clock": ("sun", "count"),
    "machine": ("iron", "servant"),
    "bank": ("money", "house"),
    "train": ("iron", "horse"),
    "book": ("word", "skin"),
    "map": ("earth", "picture"),
}

#: プレビューでグロス指定が無いときのサンプル（意味場を一巡する、docs/design.md 3.4-3）。
PREVIEW_FALLBACK_GLOSSES = ("wolf", "forest", "man", "god", "word", "sword")


@dataclass
class DesignSupportResult:
    mode_used: str
    payload: dict[str, Any]


# --- 決定的な補助関数 ------------------------------------------------------


def _texts(values: Any) -> list[str]:
    if isinstance(values, str):
        values = [values]
    return [str(item).strip() for item in (values or []) if str(item).strip()]


def _shift_first_vowel(text: str) -> str:
    """最初の母音字を `DERIVATION_VOWEL_SHIFT` で 1 つずらす。"""
    for index, ch in enumerate(text):
        replacement = DERIVATION_VOWEL_SHIFT.get(ch.lower())
        if replacement:
            return text[:index] + replacement + text[index + 1 :]
    return text


def _consonant_alternations(onsets: Iterable[str], limit: int = MAX_DERIVATION_PAIRS) -> list[list[str]]:
    """親の頭子音から有声/無声・調音位置の交替を作る（docs/design.md 3.7）。

    連鎖（`m`→`n` の後に `n`→… ）を避けるため、既に出力側になった音は入力側にしない。
    """
    pairs: list[list[str]] = []
    sources: set[str] = set()
    targets: set[str] = set()
    for item in onsets:
        if len(pairs) >= max(0, limit):
            break
        source = str(item).strip().lower()
        target = DERIVATION_CONSONANT_SHIFT.get(source, "")
        if not source or not target or source == target:
            continue
        if source in targets or target in sources or source in sources:
            continue
        pairs.append([source, target])
        sources.add(source)
        targets.add(target)
    return pairs


def _shift_suffixes(suffixes: dict[str, Any]) -> dict[str, str]:
    """派生接辞を機械的にずらす（`in` → `en`）。同じ行き先が重なる分は落とす。"""
    out: dict[str, str] = {}
    used: set[str] = set()
    for key in sorted(str(k) for k in (suffixes or {})):
        old = str(suffixes[key]).strip()
        new = _shift_first_vowel(old)
        if not old or new == old or old in out or new in used:
            continue
        out[old] = new
        used.add(new)
    return out


def _normalize_derivation(payload: dict[str, Any]) -> dict[str, Any]:
    """docs/design.md 2.1 の `derivation` 形に整える。"""
    raw_map = payload.get("phonology_map")
    pairs: list[list[str]] = []
    if isinstance(raw_map, list):
        for item in raw_map:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append([str(item[0]), str(item[1])])
    raw_suffix = payload.get("suffix_map")
    suffix_map = (
        {str(k): str(v) for k, v in raw_suffix.items()} if isinstance(raw_suffix, dict) else {}
    )
    return {"phonology_map": pairs, "suffix_map": suffix_map}


def _normalize_suggestions(raw: Any) -> list[dict[str, str]]:
    """見直し提案を `{term, current, suggested, reason}` に整える（FR-06）。"""
    out: list[dict[str, str]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        term = str(item.get("term", "")).strip()
        if not term:
            continue
        out.append(
            {
                "term": term,
                "current": str(item.get("current", "") or ""),
                "suggested": str(item.get("suggested", "") or ""),
                "reason": str(item.get("reason", "") or ""),
            }
        )
    return out


def _design(design: dict[str, Any] | None) -> dict[str, Any]:
    """設計を正規化する。省略・不正なら既定設計（fallback を止めない）。"""
    if not isinstance(design, dict):
        return default_design()
    try:
        return normalize_design(design)
    except ValueError:
        merged = default_design()
        merged.update({k: v for k, v in design.items() if k in merged})
        return merged


def _preview_glosses(design: dict[str, Any], glosses: Iterable[str], count: int) -> list[str]:
    """プレビューに使うグロス列。指定が足りなければ意味場の代表語で埋める。"""
    items = _texts(glosses)
    if len(items) >= count:
        return items[:count]
    known = [str(spec.get("glosses", [""])[0]) for _, spec in sorted((design.get("semantic_fields") or {}).items())
             if isinstance(spec, dict) and spec.get("glosses")]
    for gloss in list(known) + list(PREVIEW_FALLBACK_GLOSSES):
        if len(items) >= count:
            break
        if gloss and gloss not in items:
            items.append(gloss)
    return items[:count]


# --- 設計を保存しない処理 --------------------------------------------------


def preview(design: dict[str, Any] | None, glosses: Iterable[str] = (), n: int = 3) -> list[dict[str, Any]]:
    """設計を保存せずサンプル語を返す（docs/design.md 3.4-3、FR-06、UC-01）。

    `EtymologyEngine` を辞書に触れずに使う。`reserved_forms` と同形にはならず、
    同じ設計・同じグロスなら常に同じ結果になる（NFR-02）。
    """
    normalized = _design(design)
    count = max(0, int(n))
    if count == 0:
        return []
    engine = EtymologyEngine(normalized, {}, ())
    out: list[dict[str, Any]] = []
    for gloss in _preview_glosses(normalized, glosses, count):
        field = engine.field_for(gloss)
        candidates = engine.propose([gloss], field=field, n=1, methods=("root", "stem"))
        candidate = candidates[0] if candidates else engine.new_stem(gloss, field)
        out.append(
            {
                "gloss": gloss,
                "field": candidate.field_name or field,
                "form": candidate.form,
                "note": candidate.note or engine.explain(candidate.form, candidate.steps, [gloss]),
            }
        )
        # 次のサンプルが同形にならないよう、また同じ意味場は語族を共有するよう積む
        engine.taken.add(candidate.form.lower())
        engine.blocked.add(candidate.form.lower())
        engine.roots.update(candidate.new_roots)
    return out


def apply_review(
    service: "LexiconService",
    suggestions: Iterable[dict[str, Any]],
    dry_run: bool = False,
) -> dict[str, Any]:
    """見直し提案のうち採用分を辞書へ適用する（docs/design.md 3.4-7、FR-06）。

    `locked` の語は対象外で理由付きで `skipped` に積む。採用分は `service.revise` で
    書き、旧形は別名に残る。`dry_run` では 1 件も書かない。
    """
    applied: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    def skip(term: str, current: str, suggested: str, reason: str) -> None:
        skipped.append({"term": term, "current": current, "suggested": suggested, "reason": reason})

    for item in suggestions or []:
        if not isinstance(item, dict):
            continue
        term = str(item.get("term", "")).strip()
        suggested = str(item.get("suggested", "") or "").strip()
        if not term:
            skip(term, "", suggested, "見出し語が空")
            continue
        found = service.find(term)
        if found is None:
            skip(term, "", suggested, "辞書に無い見出し語")
            continue
        headword, entry = found
        current = entry.conlang or ""
        if entry.locked:
            skip(headword, current, suggested, "locked のため対象外")
            continue
        if entry.status == "absent":
            skip(headword, current, suggested, "欠落概念のため対象外")
            continue
        if not suggested or suggested == current:
            skip(headword, current, suggested, "変更なし")
            continue
        if suggested.lower() in (service.taken_forms() - {current.lower()}):
            skip(headword, current, suggested, f"架空語形が既に使われている: {suggested}")
            continue
        if dry_run:
            applied.append({"term": headword, "current": current, "suggested": suggested, "aliases": list(entry.aliases)})
            continue
        try:
            updated = service.revise(headword, suggested)
        except ValueError as exc:
            skip(headword, current, suggested, str(exc))
            continue
        applied.append(
            {"term": headword, "current": current, "suggested": suggested, "aliases": list(updated.aliases)}
        )

    return {"applied": applied, "skipped": skipped, "dry_run": bool(dry_run)}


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

    # --- 派生規則 ----------------------------------------------------------

    def propose_derivation(
        self, parent_design: dict[str, Any] | None, settings: dict[str, Any] | None = None
    ) -> DesignSupportResult:
        """派生言語の派生規則を提案する（docs/design.md 3.4-6、2.1 の `derivation` 形）。

        fallback は親の `syllable.onsets` からの子音交替と、`derivational_suffixes` の
        母音ずらしだけで作る決定的なルールベース。
        """
        options = dict(settings or {})
        ai_result = self._call_ai(
            "propose_derivation",
            {"parent_design": parent_design or {}, "settings": options},
        )
        if ai_result is not None and ("phonology_map" in ai_result or "suffix_map" in ai_result):
            return DesignSupportResult(mode_used="ai", payload=_normalize_derivation(ai_result))

        design = parent_design if isinstance(parent_design, dict) else {}
        syllable = design.get("syllable") if isinstance(design.get("syllable"), dict) else {}
        onsets = _texts((syllable or {}).get("onsets")) or list(DEFAULT_ONSETS)
        limit = int(options.get("max_pairs", MAX_DERIVATION_PAIRS) or MAX_DERIVATION_PAIRS)
        payload = {
            "phonology_map": _consonant_alternations(onsets, limit),
            "suffix_map": _shift_suffixes(design.get("derivational_suffixes") or {}),
        }
        if isinstance(options.get("phonology_map"), list) or isinstance(options.get("suffix_map"), dict):
            override = _normalize_derivation(options)  # 作者の明示指定が最優先
            payload["phonology_map"] = override["phonology_map"] or payload["phonology_map"]
            payload["suffix_map"] = override["suffix_map"] or payload["suffix_map"]
        return DesignSupportResult(mode_used="fallback", payload=payload)

    # --- 語彙の見直し ------------------------------------------------------

    def propose_review(
        self, entries: list[dict[str, Any]], request: dict[str, Any] | None = None
    ) -> DesignSupportResult:
        """見直し提案 `{term, current, suggested, reason}` を返す（docs/design.md 3.4-7）。

        fallback は「語族外の語と編集距離 1」「音節数が既定より長い」の 2 基準だけで
        判断し、案が作れない語は挙げない。`locked` と欠落概念は最初から外す。
        """
        options = dict(request or {})
        items = [item for item in (entries or []) if isinstance(item, dict)]
        if self.use_llm:
            ai_result = self.review_lexicon(items, options)
            if ai_result.mode_used == "ai":
                return DesignSupportResult(
                    mode_used="ai",
                    payload={"suggestions": _normalize_suggestions(ai_result.payload.get("suggestions"))},
                )

        design = _design(options.get("design") if isinstance(options.get("design"), dict) else None)
        max_syllables = int(options.get("max_syllables", DEFAULT_MAX_SYLLABLES) or DEFAULT_MAX_SYLLABLES)
        suffixes = sorted({str(v).strip() for v in (design.get("derivational_suffixes") or {}).values() if str(v).strip()})

        taken = {str(item.get("conlang") or "").lower() for item in items if item.get("conlang")}
        taken |= {str(form).lower() for form in _texts(design.get("reserved_forms"))}
        taken.discard("")

        suggestions: list[dict[str, str]] = []
        for item in items:
            term = str(item.get("term", "")).strip()
            form = str(item.get("conlang") or "").strip()
            if not term or not form or item.get("locked") or str(item.get("status", "")) == "absent":
                continue
            reasons: list[str] = []
            neighbour = self._near_collision(item, items)
            if neighbour:
                reasons.append(f"語族外の {neighbour[1]}（{neighbour[0]}）と編集距離 1")
            syllables = syllabify(form, design)
            too_long = len(syllables) > max_syllables
            if too_long:
                reasons.append(f"音節数 {len(syllables)} が既定の {max_syllables} を超える")
            if not reasons:
                continue

            suggested = ""
            if too_long:
                shortened = "".join(syllables[:max_syllables])
                if shortened and shortened.lower() not in taken:
                    suggested = shortened
            if not suggested:
                for suffix in suffixes:
                    candidate = form + suffix
                    if candidate.lower() not in taken:
                        suggested = candidate
                        break
            if not suggested or suggested == form:
                continue
            taken.add(suggested.lower())
            suggestions.append(
                {"term": term, "current": form, "suggested": suggested, "reason": "、".join(reasons)}
            )
        return DesignSupportResult(mode_used="fallback", payload={"suggestions": suggestions})

    @staticmethod
    def _near_collision(item: dict[str, Any], items: list[dict[str, Any]]) -> tuple[str, str] | None:
        """語族外（語根も意味場も違う）で編集距離 1 の既存語を 1 つ返す（docs/design.md 3.11）。"""
        form = str(item.get("conlang") or "").lower()
        term = str(item.get("term", ""))
        root = str(item.get("root") or "")
        field = str(item.get("field") or "")
        for other in sorted(items, key=lambda x: str(x.get("term", ""))):
            other_form = str(other.get("conlang") or "")
            other_term = str(other.get("term", ""))
            if other_term == term or not other_form or other_form.lower() == form:
                continue
            if root and str(other.get("root") or "") == root:
                continue
            if field and str(other.get("field") or "") == field:
                continue
            if edit_distance(form, other_form.lower()) == 1:
                return other_term, other_form
        return None

    def apply_review(
        self, service: "LexiconService", suggestions: Iterable[dict[str, Any]], dry_run: bool = False
    ) -> dict[str, Any]:
        """`apply_review`（module 関数）と同じ。判断を挟まないのでそのまま委譲する。"""
        return apply_review(service, suggestions, dry_run)

    def preview(
        self, design: dict[str, Any] | None, glosses: Iterable[str] = (), n: int = 3
    ) -> list[dict[str, Any]]:
        """`preview`（module 関数）と同じ。設計を保存せずサンプル語を返す。"""
        return preview(design, glosses, n)

    # --- 分類・説明文・欠落・迂言（docs/design.md 3.4-8） ------------------

    def classify_field(
        self, glosses: Iterable[str], design: dict[str, Any] | None = None
    ) -> DesignSupportResult:
        """グロスの意味場分類。fallback は設計の組み込み意味場表だけで決める。"""
        items = _texts(glosses)
        spec = _design(design)
        ai_result = self._call_ai(
            "classify_field",
            {"glosses": items, "semantic_fields": sorted(spec.get("semantic_fields") or {})},
        )
        if ai_result is not None and isinstance(ai_result.get("fields"), dict):
            fields = {str(k): str(v) for k, v in ai_result["fields"].items()}
            return DesignSupportResult(mode_used="ai", payload={"fields": fields})
        return DesignSupportResult(
            mode_used="fallback",
            payload={"fields": {gloss: (field_for_gloss(spec, gloss) or "") for gloss in items}},
        )

    def etymology_note(
        self,
        form: str,
        steps: list[dict[str, Any]] | None = None,
        glosses: Iterable[str] | None = None,
        design: dict[str, Any] | None = None,
    ) -> DesignSupportResult:
        """語源説明文。fallback はテンプレート `<語形> ＜ <構成>「<意味>」`。"""
        items = _texts(glosses)
        ai_result = self._call_ai(
            "etymology_note",
            {"form": form, "steps": list(steps or []), "gloss": items},
        )
        if ai_result is not None and str(ai_result.get("note", "")).strip():
            return DesignSupportResult(mode_used="ai", payload={"note": str(ai_result["note"]).strip()})
        engine = EtymologyEngine(_design(design), {}, ())
        return DesignSupportResult(
            mode_used="fallback",
            payload={"note": engine.explain(str(form), list(steps or []), items or None)},
        )

    def gap_candidates(
        self, settings: dict[str, Any] | None = None, design: dict[str, Any] | None = None
    ) -> DesignSupportResult:
        """存在しない概念の候補（FR-12）。採用は作者の操作に限る（ここでは登録しない）。"""
        options = dict(settings or {})
        ai_result = self._call_ai("gap_candidates", {"settings": options})
        if ai_result is not None and isinstance(ai_result.get("candidates"), list):
            return DesignSupportResult(mode_used="ai", payload={"candidates": list(ai_result["candidates"])})

        spec = _design(design)
        known = set(spec.get("semantic_fields") or {})
        limit = int(options.get("limit", len(BUILTIN_GAP_CANDIDATES)) or len(BUILTIN_GAP_CANDIDATES))
        candidates = []
        for item in BUILTIN_GAP_CANDIDATES:
            if len(candidates) >= limit:
                break
            entry = dict(item)
            entry["gloss"] = list(item["gloss"])
            entry["field"] = item["field"] if item["field"] in known else ""
            candidates.append(entry)
        return DesignSupportResult(mode_used="fallback", payload={"candidates": candidates})

    def circumlocution_candidates(
        self,
        term: str,
        gloss: Iterable[str] | None = None,
        entries: dict[str, str] | None = None,
        design: dict[str, Any] | None = None,
    ) -> DesignSupportResult:
        """迂言案（欠落概念の言い換え、FR-12）。fallback は組み込み表とテンプレート。

        `entries` は グロス → 既存の架空語形。渡されたものは語形に、無いものはグロスのまま返す。
        """
        headword = str(term or "").strip()
        items = _texts(gloss)
        ai_result = self._call_ai(
            "circumlocution_candidates",
            {"term": headword, "gloss": items},
        )
        if ai_result is not None and isinstance(ai_result.get("candidates"), list):
            return DesignSupportResult(
                mode_used="ai", payload={"term": headword, "candidates": list(ai_result["candidates"])}
            )

        lookup = {str(k).strip().lower(): str(v) for k, v in (entries or {}).items() if str(v).strip()}
        parts: list[str] = []
        for key in items + [headword]:
            found = BUILTIN_CIRCUMLOCUTIONS.get(key.lower())
            if found is None:
                found = next(
                    (
                        value
                        for item in BUILTIN_GAP_CANDIDATES
                        if item["term"] == key
                        for value in (BUILTIN_CIRCUMLOCUTIONS.get(str(item["gloss"][0]).lower()),)
                        if value
                    ),
                    None,
                )
            if found:
                parts = list(found)
                break
        if not parts:
            parts = items[:2] if len(items) > 1 else (items or [headword])
        forms = [lookup.get(part.lower(), part) for part in parts]
        note = f"{headword} ＜ {' '.join(forms)}「{' '.join(items) or headword}」"
        return DesignSupportResult(
            mode_used="fallback",
            payload={"term": headword, "candidates": [{"parts": forms, "gloss": parts, "note": note}]},
        )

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
