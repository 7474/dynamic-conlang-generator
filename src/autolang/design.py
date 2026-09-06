"""Language design documents (docs/design.md 2.5).

A design is a plain JSON object. ``normalize_design`` fills defaults and
validates shapes; ``RuleSet.from_design`` (dcg.py) turns it into generation
rules. The built-in default is version 1 for languages without a designs/
directory.
"""

from __future__ import annotations

import copy
from typing import Any

from .dcg import DEFAULT_CODAS, DEFAULT_NUCLEI, DEFAULT_ONSETS, DEFAULT_PHONOLOGY, DEFAULT_SUFFIXES

WORD_ORDERS = ("SOV", "SVO", "VSO", "VOS", "OSV", "OVS")

DEFAULT_DESIGN: dict[str, Any] = {
    "version": 1,
    "model_language": "basque-like",
    "phonology_replacements": [list(pair) for pair in DEFAULT_PHONOLOGY],
    "syllable": {"onsets": list(DEFAULT_ONSETS), "nuclei": list(DEFAULT_NUCLEI), "codas": list(DEFAULT_CODAS)},
    "phoneme_constraints": {"required": [], "forbidden": []},
    "reserved_forms": [],
    "derivational_suffixes": dict(DEFAULT_SUFFIXES),
    "syntax": {"word_order": "SOV", "past": "na", "negation": "ne", "question": "ka", "plural": "-i"},
    "naming_policy": {"compound_separator": "-"},
    "semantic_fields": {
        "beast": {
            "glosses": ["wolf", "dog", "fox", "bear", "cat", "horse", "animal", "beast", "bird", "fish"],
            "affixes": {"large": "ak", "small": "ik", "tame": "el", "wild": "or"},
        },
        "nature": {
            "glosses": ["forest", "tree", "river", "mountain", "stone", "sky", "sun", "moon", "fire", "water", "wind", "earth"],
            "affixes": {"place": "an", "great": "ar", "little": "il"},
        },
        "sacred": {
            "glosses": ["god", "temple", "prayer", "holy", "spirit", "soul", "blessing", "curse"],
            "affixes": {"place": "an", "person": "or", "act": "ta"},
        },
        "war": {
            "glosses": ["sword", "shield", "knight", "battle", "war", "army", "blood", "enemy", "victory"],
            "affixes": {"tool": "or", "act": "ta", "person": "en"},
        },
        "person": {
            "glosses": ["man", "woman", "child", "king", "queen", "friend", "mother", "father", "people", "lord"],
            "affixes": {"female": "ia", "male": "os", "young": "el", "elder": "un"},
        },
        "speech": {
            "glosses": ["word", "speak", "say", "name", "song", "story", "truth", "lie", "promise"],
            "affixes": {"act": "ta", "thing": "um", "person": "or"},
        },
    },
    "sound_symbolism": {
        "beast": {"onsets": {"v": 3, "r": 2, "g": 2, "k": 1}, "nuclei": {"o": 2, "a": 2, "u": 1}},
        "nature": {"onsets": {"s": 3, "l": 2, "n": 2, "m": 1}, "nuclei": {"a": 2, "i": 2, "e": 1}},
        "sacred": {"onsets": {"l": 3, "s": 2, "n": 2}, "nuclei": {"a": 3, "e": 2}, "codas": {"": 3, "n": 1}},
        "war": {"onsets": {"k": 3, "t": 2, "d": 2, "g": 1}, "nuclei": {"a": 2, "o": 1, "u": 1}, "codas": {"k": 2, "r": 2, "": 1}},
        "person": {"onsets": {"m": 2, "n": 2, "l": 2, "r": 1}, "nuclei": {"a": 2, "e": 2, "i": 1}},
        "speech": {"onsets": {"s": 2, "z": 2, "l": 2, "t": 1}, "nuclei": {"e": 2, "i": 2, "a": 1}},
    },
    "ablaut": [["a", "i"], ["o", "e"], ["u", "y"]],
    "wear_rules": {
        "levels": {"proper": 2, "basic": 1, "default": 0},
        "steps": ["drop_unstressed_vowel", "assimilate_cluster", "drop_final_coda"],
    },
    "name_patterns": {
        "place": ["descriptive", "possessive", "event"],
        "person": ["meaning", "patronymic"],
        "family": ["clan", "occupation"],
        "title": ["role_honorific"],
        "affixes": {"place": "an", "person_m": "os", "person_f": "ia", "honorific": "va"},
    },
    "absent_fields": {},
    "gap_marker": "—",
}


