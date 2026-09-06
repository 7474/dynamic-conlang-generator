from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import re
import threading
from typing import Dict, Iterable, List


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

    def save(self, mapping: Dict[str, str]) -> None:
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with tmp_path.open("w", encoding="utf-8") as f:
                json.dump(mapping, f, ensure_ascii=False, indent=2, sort_keys=True)
            tmp_path.replace(self.path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()


class DynamicConlangGenerator:
    def __init__(self, store: DictionaryStore, rules: RuleSet | None = None) -> None:
        self.store = store
        self.rules = rules or RuleSet()
        self.dictionary = self.store.load()
        self._lock = threading.RLock()
        self.seed_lexicon: Dict[str, str] = {
            "wolf": "vorak",
            "dragon": "vrax",
            "knight": "kenor",
            "forest": "sylva",
            "see": "mir",
            "yesterday": "nava",
        }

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

    def register_term(self, japanese_term: str, gloss_parts: Iterable[str]) -> str:
        with self._lock:
            if japanese_term in self.dictionary:
                return self.dictionary[japanese_term]

            parts = [self.generate_word_from_gloss(part) for part in gloss_parts]
            if not parts:
                raise ValueError("gloss_parts must contain at least one term")

            if len(parts) == 1:
                generated = parts[0]
            else:
                generated = f"{parts[0].capitalize()}-{'-'.join(parts[1:])}"

            next_dictionary = dict(self.dictionary)
            next_dictionary[japanese_term] = generated
            self.store.save(next_dictionary)
            self.dictionary = next_dictionary
            return generated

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
