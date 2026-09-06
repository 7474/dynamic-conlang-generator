import json
import unittest

from src.autolang.model import Entry, Gap, alias_index, conlang_index, dump_lexicon, is_legacy_lexicon, parse_lexicon


class TestEntry(unittest.TestCase):
    def test_roundtrip_keeps_every_field(self) -> None:
        entry = Entry(conlang="vorak", gloss=["wolf"], pos="noun", field="beast", origin="gloss", status="canon",
                      locked=True, aliases=["おおかみ"], etymology={"root": "vor", "steps": [{"op": "root", "form": "vor"}], "loan_from": None},
                      introduced_in="第1話", design_version=2, note="n")
        again = Entry.from_dict(json.loads(json.dumps(entry.to_dict())))
        self.assertEqual(again, entry)

    def test_tolerant_input_and_defaults(self) -> None:
        entry = Entry.from_dict({"conlang": "x"})
        self.assertEqual((entry.status, entry.origin, entry.gloss, entry.aliases, entry.design_version), ("canon", "manual", [], [], 1))
        self.assertTrue(entry.created_at.endswith("Z"))

    def test_problems(self) -> None:
        cases = {
            "absent-with-form": Entry(conlang="x", status="absent", gap=Gap("untranslatable")),
            "absent-without-gap": Entry(status="absent"),
            "no-form": Entry(),
            "passthrough-with-form": Entry(conlang="x", passthrough=True),
            "bad-status": Entry(conlang="x", status="weird"),
            "bad-origin": Entry(conlang="x", origin="weird"),
            "gap-on-word": Entry(conlang="x", gap=Gap("forbid")),
            "bad-circumlocution": Entry(status="absent", gap=Gap("circumlocution")),
            "bad-borrow": Entry(status="absent", gap=Gap("borrow")),
            "bad-etymology": Entry(conlang="x", etymology={"steps": [{"op": "magic"}]}),
        }
        for name, entry in cases.items():
            with self.subTest(name=name):
                self.assertTrue(entry.problems(name))
        self.assertEqual(Entry(conlang="x").problems("ok"), [])
        self.assertEqual(Entry(passthrough=True).problems("ok"), [])
        self.assertEqual(Entry(status="absent", gap=Gap("circumlocution", ["a"])).problems("ok"), [])


class TestLexiconFiles(unittest.TestCase):
    def test_legacy_flat_file_is_detected_and_parsed(self) -> None:
        text = json.dumps({"狼": "vorak", "森": "sylva"}, ensure_ascii=False)
        self.assertTrue(is_legacy_lexicon(json.loads(text)))
        language_id, entries = parse_lexicon(text)
        self.assertIsNone(language_id)
        self.assertEqual(entries["狼"].conlang, "vorak")
        self.assertEqual((entries["狼"].status, entries["狼"].origin), ("canon", "manual"))

    def test_dump_is_one_entry_per_line_sorted(self) -> None:
        text = dump_lexicon("default", {"狼": Entry(conlang="vorak"), "森": Entry(conlang="sylva")})
        lines = text.splitlines()
        self.assertEqual(lines[1], '  "language_id": "default",')
        body = [line for line in lines if line.startswith("    ")]
        self.assertEqual(len(body), 2)
        self.assertLess(body[0].index("森"), 10)  # sorted: 森 (U+68EE) before 狼 (U+72FC)
        language_id, entries = parse_lexicon(text)
        self.assertEqual(language_id, "default")
        self.assertEqual(entries["森"].conlang, "sylva")

    def test_indexes(self) -> None:
        entries = {"狼": Entry(conlang="vorak", aliases=["おおかみ"]), "犬": Entry(conlang="Vorak")}
        self.assertEqual(alias_index(entries)["おおかみ"], "狼")
        self.assertEqual(sorted(conlang_index(entries)["vorak"]), sorted(["狼", "犬"]))

    def test_rejects_non_object(self) -> None:
        with self.assertRaises(ValueError):
            parse_lexicon("[1, 2]")


if __name__ == "__main__":
    unittest.main()