def default_design() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_DESIGN)


def _expect(cond: bool, message: str, problems: list[str]) -> None:
    if not cond:
        problems.append(message)


def validate_design(design: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    _expect(isinstance(design.get("version"), int) and design["version"] >= 1, "version must be a positive integer", problems)
    syllable = design.get("syllable", {})
    for key in ("onsets", "nuclei", "codas"):
        _expect(isinstance(syllable.get(key), list) and syllable.get(key), f"syllable.{key} must be a non-empty list", problems)
    _expect(
        isinstance(design.get("phonology_replacements"), list)
        and all(isinstance(p, list) and len(p) == 2 for p in design["phonology_replacements"]),
        "phonology_replacements must be a list of [from, to] pairs",
        problems,
    )
    syntax = design.get("syntax", {})
    _expect(str(syntax.get("word_order", "")).upper() in WORD_ORDERS, f"syntax.word_order must be one of {WORD_ORDERS}", problems)
    _expect(isinstance(design.get("derivational_suffixes"), dict), "derivational_suffixes must be an object", problems)
    _expect(isinstance(design.get("semantic_fields"), dict), "semantic_fields must be an object", problems)
    for name, spec in (design.get("semantic_fields") or {}).items():
        _expect(isinstance(spec, dict) and isinstance(spec.get("glosses", []), list), f"semantic_fields.{name} must have a glosses list", problems)
    for name, spec in (design.get("absent_fields") or {}).items():
        _expect(isinstance(spec, dict) and spec.get("strategy") in ("circumlocution", "borrow", "untranslatable", "forbid"),
                f"absent_fields.{name}.strategy is invalid", problems)
    _expect(isinstance(design.get("gap_marker"), str) and design["gap_marker"] != "", "gap_marker must be a non-empty string", problems)
    return problems


def normalize_design(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Fill defaults, coerce simple types, and validate. Raises ValueError."""
    if raw is None:
        return default_design()
    if not isinstance(raw, dict):
        raise ValueError("design must be an object")
    design = default_design()
    for key, value in raw.items():
        if key in ("syllable", "syntax", "naming_policy", "phoneme_constraints", "wear_rules", "name_patterns") and isinstance(value, dict):
            merged = dict(design.get(key, {}))
            merged.update(value)
            design[key] = merged
        else:
            design[key] = copy.deepcopy(value)
    if "phonology_replacements" in raw:
        design["phonology_replacements"] = [list(p) for p in raw["phonology_replacements"] if isinstance(p, (list, tuple))]
    design["version"] = int(design.get("version", 1))
    design["syntax"]["word_order"] = str(design["syntax"].get("word_order", "SOV")).upper()
    problems = validate_design(design)
    if problems:
        raise ValueError("invalid design: " + "; ".join(problems))
    return design


def field_for_gloss(design: dict[str, Any], gloss: str) -> str | None:
    """Built-in semantic-field table lookup (docs/design.md 3.3 step 1)."""
    needle = gloss.strip().lower()
    for name, spec in (design.get("semantic_fields") or {}).items():
        if needle in [str(g).lower() for g in spec.get("glosses", [])]:
            return name
    return None


def grammar_summary(design: dict[str, Any]) -> dict[str, Any]:
    """The grammar essentials readers need (FR-06)."""
    syntax = design.get("syntax", {})
    return {
        "word_order": syntax.get("word_order", "SOV"),
        "sentence_frame": "time location " + " ".join(
            {"S": "subject", "O": "object", "V": "verb"}[letter] for letter in syntax.get("word_order", "SOV")
        ),
        "markers": {key: syntax[key] for key in ("past", "negation", "question", "plural") if syntax.get(key)},
        "derivational_suffixes": dict(design.get("derivational_suffixes", {})),
        "compound_separator": design.get("naming_policy", {}).get("compound_separator", "-"),
        "gap_marker": design.get("gap_marker", "—"),
    }
