import tempfile
import unittest
from pathlib import Path

from src.autolang.export import (
    etymology_note,
    export_dictionary,
    export_rows,
    export_table,
    gaps_list,
    import_entries,
    parse_import,
)
from src.autolang.lexicon import LexiconService
from src.autolang.model import Entry
from src.autolang.store import LanguageStore


class TestExport(unittest.TestCase):
    def setUp(self) -> None:
        self.entries = {
            "狼": Entry(conlang="vorak", gloss=["wolf"], pos="noun", status="canon", aliases=["おおかみ"], introduced_in="第1話",
                        etymology={"root": "vor", "steps": [{"op": "root", "form": "vor", "meaning": "wild animal"}, {"op": "affix", "form": "vorak", "detail": "beast:large"}]}),
            "城": Entry(conlang="tusi", status="provisional"),
            "海": Entry(status="absent", gap=None),
            "森": Entry(conlang="sylva", gloss=["forest"], status="canon"),
        }

    def test_default_export_is_canon_only_sorted_by_term(self) -> None:
        columns, rows = export_rows(self.entries)
        self.assertEqual(columns[:2], ["term", "conlang"])
        self.assertEqual([row[0] for row in rows], ["森", "狼"])

    def test_columns_sort_and_status(self) -> None:
        columns, rows = export_rows(self.entries, columns=["conlang", "term", "status"], sort="conlang", statuses=["canon", "provisional"])
        self.assertEqual([row[1] for row in rows], ["森", "城", "狼"])
        self.assertEqual(rows[1][2], "provisional")
        with self.assertRaises(ValueError):
            export_rows(self.entries, columns=["nope"])
        with self.assertRaises(ValueError):
            export_rows(self.entries, sort="random")

    def test_formats(self) -> None:
        csv_text = export_table(self.entries, "csv", columns=["term", "conlang", "aliases"])
        self.assertEqual(csv_text.splitlines()[0], "term,conlang,aliases")
        self.assertIn("狼,vorak,おおかみ", csv_text)
        tsv_text = export_table(self.entries, "tsv", columns=["term", "conlang"])
        self.assertIn("狼\tvorak", tsv_text)
        json_text = export_table(self.entries, "json", columns=["term", "etymology"])
        self.assertIn("＜ beast:large", json_text)
        with self.assertRaises(ValueError):
            export_table(self.entries, "xml")

    def test_etymology_note(self) -> None:
        self.assertEqual(etymology_note(self.entries["狼"]), "＜ beast:large 「wild animal」")
        self.assertEqual(etymology_note(self.entries["森"]), "")

    def test_flat_export_helper(self) -> None:
        out = export_dictionary({"狼": "vorak"}, "csv")
        self.assertEqual(out.splitlines(), ["term,conlang", "狼,vorak"])


class TestImport(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = LanguageStore.create(Path(self.tmp.name) / "dictionary", "default")
        self.service = LexiconService(self.store)

    def test_parse_formats(self) -> None:
        rows = parse_import("term,gloss,conlang\n狼,wolf,\n王都,,Vraxan\n", "csv")
        self.assertEqual(rows[1]["conlang"], "Vraxan")
        rows = parse_import('[{"term": "狼", "gloss": ["wolf"]}]', "json")
        self.assertEqual(rows[0]["gloss"], ["wolf"])
        with self.assertRaises(ValueError):
            parse_import("{}", "json")

    def test_import_dry_run_then_apply(self) -> None:
        self.service.register("狼", ["wolf"])
        rows = [
            {"term": "犬", "gloss": "dog", "pos": "noun", "field": "beast", "introduced_in": "ep00", "aliases": "いぬ"},
            {"term": "王都", "conlang": "Vraxan", "pos": "proper"},
            {"term": "123", "passthrough": "true"},
            {"term": "狼", "gloss": "wolf"},
            {"term": "", "gloss": "x"},
            {"term": "狼2", "conlang": "vorak"},
        ]
        dry = import_entries(self.service, rows, dry_run=True)
        self.assertEqual([r["result"] for r in dry], ["registered", "registered", "registered", "skipped", "error", "error"])
        self.assertEqual(set(LexiconService(self.store).entries), {"狼"})

        applied = import_entries(self.service, rows)
        self.assertEqual([r["result"] for r in applied], ["registered", "registered", "registered", "skipped", "error", "error"])
        entries = LexiconService(self.store).entries
        self.assertEqual(entries["犬"].aliases, ["いぬ"])
        self.assertEqual(entries["王都"].origin, "manual")
        self.assertTrue(entries["123"].passthrough)
        self.assertTrue(all(e.status == "canon" for e in entries.values()))

    def test_gaps_list_includes_field_gaps(self) -> None:
        self.service.set_gap("嘘", "circumlocution", ["曲がる", "言葉"], note="x")
        self.service.design["absent_fields"] = {"sea": {"strategy": "untranslatable", "note": "inland"}}
        gaps = gaps_list(self.service)
        self.assertEqual([g["scope"] for g in gaps], ["term", "field"])
        self.assertEqual(gaps[1]["field"], "sea")


if __name__ == "__main__":
    unittest.main()
