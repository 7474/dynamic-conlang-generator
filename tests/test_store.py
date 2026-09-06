import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path

from src.autolang.model import Entry, TranslationRecord
from src.autolang.store import LanguageStore, validate_language_id


def add_entries_in_process(root, index):
    store = LanguageStore(Path(root), "default")

    def mutate(entries):
        for number in range(10):
            entries[f"{index}-{number}"] = Entry(conlang=f"w{index}x{number}")

    store.update_lexicon(mutate)


class TestLanguageStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"

    def test_create_language_writes_layout(self) -> None:
        store = LanguageStore.create(self.root, "vrax", name="ヴラクス語")
        self.assertTrue((self.root / "vrax" / "language.json").exists())
        self.assertTrue((self.root / "vrax" / "lexicon.json").exists())
        self.assertTrue((self.root / "vrax" / "roots.json").exists())
        self.assertEqual(store.design_versions(), [1])
        self.assertEqual(store.load_language().current_design_version, 1)
        self.assertEqual(LanguageStore.list_languages(self.root), ["vrax"])
        with self.assertRaises(ValueError):
            LanguageStore.create(self.root, "vrax")
        with self.assertRaises(ValueError):
            LanguageStore.create(self.root, "child", parent_language_id="missing")

    def test_language_id_validation(self) -> None:
        for bad in ["", "Bad", "has space", "../x", "日本語"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_language_id(bad)
        self.assertEqual(validate_language_id("old-vrax_2"), "old-vrax_2")

    def test_legacy_flat_file_reads_as_default_and_migrates_on_save(self) -> None:
        self.root.mkdir()
        (self.root / "lexicon.json").write_text(json.dumps({"狼": "vorak"}, ensure_ascii=False), encoding="utf-8")
        store = LanguageStore(self.root, "default")
        self.assertTrue(store.exists())
        self.assertTrue(store.uses_legacy_file())
        entries = store.load_lexicon()
        self.assertEqual(entries["狼"].conlang, "vorak")
        self.assertEqual(LanguageStore.list_languages(self.root), ["default"])

        entries["森"] = Entry(conlang="sylva")
        store.save_lexicon(entries)
        self.assertTrue((self.root / "default" / "lexicon.json").exists())
        self.assertFalse(store.uses_legacy_file())
        self.assertEqual(set(store.load_lexicon()), {"狼", "森"})
        # the legacy file is left in place, untouched
        self.assertEqual(json.loads((self.root / "lexicon.json").read_text(encoding="utf-8")), {"狼": "vorak"})

    def test_missing_language_loads_empty_and_builtin_design(self) -> None:
        store = LanguageStore(self.root, "nothing")
        self.assertFalse(store.exists())
        self.assertEqual(store.load_lexicon(), {})
        self.assertEqual(store.load_design()["version"], 1)
        self.assertEqual(store.design_versions(), [])

    def test_design_versions(self) -> None:
        store = LanguageStore.create(self.root, "vrax")
        version = store.save_design({"syntax": {"word_order": "SVO"}})
        self.assertEqual(version, 2)
        self.assertEqual(store.design_versions(), [1, 2])
        self.assertEqual(store.load_design()["syntax"]["word_order"], "SVO")
        self.assertEqual(store.load_design(1)["syntax"]["word_order"], "SOV")
        self.assertEqual(store.load_language().current_design_version, 2)

    def test_translations_append_and_iterate(self) -> None:
        store = LanguageStore.create(self.root, "vrax")
        for episode, text in [("ep01", "a"), ("ep01", "b"), ("第2話", "c")]:
            store.append_translation(TranslationRecord(
                id=store.next_translation_id(), language_id="vrax", design_version=1, introduced_in=episode,
                source_text=text, translation=text, phonetic=text, semantics={}, used_terms=[], added_terms=[], gaps=[], mode_used="rule"))
        self.assertEqual([r.source_text for r in store.iter_translations()], ["a", "b", "c"])
        self.assertEqual([r.id for r in store.iter_translations("ep01")], ["tr-000001", "tr-000002"])
        self.assertTrue((store.translations_dir / "第2話.jsonl").exists())

    def test_bundle_roundtrip(self) -> None:
        store = LanguageStore.create(self.root, "vrax", name="V")
        store.save_lexicon({"狼": Entry(conlang="vorak", gloss=["wolf"])})
        store.save_design({"syntax": {"word_order": "SVO"}})
        store.append_translation(TranslationRecord("tr-000001", "vrax", 2, "ep01", "x", "y", "y", {}, ["狼"], [], [], "rule"))
        bundle = store.export_bundle()

        copy = LanguageStore.import_bundle(self.root, bundle, language_id="copy")
        again = copy.export_bundle()
        for key in ("designs", "lexicon", "roots"):
            self.assertEqual(again[key], bundle[key], key)
        self.assertEqual(again["language"]["name"], "V")
        self.assertEqual(again["language"]["current_design_version"], 2)
        self.assertEqual([t["source_text"] for t in again["translations"]], ["x"])
        with self.assertRaises(ValueError):
            LanguageStore.import_bundle(self.root, bundle, language_id="copy")

    def test_concurrent_updates_do_not_lose_entries(self) -> None:
        LanguageStore.create(self.root, "default")
        context = multiprocessing.get_context("spawn")
        processes = [context.Process(target=add_entries_in_process, args=(str(self.root), i)) for i in range(4)]
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=30)
            self.assertEqual(process.exitcode, 0)
        self.assertEqual(len(LanguageStore(self.root, "default").load_lexicon()), 40)
        self.assertEqual(list((self.root / "default").glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
