import tempfile
import unittest
from pathlib import Path

from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator
from src.autolang.pipeline import DcgTextPipeline, RuleBasedTextResolver


class TestTextPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.generator = DynamicConlangGenerator(
            DictionaryStore(Path(self.tmp.name) / "lexicon.json")
        )
        self.pipeline = DcgTextPipeline(self.generator, RuleBasedTextResolver())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_translate_text_with_auto_vocab_completion(self) -> None:
        result = self.pipeline.translate_text("昨日森で狼を見た")
        self.assertEqual(result["translation"], "nava sylva vorak mir na")
        self.assertGreaterEqual(len(result["added_terms"]), 1)
        terms = {x["term"] for x in result["added_terms"]}
        self.assertIn("狼", terms)

    def test_unknown_vocabulary_is_completed_not_dropped(self) -> None:
        """FR-04: unseen terms are registered instead of erroring or being skipped."""
        for text, expected_terms in [
            ("猫が走る", ["猫", "走"]),
            ("森で猫が走る", ["森", "猫", "走"]),
            ("昨日猫を見た", ["昨日", "猫", "見る"]),
            ("竜騎士が魔法陣を描いた", ["竜騎士", "魔法陣", "描"]),
        ]:
            with self.subTest(text=text):
                result = self.pipeline.translate_text(text)
                self.assertEqual(result["ordered_terms"], expected_terms)
                tokens = result["translation"].split()
                if result["semantics"]["past"]:
                    self.assertEqual(tokens[-1], "na")
                    tokens = tokens[:-1]
                self.assertEqual(len(tokens), len(expected_terms))
                self.assertTrue(all(tokens))
                for term in expected_terms:
                    self.assertIn(term, self.generator.dictionary)

    def test_added_terms_reported_once_and_reused_afterwards(self) -> None:
        first = self.pipeline.translate_text("猫が走る")
        self.assertEqual({x["term"] for x in first["added_terms"]}, {"猫", "走"})

        second = self.pipeline.translate_text("猫が走る")
        self.assertEqual(second["added_terms"], [])
        self.assertEqual(second["translation"], first["translation"])

    def test_generated_words_are_reproducible_across_generators(self) -> None:
        """NFR-02: same input and same dictionary state produce the same output."""
        other_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(other_tmp.cleanup)
        other = DcgTextPipeline(
            DynamicConlangGenerator(DictionaryStore(Path(other_tmp.name) / "lexicon.json")),
            RuleBasedTextResolver(),
        )
        self.assertEqual(
            self.pipeline.translate_text("昨日猫を見た")["translation"],
            other.translate_text("昨日猫を見た")["translation"],
        )

    def test_all_hiragana_input_is_segmented(self) -> None:
        result = self.pipeline.translate_text("おおかみをみた")
        self.assertEqual(result["ordered_terms"], ["おおかみ", "みた"])
        self.assertTrue(result["translation"].endswith("na"))

    def test_empty_input_is_rejected(self) -> None:
        for text in ["", "   ", "。", "、！？"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "Unsupported input"):
                    self.pipeline.translate_text(text)
                self.assertEqual(self.generator.dictionary, {})

    def test_strict_resolver_refuses_unknown_vocabulary(self) -> None:
        strict = DcgTextPipeline(self.generator, RuleBasedTextResolver(strict=True))
        for text in ["猫が走る", "森で猫が走る", "昨日猫を見た"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "Unsupported input"):
                    strict.translate_text(text)
                self.assertEqual(self.generator.dictionary, {})
        self.assertEqual(
            strict.translate_text("昨日森で狼を見た")["translation"], "nava sylva vorak mir na"
        )


if __name__ == "__main__":
    unittest.main()
