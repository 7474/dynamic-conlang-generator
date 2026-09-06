import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator


class TestDynamicConlangGenerator(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dict_path = Path(self.tmp.name) / "lexicon.json"
        self.store = DictionaryStore(self.dict_path)
        self.dcg = DynamicConlangGenerator(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_register_compound_and_reuse(self) -> None:
        generated = self.dcg.register_term("竜騎士", ["dragon", "knight"])
        self.assertEqual(generated, "Vrax-kenor")

        again = self.dcg.register_term("竜騎士", ["dragon", "knight"])
        self.assertEqual(again, "Vrax-kenor")

        loaded = json.loads(self.dict_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["竜騎士"], "Vrax-kenor")

    def test_derive_word(self) -> None:
        self.assertEqual(self.dcg.derive_word("vrax", "clan"), "vraxin")
        self.assertEqual(self.dcg.derive_word("vrax", "trait"), "vraxis")
        self.assertEqual(self.dcg.derive_word("vrax", "people"), "vraxor")
        self.assertEqual(self.dcg.derive_word("vrax", "child"), "vraxel")

    def test_analyze_and_translate(self) -> None:
        semantics = self.dcg.analyze_japanese_sentence("昨日森で狼を見た")
        self.assertTrue(semantics["past"])
        self.assertEqual(semantics["object"], "wolf")
        output = self.dcg.translate_semantics(semantics)
        self.assertIn("vorak", output)
        self.assertTrue(output.endswith("na"))

    def test_register_term_does_not_mutate_dictionary_when_save_fails(self) -> None:
        with patch.object(self.store, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.dcg.register_term("竜騎士", ["dragon", "knight"])
        self.assertNotIn("竜騎士", self.dcg.dictionary)


if __name__ == "__main__":
    unittest.main()
