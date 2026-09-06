"""語根・語族・命名・摩耗・借用の決定的実装（docs/design.md 3.3 / 3.8 / 3.9、FR-11）。

辞書には書き込まない。候補（``Candidate``）と語根案を返すだけで、保存は呼び出し側
（lexicon.py）が語の登録と同じコミットで行う（docs/design.md 7）。

選択が要る箇所は全て ``hashlib.sha256`` のダイジェストから決める。重み付き選択は
「キーでソートした列を重み分だけ展開し、ダイジェストのバイトで添字を取る」方式で、
``random``・時刻・辞書の反復順に依存しない（NFR-02）。
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
import hashlib
import re
from typing import TYPE_CHECKING, Any, Iterable, Sequence

from .dcg import DEFAULT_CODAS, DEFAULT_NUCLEI, DEFAULT_ONSETS, RuleSet, WordGenerator, edit_distance
from .design import field_for_gloss
from .model import ETYMOLOGY_OPS, Entry, Root, now_iso

if TYPE_CHECKING:  # 循環 import を避ける（lexicon.py がこのモジュールを使う）
    from .lexicon import LexiconService

FALLBACK_VOWELS = "aeiouy"
NAME_KINDS = ("place", "person", "family", "title")
WEAR_STEPS = ("drop_unstressed_vowel", "assimilate_cluster", "drop_final_coda")
MAX_ATTEMPTS = 64

# 3.3-3 の「グロスに合う順」を LLM 不使用で決めるための組み込み同義語表。
# キーは意味場の分類接辞（design.md 2.5 の semantic_fields[].affixes）。
AFFIX_GLOSS_HINTS: dict[str, tuple[str, ...]] = {
    "large": ("wolf", "bear", "horse", "dragon", "giant", "great", "big", "large", "king"),
    "small": ("dog", "cat", "bird", "fish", "mouse", "little", "small"),
    "tame": ("dog", "horse", "cow", "sheep", "cat", "friend"),
    "wild": ("wolf", "fox", "bear", "beast", "boar", "wild"),
    "place": ("forest", "mountain", "river", "village", "town", "temple", "land", "field", "place"),
    "person": ("knight", "king", "queen", "priest", "man", "woman", "friend", "lord", "people"),
    "tool": ("sword", "shield", "spear", "axe", "bow", "hammer", "tool"),
    "act": ("battle", "war", "prayer", "song", "speak", "say", "see", "fight", "work"),
    "thing": ("word", "stone", "gift", "thing"),
    "female": ("woman", "queen", "mother", "girl", "sister"),
    "male": ("man", "king", "father", "boy", "brother"),
    "young": ("child", "boy", "girl", "cub", "young"),
    "elder": ("elder", "old", "chief", "ancestor"),
    "great": ("mountain", "sky", "sun", "sea", "great", "god"),
    "little": ("stone", "bird", "little", "child"),
}

# 3.9-2 の距離表。調音位置と調音方法を尺度に置き、差の絶対値を距離とする。
PLACE_SCALE: dict[str, int] = {"labial": 0, "alveolar": 1, "palatal": 2, "velar": 3, "glottal": 4}
MANNER_SCALE: dict[str, int] = {"stop": 0, "affricate": 1, "fricative": 2, "nasal": 3, "liquid": 4, "approximant": 5}
VOWEL_SCALE: dict[str, tuple[int, int]] = {  # (前後, 開口度)
    "i": (0, 0), "y": (0, 0), "e": (0, 1), "a": (1, 2), "o": (2, 1), "u": (2, 0),
}
PHONEME_PLACE: dict[str, str] = {
    "p": "labial", "b": "labial", "m": "labial", "f": "labial", "v": "labial", "w": "labial",
    "t": "alveolar", "d": "alveolar", "n": "alveolar", "s": "alveolar", "z": "alveolar",
    "r": "alveolar", "l": "alveolar", "ts": "alveolar", "th": "alveolar",
    "sh": "palatal", "ch": "palatal", "j": "palatal", "ny": "palatal",
    "k": "velar", "g": "velar", "ng": "velar", "x": "velar", "q": "velar",
    "h": "glottal",
}
PHONEME_MANNER: dict[str, str] = {
    "p": "stop", "b": "stop", "t": "stop", "d": "stop", "k": "stop", "g": "stop", "q": "stop",
    "f": "fricative", "v": "fricative", "s": "fricative", "z": "fricative", "sh": "fricative",
    "h": "fricative", "x": "fricative", "th": "fricative",
    "ts": "affricate", "ch": "affricate", "j": "affricate",
    "m": "nasal", "n": "nasal", "ng": "nasal", "ny": "nasal",
    "r": "liquid", "l": "liquid",
    "w": "approximant",
}
VOICED_PHONEMES = frozenset("bdgvzjmnrlwy") | {"ng", "ny"}


def _digest(*parts: Any) -> bytes:
    """入力から決定的なシードを作る（NFR-02）。"""
    key = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(("dcg:" + key).encode("utf-8")).digest()


def _byte(digest: bytes, index: int) -> int:
    return digest[index % len(digest)]


def _weighted_choice(weights: Any, fallback: Sequence[str], digest: bytes, index: int) -> str:
    """重み表から 1 つ選ぶ。キーでソートした列を重み分だけ展開して添字を取る。"""
    pool: list[str] = []
    if isinstance(weights, dict):
        normalized = {str(key): value for key, value in weights.items()}
        for key in sorted(normalized):
            try:
                weight = int(normalized[key])
            except (TypeError, ValueError):
                weight = 0
            pool.extend([key] * max(0, weight))
    if not pool:
        pool = [str(item) for item in fallback]
    if not pool:
        return ""
    return pool[_byte(digest, index) % len(pool)]


def _step(op: str, form: str, meaning: str = "", detail: str = "") -> dict[str, Any]:
    """`etymology.steps` の 1 段階（docs/design.md 2.2）。op は model.ETYMOLOGY_OPS のいずれか。"""
    if op not in ETYMOLOGY_OPS:
        raise ValueError(f"etymology step op must be one of {ETYMOLOGY_OPS}")
    out: dict[str, Any] = {"op": op, "form": form}
    if meaning:
        out["meaning"] = meaning
    if detail:
        out["detail"] = detail
    return out


def _phoneme_distance(a: str, b: str) -> int:
    """調音位置・方法の距離表による音の隔たり（docs/design.md 3.9-2）。"""
    if a == b:
        return 0
    if a in VOWEL_SCALE and b in VOWEL_SCALE:
        ax, ay = VOWEL_SCALE[a]
        bx, by = VOWEL_SCALE[b]
        return abs(ax - bx) + abs(ay - by)
    if (a in VOWEL_SCALE) != (b in VOWEL_SCALE):
        return 99
    place_a = PLACE_SCALE.get(PHONEME_PLACE.get(a, ""), 9)
    place_b = PLACE_SCALE.get(PHONEME_PLACE.get(b, ""), 9)
    manner_a = MANNER_SCALE.get(PHONEME_MANNER.get(a, ""), 9)
    manner_b = MANNER_SCALE.get(PHONEME_MANNER.get(b, ""), 9)
    voicing = 0 if (a in VOICED_PHONEMES) == (b in VOICED_PHONEMES) else 1
    return abs(place_a - place_b) * 2 + abs(manner_a - manner_b) + voicing


@dataclass
class Candidate:
    """語の候補 1 つ。採用は呼び出し側が決める（docs/design.md 3.3-8）。"""

    form: str
    method: str
    steps: list[dict[str, Any]] = dc_field(default_factory=list)
    root: str | None = None
    loan_from: str | None = None
    note: str = ""
    warnings: list[str] = dc_field(default_factory=list)
    new_roots: dict[str, Root] = dc_field(default_factory=dict)
    field_name: str = ""

    def etymology(self) -> dict[str, Any]:
        """エントリに書く `etymology`（docs/design.md 2.2）。"""
        return {"root": self.root, "steps": [dict(step) for step in self.steps], "loan_from": self.loan_from}

    def to_dict(self) -> dict[str, Any]:
        """CLI の候補要素（`{form, method, etymology, note, warnings}`）。"""
        return {
            "form": self.form,
            "method": self.method,
            "etymology": self.etymology(),
            "note": self.note,
            "warnings": list(self.warnings),
        }


class EtymologyEngine:
    """語根・語族・命名・摩耗・借用の決定的な計算（docs/design.md 3.3 / 3.8 / 3.9）。"""

    def __init__(
        self,
        design: dict[str, Any],
        roots: dict[str, Root],
        taken: Iterable[str] = (),
        lookup: dict[str, str] | None = None,
    ) -> None:
        self.design = dict(design or {})
        self.roots: dict[str, Root] = dict(roots or {})
        self.rules = RuleSet.from_design(self.design)
        self.generator = WordGenerator(self.rules)
        self.lookup: dict[str, str] = {str(k).strip().lower(): str(v) for k, v in (lookup or {}).items() if str(v).strip()}
        # 語族外の編集距離1 警告に使う既存エントリ。service_engine が入れる（無くても動く）。
        self.entries: dict[str, "Entry"] = {}

        self.taken: set[str] = {str(form).lower() for form in taken if str(form).strip()}
        self.reserved: set[str] = {str(form).lower() for form in self.design.get("reserved_forms") or [] if str(form).strip()}
        self.blocked: set[str] = self.taken | self.reserved

        syllable = self.design.get("syllable") or {}
        self.onsets = [str(x) for x in (syllable.get("onsets") or [])] or list(DEFAULT_ONSETS)
        self.nuclei = [str(x) for x in (syllable.get("nuclei") or [])] or list(DEFAULT_NUCLEI)
        codas = syllable.get("codas")
        self.codas = [str(x) for x in codas] if isinstance(codas, list) and codas else list(DEFAULT_CODAS)
        self._vowel_chars = {ch for item in self.nuclei for ch in item.lower() if ch.isalpha()}
        self._consonant_chars = {
            ch for item in list(self.onsets) + list(self.codas) for ch in item.lower() if ch.isalpha()
        } - self._vowel_chars
        self.design_version = int(self.design.get("version", 1) or 1)

    # --- 音の判定 ----------------------------------------------------------

    def is_vowel(self, ch: str) -> bool:
        """母音か。判定は `syllable.nuclei` / `onsets` / `codas` に依る（判定不能なら組み込み表）。"""
        if not ch or not ch.isalpha():
            return False
        lower = ch.lower()
        if lower in self._vowel_chars:
            return True
        if lower in self._consonant_chars:
            return False
        return lower in FALLBACK_VOWELS

    def is_consonant(self, ch: str) -> bool:
        """子音か（アルファベットで母音でないもの）。"""
        return bool(ch) and ch.isalpha() and not self.is_vowel(ch)

    def inventory(self) -> list[str]:
        """自言語の音素目録（`syllable.onsets` + `nuclei` + `codas`、docs/design.md 3.9-2）。"""
        seen: list[str] = []
        for item in list(self.onsets) + list(self.nuclei) + list(self.codas):
            token = str(item).strip().lower()
            if token and token not in seen:
                seen.append(token)
        return sorted(seen)

    def _phonology(self, token: str) -> str:
        """`phonology_replacements` を適用し、同じ字の重なりを畳む（3.3-7）。長さの水増しはしない。"""
        out = token
        for src, dest in self.rules.phonology_replacements:
            out = out.replace(src, dest)
        compact: list[str] = []
        for ch in out:
            if not compact or compact[-1] != ch:
                compact.append(ch)
        return "".join(compact)

    def _epenthetic_vowel(self) -> str:
        """挿入に使う「最も頻度の高い母音」（音象徴の最大重み、無ければ `nuclei` の先頭）。"""
        weights: dict[str, int] = {}
        for _, spec in sorted((self.design.get("sound_symbolism") or {}).items()):
            if not isinstance(spec, dict):
                continue
            for key, value in (spec.get("nuclei") or {}).items():
                try:
                    weights[str(key)] = weights.get(str(key), 0) + int(value)
                except (TypeError, ValueError):
                    continue
        if weights:
            best = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            if best:
                return best
        for item in self.nuclei:
            if item:
                return item
        return "a"

    def _syllable(self, field: str, digest: bytes, offset: int, coda: bool = True) -> str:
        """音象徴（無ければ一様分布）に従う 1 音節（docs/design.md 3.3-4）。"""
        symbolism = (self.design.get("sound_symbolism") or {}).get(field) or {}
        if not isinstance(symbolism, dict):
            symbolism = {}
        onset = _weighted_choice(symbolism.get("onsets"), self.onsets, digest, offset)
        nucleus = _weighted_choice(symbolism.get("nuclei"), self.nuclei, digest, offset + 1)
        tail = _weighted_choice(symbolism.get("codas"), self.codas, digest, offset + 2) if coda else ""
        return f"{onset}{nucleus}{tail}"

    def _unblock(self, form: str, key: str, seed: int = 0) -> str:
        """既存語・`reserved_forms` と同形なら音節を足してずらす（2.2 の一意性）。"""
        if form.lower() not in self.blocked:
            return form
        for attempt in range(MAX_ATTEMPTS):
            digest = _digest("unblock", key, form, seed, attempt)
            candidate = self._phonology(form + self._syllable("", digest, 0))
            if candidate.lower() not in self.blocked:
                return candidate
        return f"{form}{len(self.blocked)}"

    # --- 意味場と語根 ------------------------------------------------------

    def field_for(self, gloss: str | list[str], explicit: str = "") -> str:
        """意味場を決める（docs/design.md 3.3-1）。作者指定 → 組み込み表 → 未分類。"""
        if explicit and str(explicit).strip():
            return str(explicit).strip()
        glosses = [gloss] if isinstance(gloss, str) else list(gloss or [])
        for item in glosses:
            text = str(item).strip()
            if not text:
                continue
            found = field_for_gloss(self.design, text)
            if found:
                return found
        return ""

    def roots_in(self, field: str) -> list[str]:
        """意味場の語根を生成が古い順に返す（docs/design.md 2.3）。同時刻は語形の辞書順。"""
        items = [(form, root) for form, root in self.roots.items() if (root.field or "") == (field or "")]
        items.sort(key=lambda kv: (kv[1].created_at, kv[0]))
        return [form for form, _ in items]

    def default_root(self, field: str) -> str | None:
        """派生の既定の語根（意味場で最も古いもの、docs/design.md 2.3）。"""
        found = self.roots_in(field)
        return found[0] if found else None

    def synthesize_root(self, field: str, gloss: str = "", seed: int = 0) -> tuple[str, Root]:
        """新しい語根を合成する（docs/design.md 3.3-4）。

        グロスが組み込みの種語彙にあり未使用ならその語形を語根にし、無ければ意味場の
        音象徴（未指定なら `syllable` の一様分布）で 1〜2 音節を合成する。
        """
        text = str(gloss or "").strip()
        meaning = text or field or ""
        if seed == 0 and text:
            key = re.sub(r"[^a-z]", "", text.lower())
            seeded = self.generator.seed_lexicon.get(key)
            if seeded and seeded.lower() not in self.blocked and seeded not in self.roots:
                return seeded, self._new_root(field, meaning)

        attempt = seed
        form = ""
        for _ in range(MAX_ATTEMPTS):
            digest = _digest("root", field, text, attempt)
            count = 1 + (_byte(digest, 0) % 2)
            parts = [
                self._syllable(field, digest, 1 + index * 3, coda=(index == count - 1))
                for index in range(count)
            ]
            form = self._phonology("".join(parts)) or "".join(parts)
            if form.lower() not in self.blocked and form not in self.roots:
                return form, self._new_root(field, meaning)
            attempt += 1
        return self._unblock(form, f"root:{field}:{text}", seed), self._new_root(field, meaning)

    def _new_root(self, field: str, meaning: str) -> Root:
        return Root(field=field or "", meaning=meaning, created_at=now_iso(), design_version=self.design_version)

    def _root_meaning(self, root: str, gloss: str = "") -> str:
        known = self.roots.get(root)
        if known is not None and known.meaning:
            return known.meaning
        return str(gloss or "")

    def form_for_gloss(self, gloss: str) -> str:
        """既存語形（あれば）→ グロスからの決定的生成（docs/design.md 3.3-2 の構成語解決）。"""
        text = str(gloss or "").strip()
        if not text:
            raise ValueError("gloss must be a non-empty string")
        found = self.lookup.get(text.lower())
        if found:
            return found
        return self.generator.generate_word_from_gloss(text)

    # --- 語形の生成 --------------------------------------------------------

    def _ordered_affixes(self, field: str, gloss: str) -> list[tuple[str, str]]:
        """意味場の分類接辞を「グロスに合う順」で返す（docs/design.md 3.3-3）。"""
        spec = (self.design.get("semantic_fields") or {}).get(field) or {}
        affixes = spec.get("affixes") if isinstance(spec, dict) else None
        if not isinstance(affixes, dict):
            return []
        text = str(gloss or "").strip().lower()
        words = set(re.findall(r"[a-z]+", text))
        direct: list[tuple[str, str]] = []
        hinted: list[tuple[str, str]] = []
        rest: list[tuple[str, str]] = []
        for key in sorted(str(k) for k in affixes):
            pair = (key, str(affixes[key]))
            if key.lower() in words:
                direct.append(pair)
            elif words & set(AFFIX_GLOSS_HINTS.get(key.lower(), ())):
                hinted.append(pair)
            else:
                rest.append(pair)
        return direct + hinted + rest

    def _derivations(self, root: str, gloss: str, field: str) -> list[tuple[str, str, str]]:
        """語根からの派生候補を 3.3-3 の順（接辞 → 母音交替 → 音節追加）で並べる。"""
        out: list[tuple[str, str, str]] = []
        seen: set[str] = set()

        def add(form: str, method: str, detail: str) -> None:
            if not form or form.lower() == root.lower() or form.lower() in seen:
                return
            seen.add(form.lower())
            out.append((form, method, detail))

        for key, affix in self._ordered_affixes(field, gloss):
            add(self._phonology(root + affix), "affix", f"{field or 'affix'}:{key}")
        for pair in self.design.get("ablaut") or []:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            first, second = str(pair[0]), str(pair[1])
            for src, dest in ((first, second), (second, first)):
                if src and src in root:
                    add(self._phonology(root.replace(src, dest)), "ablaut", f"ablaut:{src}>{dest}")
        for index in range(4):
            digest = _digest("derive", root, gloss, field, index)
            syllable = self._syllable(field, digest, 0)
            add(self._phonology(root + syllable), "syllable", f"syllable:{syllable}")
        return out

    def derive_from_root(self, root: str, gloss: str = "", field: str = "", seed: int = 0) -> Candidate:
        """語根から語を派生する（docs/design.md 3.3-3、FR-11）。

        分類接辞 → 母音交替 → 音象徴に従う音節追加の順に試し、既存語・`reserved_forms` と
        同形にならない最初の形を採る。`seed` は候補列の開始位置を回す（`propose --n` 用）。
        """
        root = str(root or "").strip()
        if not root:
            raise ValueError("root must be a non-empty string")
        candidates = self._derivations(root, gloss, field)
        if not candidates:
            candidates = [(self._unblock(root, f"derive:{root}", seed), "syllable", "syllable:")]
        start = seed % len(candidates)
        ordered = candidates[start:] + candidates[:start]
        chosen = next((item for item in ordered if item[0].lower() not in self.blocked), None)
        if chosen is None:
            first = ordered[0]
            chosen = (self._unblock(first[0], f"derive:{root}", seed), first[1], first[2])
        form, method, detail = chosen
        steps = [
            _step("root", root, meaning=self._root_meaning(root, gloss)),
            _step("ablaut" if method == "ablaut" else "affix", form, detail=detail),
        ]
        return Candidate(
            form=form,
            method=method,
            steps=steps,
            root=root,
            note=self.explain(form, steps, [gloss] if gloss else None),
            field_name=field,
        )

    def compound(self, parts: list[str], glosses: list[str] | None = None) -> Candidate:
        """構成語形を結合する（docs/design.md 3.3-2）。先頭語を大文字にする。"""
        forms = [str(part).strip() for part in (parts or []) if str(part).strip()]
        if not forms and glosses:
            forms = [self.form_for_gloss(gloss) for gloss in glosses]
        if not forms:
            raise ValueError("compound needs at least one part")
        separator = self.rules.compound_separator
        form = forms[0] if len(forms) == 1 else f"{forms[0].capitalize()}{separator}{separator.join(forms[1:])}"
        steps = [_step("compound", form, meaning=" ".join(glosses or []), detail=separator.join(forms))]
        candidate = Candidate(
            form=form,
            method="compound",
            steps=steps,
            note=self.explain(form, steps, glosses),
            field_name=self.field_for(glosses or []),
        )
        if form.lower() in self.blocked:
            candidate.warnings.append(f"同形の既存語または予約語形がある: {form}")
        return candidate

    def new_stem(self, gloss: str | list[str], field: str = "", seed: int = 0) -> Candidate:
        """新語根を作って語にする（docs/design.md 3.3-4）。語根の形が空いていればそれを語形にする。"""
        glosses = [gloss] if isinstance(gloss, str) else [str(g) for g in (gloss or [])]
        glosses = [g.strip() for g in glosses if str(g).strip()]
        field = self.field_for(glosses, field)
        primary = glosses[0] if glosses else ""
        root_form, root = self.synthesize_root(field, primary, seed)
        meaning = " ".join(glosses)
        if root_form.lower() not in self.blocked:
            steps = [_step("root", root_form, meaning=meaning or root.meaning)]
            candidate = Candidate(
                form=root_form,
                method="root",
                steps=steps,
                root=root_form,
                note=self.explain(root_form, steps, glosses),
                field_name=field,
            )
        else:
            candidate = self.derive_from_root(root_form, primary, field, seed)
            candidate.note = self.explain(candidate.form, candidate.steps, glosses)
            candidate.field_name = field
        candidate.new_roots[root_form] = root
        return candidate

    def from_headword(self, term: str, seed: int = 0) -> Candidate:
        """見出し語の SHA-256 から合成する（docs/design.md 3.3-5）。最後の手段。"""
        if not isinstance(term, str) or not term.strip():
            raise ValueError("term must be a non-empty string")

        def factory(attempt: int) -> str:
            index = attempt + seed
            return self.generator.generate_word_from_term(term if index == 0 else f"{term}#{index}")

        form = self.generator.unique_form(factory, self.taken)
        steps = [_step("root", form)]
        return Candidate(
            form=form,
            method="headword",
            steps=steps,
            root=form,
            note=self.explain(form, steps, None),
            new_roots={form: self._new_root("", "")},
            field_name="",
        )

    def propose(
        self,
        gloss: list[str] | None = None,
        *,
        term: str = "",
        field: str = "",
        pos: str = "",
        n: int = 3,
        methods: tuple[str, ...] = ("compound", "root", "stem"),
    ) -> list[Candidate]:
        """方式と候補番号をシードに混ぜて候補を作る（docs/design.md 3.3-8、FR-02）。

        `compound` はグロスが 2 語以上のときだけ。同一形は 1 つに畳み、各候補に語源説明文と
        語族外・編集距離 1 の警告を付ける。品詞は記録用で語形の生成規則には影響しない。
        """
        glosses = [str(g).strip() for g in (gloss or []) if str(g).strip()]
        count = max(0, int(n))
        if count == 0:
            return []
        field = self.field_for(glosses or term, field)
        by_method: list[list[Candidate]] = []
        for method in methods:
            made: list[Candidate] = []
            if method == "compound":
                if len(glosses) > 1:
                    made.append(self.compound([self.form_for_gloss(g) for g in glosses], glosses))
            elif method == "root":
                roots = self.roots_in(field)
                for index in range(count if roots else 0):
                    root = roots[index % len(roots)]
                    made.append(self.derive_from_root(root, glosses[0] if glosses else "", field, seed=index))
            elif method == "stem":
                for index in range(count):
                    if glosses:
                        made.append(self.new_stem(glosses, field, seed=index))
                    elif term:
                        made.append(self.from_headword(term, seed=index))
            else:
                raise ValueError(f"unknown method: {method}")
            by_method.append(made)

        out: list[Candidate] = []
        seen: set[str] = set()
        for round_index in range(count):  # 方式を順に回して 1 つずつ採る（三方式を並べる）
            for made in by_method:
                if len(out) >= count:
                    break
                if round_index >= len(made):
                    continue
                candidate = made[round_index]
                if candidate.form.lower() in seen:
                    continue
                seen.add(candidate.form.lower())
                candidate.field_name = candidate.field_name or field
                candidate.note = candidate.note or self.explain(candidate.form, candidate.steps, glosses)
                candidate.warnings.extend(
                    self.near_collision_warnings(candidate.form, field=candidate.field_name, root=candidate.root)
                )
                out.append(candidate)
        return out

    # --- 摩耗 --------------------------------------------------------------

    def _drop_unstressed_vowel(self, form: str) -> str:
        """先頭音節の母音以外で、前後を子音に挟まれた最初の母音を落とす（3.3-6）。"""
        first = next((i for i, ch in enumerate(form) if self.is_vowel(ch)), -1)
        if first < 0:
            return form
        for index in range(first + 1, len(form) - 1):
            if self.is_vowel(form[index]) and self.is_consonant(form[index - 1]) and self.is_consonant(form[index + 1]):
                return form[:index] + form[index + 1 :]
        return form

    def _assimilate_cluster(self, form: str) -> str:
        """最初の異種隣接子音対 C1C2 を C2 に畳む（語頭の子音連続は残す）。"""
        for index in range(1, len(form)):
            if not self.is_consonant(form[index]):
                continue
            following = index + 1
            while following < len(form) and not form[following].isalpha():
                following += 1  # 複合の区切り記号はまたぐ
            if following >= len(form) or not self.is_consonant(form[following]):
                continue
            if form[index].lower() == form[following].lower():
                continue
            return form[:index] + form[following:]
        return form

    def _drop_final_coda(self, form: str) -> str:
        """末尾の子音列を落とす。"""
        index = len(form)
        while index > 0 and self.is_consonant(form[index - 1]):
            index -= 1
        trimmed = form[:index]
        return trimmed if trimmed else form

    def wear(self, form: str, level: int) -> tuple[str, list[dict[str, Any]]]:
        """`wear_rules.steps` を先頭から `level` 回適用する（docs/design.md 3.3-6）。

        2 文字未満になる段階、既存語・`reserved_forms` と同形になる段階は採用せず 1 段階戻す。
        各段階を `{"op":"wear","form":...,"detail":<step 名>}` として返す。
        """
        rules = self.design.get("wear_rules") or {}
        names = [str(name) for name in (rules.get("steps") or WEAR_STEPS)]
        handlers = {
            "drop_unstressed_vowel": self._drop_unstressed_vowel,
            "assimilate_cluster": self._assimilate_cluster,
            "drop_final_coda": self._drop_final_coda,
        }
        current = str(form)
        steps: list[dict[str, Any]] = []
        for index in range(max(0, int(level))):
            if index >= len(names):
                break
            name = names[index]
            handler = handlers.get(name)
            if handler is None:
                continue
            nxt = handler(current)
            if nxt == current:
                continue
            if len(nxt) < 2 or nxt.lower() in self.blocked:
                break  # 1 段階戻す
            current = nxt
            steps.append(_step("wear", current, detail=name))
        return current, steps

    # --- 借用 --------------------------------------------------------------

    def _segment(self, form: str, inventory: Sequence[str]) -> list[str]:
        """音素目録の長いものから順に当てて語を音素に分ける。"""
        units = sorted({str(x).lower() for x in inventory if str(x).strip()}, key=lambda x: (-len(x), x))
        out: list[str] = []
        index = 0
        lowered = form.lower()
        while index < len(lowered):
            for unit in units:
                if len(unit) > 1 and lowered.startswith(unit, index):
                    out.append(form[index : index + len(unit)])
                    index += len(unit)
                    break
            else:
                out.append(form[index])
                index += 1
        return out

    def _nearest_phoneme(self, phoneme: str, allowed: Sequence[str]) -> str:
        """禁則音を自言語の音素目録の最近音に置き換える。同点は辞書順（docs/design.md 3.9-2）。"""
        options = [str(x).lower() for x in allowed if str(x).strip()]
        if not options:
            return phoneme
        ranked = sorted(options, key=lambda option: (_phoneme_distance(phoneme.lower(), option), option))
        return ranked[0]

    def _repair_syllables(self, form: str) -> str:
        """音節構造に収まらない子音連続と末尾に母音を挿入する（docs/design.md 3.9-3）。"""
        vowel = self._epenthetic_vowel()
        max_onset = max((len(str(x)) for x in self.onsets if str(x)), default=1)
        max_coda = max((len(str(x)) for x in self.codas if str(x)), default=0)
        out: list[str] = []
        run = 0
        for ch in form:
            if self.is_consonant(ch):
                allowed = max_onset if not out else max_onset + max_coda
                if run >= max(1, allowed):
                    out.append(vowel)
                    run = 0
                out.append(ch)
                run += 1
            else:
                out.append(ch)
                run = 0
        text = "".join(out)
        tail = 0
        while tail < len(text) and self.is_consonant(text[len(text) - 1 - tail]):
            tail += 1
        if tail:
            coda = text[len(text) - tail :].lower()
            allowed_codas = {str(x).lower() for x in self.codas if str(x)}
            if tail > max_coda or (allowed_codas and coda not in allowed_codas):
                text += vowel
        return text

    def borrow(self, form: str, *, source_language: str = "", source_design: dict | None = None) -> Candidate:
        """借用元の語を自言語の音韻に適応させる（docs/design.md 3.9）。

        禁則音を調音位置・方法の距離表で最近音に置き換え、収まらない子音連続・末尾に
        最も頻度の高い母音を挿入する。語源に借用元言語と元の語形を残す。
        """
        original = str(form or "").strip()
        if not original:
            raise ValueError("form must be a non-empty string")
        constraints = self.design.get("phoneme_constraints") or {}
        forbidden = {str(x).lower() for x in (constraints.get("forbidden") or []) if str(x).strip()}
        source_syllable = (source_design or {}).get("syllable") or {}
        source_units = [
            str(x)
            for key in ("onsets", "nuclei", "codas")
            for x in (source_syllable.get(key) or [])
            if str(x).strip()
        ]
        units = self._segment(original, source_units or self.inventory())

        allowed_all = [x for x in self.inventory() if x not in forbidden]
        allowed_consonants = [x for x in allowed_all if not self.is_vowel(x[0])]
        allowed_vowels = [x for x in allowed_all if self.is_vowel(x[0])]
        adapted: list[str] = []
        for unit in units:
            if unit.lower() in forbidden:
                pool = allowed_vowels if self.is_vowel(unit[0]) else allowed_consonants
                adapted.append(self._nearest_phoneme(unit, pool or allowed_all))
            else:
                adapted.append(unit)
        text = self._repair_syllables(self._phonology("".join(adapted)))
        text = self._unblock(text, f"loan:{source_language}:{original}")
        steps = [_step("loan", text, detail=f"{source_language}:{original}")]
        return Candidate(
            form=text,
            method="loan",
            steps=steps,
            loan_from=source_language or None,
            note=f"{text} ＜ {source_language + ':' if source_language else ''}{original}",
        )

    # --- 固有名詞 ----------------------------------------------------------

    def _name_affix(self, key: str) -> str:
        affixes = (self.design.get("name_patterns") or {}).get("affixes") or {}
        return str(affixes.get(key, "")) if isinstance(affixes, dict) else ""

    def _suffix(self, key: str) -> str:
        return str((self.design.get("derivational_suffixes") or {}).get(key, ""))

    def _assemble_name(self, kind: str, pattern: str, parts: list[str], gloss_note: str) -> tuple[str, str, str, str]:
        """種別とパターンで組み立てる（docs/design.md 3.8-3）。

        (語源に残す複合形, 語形の基幹, 接辞, 接辞キー) を返す。語源には `compound_separator`
        で区切った形（`vrax-kenor`）を残し、語形は区切りを外して繋げる。
        """
        separator = self.rules.compound_separator
        head = [parts[0]]
        if kind == "place":
            # descriptive: 修飾語＋名詞、possessive: 人名（先頭）、event: 動詞語幹（末尾）
            used = head if pattern == "possessive" else ([parts[-1]] if pattern == "event" else parts)
            return separator.join(used), "".join(used), self._name_affix("place"), "place"
        if kind == "person":
            if pattern == "patronymic":
                return head[0], head[0], self._suffix("child"), "child"
            female = any(mark in gloss_note for mark in ("女", "female", "娘", "姫", "母"))
            key = "person_f" if female else "person_m"
            return separator.join(parts), "".join(parts), self._name_affix(key), key
        if kind == "family":
            used = parts if pattern == "occupation" else head
            return separator.join(used), "".join(used), self._suffix("clan"), "clan"
        return separator.join(parts), "".join(parts), self._name_affix("honorific"), "honorific"

    def coin_name(
        self,
        kind: str,
        parts: list[str],
        *,
        pattern: str = "",
        gloss_note: str = "",
        seed: int = 0,
    ) -> Candidate:
        """固有名詞を作る（docs/design.md 3.8）。

        `kind` は place / person / family / title。`pattern` 未指定なら設計の先頭パターンを
        候補番号で回して選ぶ。組み立て後に固有名詞の摩耗度で `wear` を適用し、元の複合形と
        各段階を語源に残す（3.8-4）。
        """
        if kind not in NAME_KINDS:
            raise ValueError(f"kind must be one of {NAME_KINDS}")
        forms = [str(part).strip() for part in (parts or []) if str(part).strip()]
        if not forms:
            raise ValueError("coin_name needs at least one part")
        patterns = [str(p) for p in ((self.design.get("name_patterns") or {}).get(kind) or [])] or ["descriptive"]
        chosen_pattern = str(pattern).strip() or patterns[max(0, seed) % len(patterns)]
        warnings: list[str] = []
        if chosen_pattern not in patterns:
            warnings.append(f"設計に無い命名パターン: {chosen_pattern}")

        base, stem, affix, affix_key = self._assemble_name(kind, chosen_pattern, forms, gloss_note)
        assembled = self._phonology(stem + affix)
        steps = [_step("compound", base, meaning=gloss_note, detail=f"{kind}:{chosen_pattern}")]
        if affix:
            steps.append(_step("affix", assembled, detail=f"name:{affix_key}"))

        level = int(((self.design.get("wear_rules") or {}).get("levels") or {}).get("proper", 0) or 0)
        worn, wear_steps = self.wear(assembled, level)
        steps.extend(wear_steps)
        form = self._unblock(worn, f"name:{kind}:{chosen_pattern}:{base}", seed)
        if form != worn:
            steps.append(_step("affix", form, detail="unique"))
        form = form[:1].upper() + form[1:]
        candidate = Candidate(
            form=form,
            method="name",
            steps=steps,
            note=self.explain(form, steps, [gloss_note] if gloss_note else None),
            warnings=warnings,
        )
        candidate.warnings.extend(self.near_collision_warnings(form))
        return candidate

    # --- 説明と警告 --------------------------------------------------------

    def near_collision_warnings(
        self,
        form: str,
        *,
        field: str = "",
        root: str | None = None,
        entries: dict[str, "Entry"] | None = None,
    ) -> list[str]:
        """語族外の既存語と編集距離 1 の候補に警告を付ける（docs/design.md 3.3-8 / 3.11）。"""
        source = entries if entries is not None else self.entries
        out: list[str] = []
        needle = str(form or "").lower()
        if not needle:
            return out
        for term in sorted(source or {}):
            entry = source[term]
            other = (entry.conlang or "").lower()
            if not other or other == needle:
                continue
            same_family = bool(root) and (entry.etymology or {}).get("root") == root
            same_field = bool(field) and (entry.field or "") == field
            if same_family or same_field:
                continue
            if edit_distance(needle, other) == 1:
                out.append(f"語族外の既存語と編集距離1: {entry.conlang}（{term}）")
        return out

    def explain(self, form: str, steps: list[dict], glosses: list[str] | None = None) -> str:
        """語源説明文（docs/design.md 3.4-8）。`<語形> ＜ <構成>「<意味>」`。"""
        forms = [str(step.get("form", "")) for step in (steps or []) if step.get("form")]
        base = forms[0] if forms else form
        meaning = " ".join(str(g).strip() for g in (glosses or []) if str(g).strip())
        if not meaning:
            meaning = next((str(step.get("meaning")) for step in (steps or []) if step.get("meaning")), "")
        composition = "" if base.lower() == str(form).lower() else base
        text = f"{form} ＜ {composition}" if composition else str(form)
        if meaning:
            text = f"{text}「{meaning}」"
        return text


def families_list(entries: dict[str, "Entry"], roots: dict[str, "Root"]) -> list[dict[str, Any]]:
    """語族一覧（docs/design.md 2.3、FR-11）。語根の辞書順、語根に紐づかない語は末尾にまとめる。"""
    groups: dict[str, dict[str, Any]] = {}
    for form in sorted(roots or {}):
        root = roots[form]
        groups[form] = {"root": form, "field": root.field or "", "meaning": root.meaning or "", "members": []}

    unrooted: dict[str, dict[str, Any]] = {}
    for term in sorted(entries or {}):
        entry = entries[term]
        member = {
            "term": term,
            "conlang": entry.conlang,
            "gloss": list(entry.gloss),
            "status": entry.status,
        }
        root_form = (entry.etymology or {}).get("root")
        if root_form:
            group = groups.get(str(root_form))
            if group is None:
                group = {"root": str(root_form), "field": entry.field or "", "meaning": "", "members": []}
                groups[str(root_form)] = group
            group["members"].append(member)
        else:
            key = entry.field or ""
            bucket = unrooted.setdefault(key, {"root": None, "field": key, "meaning": "", "members": []})
            bucket["members"].append(member)

    out = [groups[form] for form in sorted(groups)]
    out.extend(unrooted[key] for key in sorted(unrooted))
    return out


def service_engine(service: "LexiconService") -> EtymologyEngine:
    """`LexiconService` から engine を作る（設計・語根・既存語形・グロス索引を渡す）。"""
    roots = getattr(service, "roots", None) or service.store.load_roots()
    lookup: dict[str, str] = {}
    for term in sorted(service.entries):
        entry = service.entries[term]
        # 複合語は索引に入れない。入れると構成語の解決が複合形に当たり、
        # 「dragon」が Vrax-kenor になって次の複合語が Vrax-kenor-... になる。
        if len(entry.gloss) != 1 or not entry.conlang or entry.status == "absent" or entry.passthrough:
            continue
        lookup.setdefault(str(entry.gloss[0]).strip().lower(), entry.conlang)
    engine = EtymologyEngine(service.design, roots, service.taken_forms(), lookup)
    engine.entries = dict(service.entries)
    return engine
