import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator


def register_in_process(path, ready, index):
    generator = DynamicConlangGenerator(DictionaryStore(path))
    ready.wait(timeout=10)
    for number in range(10):
        generator.register_term(f"{index}-{number}", ["wolf"])
    value = generator.register_term("shared", ["wolf" if index else "dragon"])
    assert value == generator.dictionary["shared"]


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
        self.assertEqual(self.dcg.register_term("竜騎士", ["dragon", "knight"]), "Vrax-kenor")

    def test_independent_generators_refresh_reads_and_preserve_terms(self) -> None:
        other = DynamicConlangGenerator(DictionaryStore(self.dict_path))
        self.dcg.register_term("狼", ["wolf"])
        other.register_term("森", ["forest"])
        self.assertEqual(other.register_term("狼", ["dragon"]), "vorak")
        self.assertEqual(self.dcg.dictionary, {"狼": "vorak", "森": "sylva"})
        self.assertEqual(other.dictionary, self.dcg.dictionary)

    def test_concurrent_processes_do_not_lose_registrations(self) -> None:
        context = multiprocessing.get_context("spawn")
        ready = context.Barrier(4)
        processes = [
            context.Process(target=register_in_process, args=(self.dict_path, ready, index))
            for index in range(4)
        ]
        try:
            for process in processes:
                process.start()
            for process in processes:
                process.join(timeout=20)
                self.assertEqual(process.exitcode, 0)
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    process.join()
        self.assertEqual(len(self.dcg.dictionary), 41)
        self.assertEqual(list(self.dict_path.parent.glob("*.tmp")), [])

    def test_failed_atomic_replace_keeps_previous_dictionary(self) -> None:
        self.dcg.register_term("狼", ["wolf"])
        with patch.object(Path, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.dcg.register_term("森", ["forest"])
        self.assertEqual(self.dcg.dictionary, {"狼": "vorak"})
        self.assertEqual(list(self.dict_path.parent.glob("*.tmp")), [])

    def test_generated_terms_are_deterministic_and_unique(self) -> None:
        other = DynamicConlangGenerator(DictionaryStore(Path(self.tmp.name) / "other.json"))
        for term in ["猫", "魔法陣", "ドラゴン"]:
            with self.subTest(term=term):
                word = self.dcg.register_generated_term(term)
                self.assertEqual(word, other.generate_word_from_term(term))
                self.assertRegex(word, r"^[a-z]+$")
                self.assertGreaterEqual(len(word), 4)
                self.assertEqual(self.dcg.register_generated_term(term), word)

        words = list(self.dcg.dictionary.values())
        self.assertEqual(len(words), len(set(words)))

    def test_generated_term_avoids_colliding_with_existing_word(self) -> None:
        taken = self.dcg.generate_word_from_term("猫")
        self.store.save({"別語": taken})
        self.assertNotEqual(self.dcg.register_generated_term("猫"), taken)
        self.assertEqual(self.dcg.dictionary["別語"], taken)

    def test_generated_term_rejects_empty_input(self) -> None:
        for term in ["", "   ", None, 5]:
            with self.subTest(term=term):
                with self.assertRaises(ValueError):
                    self.dcg.register_generated_term(term)
        self.assertEqual(self.dcg.dictionary, {})

    def test_invalid_registration_does_not_persist(self) -> None:
        for jp, gloss in [
            (1, ["wolf"]), (None, ["wolf"]), ([], ["wolf"]), ("", ["wolf"]),
            ("狼", "wolf"), ("狼", []), ("狼", None), ("狼", [1]), ("狼", [""]),
            ("狼", {"wolf": True}),
        ]:
            with self.subTest(jp=jp, gloss=gloss):
                with self.assertRaises(ValueError):
                    self.dcg.register_term(jp, gloss)
                self.assertEqual(self.dcg.dictionary, {})


if __name__ == "__main__":
    unittest.main()
