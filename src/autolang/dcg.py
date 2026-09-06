"""Deterministic word generation and semantic-slot translation.

Everything here is a pure function of its inputs and the RuleSet, so the same
gloss, term and design always yield the same form (NFR-02). Persistence lives
in store.py; registration policy lives in lexicon.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re
from typing import Any, Dict, Iterable, List, Sequence

DEFAULT_PHONOLOGY: List[tuple[str, str]] = [
    ("tion", "shon"),
    ("ph", "f"),
    ("qu", "kv"),
    ("th", "z"),
    ("ch", "k"),
    ("ck", "k"),
    ("oo", "u"),
    ("ee", "i"),
    ("x", "ks"),
    ("w", "v"),
]
DEFAULT_SUFFIXES: Dict[str, str] = {"clan": "in", "trait": "is", "people": "or", "child": "el"}
DEFAULT_ONSETS = ["v", "k", "m", "s", "t", "r", "n", "l", "d", "z", "g", "b"]
DEFAULT_NUCLEI = ["a", "e", "i", "o", "u", "y"]
DEFAULT_CODAS = ["", "", "n", "r", "k", "s", "l"]
DEFAULT_SYNTAX: Dict[str, str] = {"word_order": "SOV", "past": "na"}

SEED_LEXICON: Dict[str, str] = {
    "wolf": "vorak",
    "dragon": "vrax",
    "knight": "kenor",
    "forest": "sylva",
    "see": "mir",
    "yesterday": "nava",
}


@dataclass(frozen=True)
class RuleSet:
    phonology_replacements: List[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_PHONOLOGY))
    derivational_suffixes: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SUFFIXES))
    synthetic_onsets: List[str] = field(default_factory=lambda: list(DEFAULT_ONSETS))
    synthetic_nuclei: List[str] = field(default_factory=lambda: list(DEFAULT_NUCLEI))
    synthetic_codas: List[str] = field(default_factory=lambda: list(DEFAULT_CODAS))
    compound_separator: str = "-"
    reserved_forms: tuple[str, ...] = ()
    syntax: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SYNTAX))

    @classmethod
    def from_design(cls, design: Dict[str, Any]) -> "RuleSet":
        """Build the rules from a language design (docs/design.md 2.5)."""
        syllable = design.get("syllable") or {}
        naming = design.get("naming_policy") or {}
        replacements = [
            (str(pair[0]), str(pair[1]))
            for pair in design.get("phonology_replacements", DEFAULT_PHONOLOGY)
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]
        return cls(
            phonology_replacements=replacements,
            derivational_suffixes={str(k): str(v) for k, v in (design.get("derivational_suffixes") or DEFAULT_SUFFIXES).items()},
            synthetic_onsets=[str(x) for x in syllable.get("onsets", DEFAULT_ONSETS)] or list(DEFAULT_ONSETS),
            synthetic_nuclei=[str(x) for x in syllable.get("nuclei", DEFAULT_NUCLEI)] or list(DEFAULT_NUCLEI),
            synthetic_codas=[str(x) for x in syllable.get("codas", DEFAULT_CODAS)] or list(DEFAULT_CODAS),
            compound_separator=str(naming.get("compound_separator", "-")),
            reserved_forms=tuple(str(x) for x in design.get("reserved_forms", [])),
            syntax={str(k): str(v) for k, v in (design.get("syntax") or DEFAULT_SYNTAX).items()},
        )


class WordGenerator:
    """Pure word-form generation. Holds no dictionary state."""

    def __init__(self, rules: RuleSet | None = None) -> None:
        self.rules = rules or RuleSet()
        self.seed_lexicon: Dict[str, str] = dict(SEED_LEXICON)

    # --- helpers -----------------------------------------------------------

    @staticmethod
    def _normalize_ascii(gloss: str) -> str:
        normalized = re.sub(r"[^a-z]", "", gloss.lower())
        return normalized or "na"

    def apply_phonology(self, token: str) -> str:
        out = token
        for src, dest in self.rules.phonology_replacements:
            out = out.replace(src, dest)

        compact: List[str] = []
        for ch in out:
            if not compact or compact[-1] != ch:
                compact.append(ch)
        out = "".join(compact)

        if len(out) < 4:
            out = (out + "anor")[:4]
        return out

    # --- generation --------------------------------------------------------

    def generate_word_from_gloss(self, gloss: str) -> str:
        normalized = self._normalize_ascii(gloss)
        if normalized in self.seed_lexicon:
            return self.seed_lexicon[normalized]
        return self.apply_phonology(normalized)

    def generate_word_from_term(self, term: str) -> str:
        """Synthesize a stem for a term that has no English gloss.

        SHA-256 based, so the same term always yields the same form across
        processes and runs.
        """
        if not isinstance(term, str) or not term.strip():
            raise ValueError("term must be a non-empty string")

        digest = hashlib.sha256(("dcg:" + term).encode("utf-8")).digest()
        onsets = self.rules.synthetic_onsets
        nuclei = self.rules.synthetic_nuclei
        codas = self.rules.synthetic_codas

        syllables = 2 + (digest[0] % 2)
        parts: List[str] = []
        for index in range(syllables):
            base = 1 + index * 3
            onset = onsets[digest[base] % len(onsets)]
            nucleus = nuclei[digest[base + 1] % len(nuclei)]
            coda = codas[digest[base + 2] % len(codas)] if index == syllables - 1 else ""
            parts.append(onset + nucleus + coda)
        return self.apply_phonology("".join(parts))

    def word_from_gloss_parts(self, gloss_parts: Iterable[str]) -> str:
        """Single gloss -> stem; several glosses -> capitalised compound."""
        parts = [self.generate_word_from_gloss(part) for part in gloss_parts]
        if not parts:
            raise ValueError("gloss must be a list of non-empty strings")
        if len(parts) == 1:
            return parts[0]
        return f"{parts[0].capitalize()}{self.rules.compound_separator}{self.rules.compound_separator.join(parts[1:])}"

    def unique_form(self, candidate_factory, taken: set[str], max_attempts: int = 64) -> str:
        """Try ``candidate_factory(attempt)`` until the form is not taken or reserved."""
        blocked = {form.lower() for form in taken} | {form.lower() for form in self.rules.reserved_forms}
        candidate = candidate_factory(0)
        for attempt in range(1, max_attempts + 1):
            if candidate.lower() not in blocked:
                return candidate
            candidate = candidate_factory(attempt)
        return f"{candidate}{len(blocked)}"

    def derive_word(self, base: str, category: str) -> str:
        suffix = self.rules.derivational_suffixes.get(category)
        if suffix is None:
            raise ValueError(f"Unsupported category: {category}")
        return f"{base}{suffix}"

    # --- syntax ------------------------------------------------------------

    def order_tokens(self, slots: Dict[str, str]) -> List[str]:
        """Arrange subject/object/verb by the design's word order; time and
        location come first (docs/design.md 3.2)."""
        order = self.rules.syntax.get("word_order", "SOV").upper()
        by_letter = {"S": slots.get("subject"), "O": slots.get("object"), "V": slots.get("verb")}
        tokens = [slots[key] for key in ("time", "location") if slots.get(key)]
        for letter in order:
            token = by_letter.get(letter)
            if token:
                tokens.append(token)
        return tokens

    def markers(self, semantics: Dict[str, Any]) -> List[str]:
        out: List[str] = []
        for key in ("plural", "negation", "question", "past"):
            marker = self.rules.syntax.get(key)
            if semantics.get(key) and marker:
                out.append(marker)
        return out

    def translate_semantics(self, semantics: Dict[str, Any], lookup: Dict[str, str] | None = None) -> str:
        """Semantic slots -> conlang sequence.

        ``lookup`` maps a gloss to an already registered form; anything else is
        generated from the gloss.
        """
        lookup = lookup or {}

        def form(gloss: Any) -> str | None:
            if not isinstance(gloss, str) or not gloss.strip():
                return None
            return lookup.get(gloss) or self.generate_word_from_gloss(gloss)

        slots = {
            key: form(semantics.get(key))
            for key in ("time", "location", "subject", "object", "verb")
        }
        tokens = self.order_tokens({k: v for k, v in slots.items() if v})
        tokens.extend(self.markers(semantics))
        return " ".join(tokens)

    # --- legacy analysis ---------------------------------------------------

    @staticmethod
    def analyze_japanese_sentence(text: str) -> Dict[str, object]:
        semantics: Dict[str, object] = {}
        if "昨日" in text:
            semantics["time"] = "yesterday"
        if "森" in text:
            semantics["location"] = "forest"
        if "狼" in text:
            semantics["object"] = "wolf"
        if "見" in text:
            semantics["verb"] = "see"
        semantics["past"] = text.endswith("た")
        return semantics


def detect_markers(text: str) -> Dict[str, bool]:
    """Sentence-final cues for the syntax markers (docs/design.md 3.2 step 4)."""
    stripped = text.rstrip("。、．，.,!?！？ \t\r\n")
    question = stripped.endswith(("か", "？", "?")) or text.rstrip().endswith(("？", "?"))
    body = stripped[:-1] if stripped.endswith("か") else stripped
    negation = body.endswith(("ない", "ぬ", "ません", "なかった"))
    past = body.endswith(("た", "だ")) and not body.endswith("なかった") or body.endswith("なかった")
    plural = any(marker in text for marker in ("たち", "ら"))
    return {"past": bool(past), "negation": bool(negation), "question": bool(question), "plural": bool(plural)}


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    prev: Sequence[int] = range(len(b) + 1)
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
