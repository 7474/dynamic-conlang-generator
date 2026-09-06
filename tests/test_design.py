import unittest

from src.autolang.dcg import RuleSet
from src.autolang.design import DEFAULT_DESIGN, field_for_gloss, grammar_summary, normalize_design, validate_design


class TestDesign(unittest.TestCase):
    def test_default_is_valid_and_version_one(self) -> None:
        design = normalize_design(None)
        self.assertEqual(design["version"], 1)
        self.assertEqual(validate_design(design), [])
        self.assertIn("beast", design["semantic_fields"])

    def test_partial_design_is_filled_and_merged(self) -> None:
        design = normalize_design({"version": 3, "syntax": {"word_order": "vso"}, "reserved_forms": ["Vrax"]})
        self.assertEqual(design["syntax"]["word_order"], "VSO")
        self.assertEqual(design["syntax"]["past"], "na")  # merged from the default
        self.assertEqual(design["reserved_forms"], ["Vrax"])
        self.assertEqual(design["gap_marker"], DEFAULT_DESIGN["gap_marker"])

    def test_invalid_designs_are_rejected(self) -> None:
        for raw in [
            {"syntax": {"word_order": "XYZ"}},
            {"syllable": {"onsets": []}},
            {"phonology_replacements": [["a"]]},
            {"gap_marker": ""},
            {"absent_fields": {"sea": {"strategy": "vanish"}}},
        ]:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    normalize_design(raw)

    def test_ruleset_from_design(self) -> None:
        rules = RuleSet.from_design(normalize_design({
            "syllable": {"onsets": ["k"], "nuclei": ["a"], "codas": [""]},
            "phonology_replacements": [["w", "v"]],
            "reserved_forms": ["Kaka"],
            "syntax": {"word_order": "SVO", "past": "ta"},
        }))
        self.assertEqual(rules.synthetic_onsets, ["k"])
        self.assertEqual(rules.phonology_replacements, [("w", "v")])
        self.assertEqual(rules.reserved_forms, ("Kaka",))
        self.assertEqual(rules.syntax["word_order"], "SVO")

    def test_field_lookup_and_grammar_summary(self) -> None:
        design = normalize_design(None)
        self.assertEqual(field_for_gloss(design, "Wolf"), "beast")
        self.assertIsNone(field_for_gloss(design, "spaceship"))
        summary = grammar_summary(design)
        self.assertEqual(summary["word_order"], "SOV")
        self.assertEqual(summary["sentence_frame"], "time location subject object verb")
        self.assertEqual(summary["markers"]["past"], "na")


if __name__ == "__main__":
    unittest.main()
