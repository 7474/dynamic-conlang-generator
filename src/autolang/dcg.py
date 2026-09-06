from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import fcntl
import hashlib
import json
import re
import tempfile
from typing import Dict, Iterable, List, Protocol


@dataclass(frozen=True)
class RuleSet:
    phonology_replacements: List[tuple[str, str]] = field(
        default_factory=lambda: [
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
    )
    derivational_suffixes: Dict[str, str] = field(
        default_factory=lambda: {
            "clan": "in",
            "trait": "is",
            "people": "or",
            "child": "el",
        }
    )
    synthetic_onsets: List[str] = field(
        default_factory=lambda: ["v", "k", "m", "s", "t", "r", "n", "l", "d", "z", "g", "b"]
    )
    synthetic_nuclei: List[str] = field(
        default_factory=lambda: ["a", "e", "i", "o", "u", "y"]
    )
    synthetic_codas: List[str] = field(
        default_factory=lambda: ["", "", "n", "r", "k", "s", "l"]
    )


class DictionaryStoreProtocol(Protocol):
    """Storage contract so the JSON store can be swapped for an external DB."""

    def load(self) -> Dict[str, str]:
        ...

    def save(self, mapping: Dict[str, str]) -> Dict[str, str]:
        ...


class DictionaryStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> Dict[str, str]:
        if not self.path.exists():
            return {}
        with self.path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Dictionary file must contain an object")
        return {str(k): str(v) for k, v in data.items()}

    def save(self, mapping: Dict[str, str]) -> Dict[str, str]:
        """Merge new terms atomically, preserving already registered mappings."""
        with self.path.with_suffix(self.path.suffix + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            merged = dict(mapping)
            merged.update(self.load())
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent,
                    prefix=self.path.name + ".", suffix=".tmp", delete=False,
                ) as f:
                    tmp_path = Path(f.name)
                    json.dump(merged, f, ensure_ascii=False, indent=2, sort_keys=True)
                tmp_path.replace(self.path)
            finally:
                if tmp_path is not None and tmp_path.exists():
                    tmp_path.unlink()
            return merged


class DynamicConlangGenerator:
    def __init__(self, store: DictionaryStoreProtocol, rules: RuleSet | None = None) -> None:
        self.store = store
        self.rules = rules or RuleSet()
        self.seed_lexicon: Dict[str, str] = {
            "wolf": "vorak",
            "dragon": "vrax",
            "knight": "kenor",
            "forest": "sylva",
            "see": "mir",
            "yesterday": "nava",
        }

    @property
    def dictionary(self) -> Dict[str, str]:
        return self.store.load()

    def persist(self) -> None:
        self.store.save(self.dictionary)

    def analyze_japanese_sentence(self, text: str) -> Dict[str, object]:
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

    def _normalize_ascii(self, gloss: str) -> str:
        normalized = re.sub(r"[^a-z]", "", gloss.lower())
        return normalized or "na"

    def _apply_phonology(self, token: str) -> str:
        out = token
        for src, dest in self.rules.phonology_replacements:
            out = out.replace(src, dest)

        compact = []
        for ch in out:
            if not compact or compact[-1] != ch:
                compact.append(ch)
        out = "".join(compact)

        if len(out) < 4:
            out = (out + "anor")[:4]
        return out

    def generate_word_from_gloss(self, gloss: str) -> str:
        normalized = self._normalize_ascii(gloss)
        if normalized in self.seed_lexicon:
            return self.seed_lexicon[normalized]
        return self._apply_phonology(normalized)

    def generate_word_from_term(self, term: str) -> str:
        """Synthesize a stem for a term that has no English gloss.

        The result only depends on the term itself (SHA-256 based), so the same
        input always produces the same word across processes and runs (NFR-02).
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
        return self._apply_phonology("".join(parts))

    def register_generated_term(self, japanese_term: str) -> str:
        """Register a term with an auto-synthesized word, keeping words unique."""
        if not isinstance(japanese_term, str) or not japanese_term.strip():
            raise ValueError("jp must be a non-empty string")

        dictionary = self.dictionary
        if japanese_term in dictionary:
            return dictionary[japanese_term]

        taken = {value.lower() for value in dictionary.values()}
        candidate = self.generate_word_from_term(japanese_term)
        for attempt in range(1, 65):
            if candidate.lower() not in taken:
                break
            candidate = self.generate_word_from_term(f"{japanese_term}#{attempt}")
        else:
            candidate = f"{candidate}{len(taken)}"

        saved = self.store.save({japanese_term: candidate})
        return saved[japanese_term]

    def register_term(self, japanese_term: str, gloss_parts: Iterable[str]) -> str:
        if not isinstance(japanese_term, str) or not japanese_term.strip():
            raise ValueError("jp must be a non-empty string")
        if isinstance(gloss_parts, (str, bytes, dict)):
            raise ValueError("gloss must be a list of non-empty strings")
        try:
            gloss_parts = list(gloss_parts)
        except TypeError as exc:
            raise ValueError("gloss must be a list of non-empty strings") from exc
        if not gloss_parts or any(not isinstance(part, str) or not part.strip() for part in gloss_parts):
            raise ValueError("gloss must be a list of non-empty strings")

        dictionary = self.dictionary
        if japanese_term in dictionary:
            return dictionary[japanese_term]

        parts = [self.generate_word_from_gloss(part) for part in gloss_parts]
        if len(parts) == 1:
            generated = parts[0]
        else:
            generated = f"{parts[0].capitalize()}-{'-'.join(parts[1:])}"

        saved = self.store.save({japanese_term: generated})
        return saved[japanese_term]

    def derive_word(self, base: str, category: str) -> str:
        suffix = self.rules.derivational_suffixes.get(category)
        if suffix is None:
            raise ValueError(f"Unsupported category: {category}")
        return f"{base}{suffix}"

    def translate_semantics(self, semantics: Dict[str, object]) -> str:
        tokens: List[str] = []

        time = semantics.get("time")
        if isinstance(time, str):
            tokens.append(self.generate_word_from_gloss(time))

        location = semantics.get("location")
        if isinstance(location, str):
            tokens.append(self.generate_word_from_gloss(location))

        obj = semantics.get("object")
        if isinstance(obj, str):
            tokens.append(self.generate_word_from_gloss(obj))

        verb = semantics.get("verb")
        if isinstance(verb, str):
            tokens.append(self.generate_word_from_gloss(verb))

        if semantics.get("past"):
            tokens.append("na")

        return " ".join(tokens)
