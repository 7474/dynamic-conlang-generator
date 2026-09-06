import tempfile
import unittest
from pathlib import Path

from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator
from src.autolang.pipeline import DcgTextPipeline, RuleBasedTextResolver


class TestTextPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        generator = DynamicConlangGenerator(DictionaryStore(Path(self.tmp.name) / "lexicon.json"))
        self.pipeline = DcgTextPipeline(generator, RuleBasedTextResolver())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_translate_text_with_auto_vocab_completion(self) -> None:
        result = self.pipeline.translate_text("昨日森で狼を見た")
        self.assertTrue(result["translation"].endswith("na"))
        self.assertGreaterEqual(len(result["added_terms"]), 1)
        terms = {x["term"] for x in result["added_terms"]}
        self.assertIn("狼", terms)

    def test_unsupported_input_is_not_silently_omitted(self) -> None:
        for text in ["猫が走る", "森で猫が走る", "昨日猫を見た", "", "。"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "Unsupported input"):
                    self.pipeline.translate_text(text)
                self.assertEqual(self.pipeline.generator.dictionary, {})


if __name__ == "__main__":
    unittest.main()
