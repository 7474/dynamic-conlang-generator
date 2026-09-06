import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from src.autolang.cli import main, run

SPEC = json.loads((Path(__file__).resolve().parents[1] / "specs" / "cli.json").read_text(encoding="utf-8"))


class CliCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.root = self.work / "dictionary"
        # LLM 経路を止めて決定的な fallback だけを見る（docs/design.md 3.4、NFR-01）。
        env = patch.dict(os.environ, {"DCG_API_KEY_ENV": "OPENAI_API_KEY", "OPENAI_API_KEY": ""}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def dcg(self, *args: str, expect: int = 0, language: str | None = None) -> dict:
        argv = ["--root", str(self.root)]
        if language:
            argv += ["--language", language]
        code, payload = run(argv + list(args))
        self.assertEqual(code, expect, payload)
        return payload


class TestCliContract(CliCase):
    """Every command in specs/cli.json runs and returns at least the declared keys."""

    def test_every_command_matches_the_spec(self) -> None:
        self.dcg("create-language", "--id", "default")
        (self.work / "design.json").write_text(json.dumps({"syntax": {"word_order": "SVO"}}), encoding="utf-8")
        (self.work / "terms.csv").write_text("term,gloss\n森,forest\n", encoding="utf-8")
        self.dcg("register", "狼", "wolf", "--introduced-in", "ep01")
        self.dcg("register", "城", "--status", "provisional", "--introduced-in", "ep01")
        self.dcg("translate", "狼を見た", "--introduced-in", "ep01")
        self.dcg("export-language", "--out", str(self.work / "bundle.json"))
        (self.work / "review.json").write_text(
            json.dumps({"suggestions": [{"term": "狼", "current": "vorakh", "suggested": "vorakhu", "reason": "sample"}]},
                       ensure_ascii=False), encoding="utf-8")
        samples = {
            "list-languages": [],
            "create-language": ["--id", "second"],
            "design": [],
            "apply-design": [str(self.work / "design.json")],
            "lint": ["--allow-provisional"],
            "translate": ["狼を見た", "--no-record"],
            "register": ["森", "forest"],
            "confirm": ["城"],
            "reject": ["--introduced-in", "none"],
            "revise": ["狼", "vorakh"],
            "deprecate": ["森"],
            "lock": ["狼"],
            "alias": ["狼", "おおかみ"],
            "set-gap": ["海", "--strategy", "untranslatable"],
            "gaps": [],
            "clear-gap": ["海"],
            "export": ["--format", "tsv"],
            "import": [str(self.work / "terms.csv"), "--dry-run"],
            "export-language": [],
            "import-language": [str(self.work / "bundle.json"), "--as", "copy"],
            "retranslate": ["--dry-run"],
            "impact": ["狼"],
            "derive": ["vrax", "clan"],
            "translate-semantics": ['{"object": "wolf", "past": true}'],
            "analyze": ["昨日森で狼を見た"],
            "speech": ["vorak", "--out", str(self.work / "s.wav")],
            "propose": ["剣", "sword", "--n", "2"],
            "coin-name": ["place", "--parts", "ash;forest", "--origin", "灰の森"],
            "wear": ["vorakan", "--level", "2"],
            "borrow": ["kaffee", "--from", "german"],
            "map": ["vorak"],
            "preview": ["--gloss", "wolf;forest", "--n", "2"],
            "families": [],
            "derive-language": ["--id", "child", "--parent", "default", "--phonology", "v>w", "--inherit"],
            "inherit": ["--dry-run"],
            "search": ["狼"],
            "propose-derivation": ["--parent", "default"],
            "review": [],
            "apply-review": [str(self.work / "review.json"), "--dry-run"],
            "grammar": [],
            "site": ["--out", str(self.work / "site")],
        }
        names = [c["name"] for c in SPEC["commands"]]
        self.assertEqual(sorted(names), sorted(samples), "spec and test samples must list the same commands")
        for command in SPEC["commands"]:
            with self.subTest(command=command["name"]):
                payload = self.dcg(command["name"], *samples[command["name"]])
                self.assertTrue(set(command["output_keys"]).issubset(payload), f"missing keys in {payload.keys()}")


class TestCliBehaviour(CliCase):
    def test_legacy_flat_file_workflow(self) -> None:
        self.root.mkdir()
        (self.root / "lexicon.json").write_text(json.dumps({"狼": "vorak", "森": "sylva"}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.dcg("list-languages")["languages"], ["default"])

        result = self.dcg("translate", "昨日森で狼を見た", "竜騎士が城を守った", "--introduced-in", "ep01")
        self.assertEqual(result["mode_used"], "rule")
        self.assertEqual(result["sentences"][0]["translation"], "nava sylva vorak mir na")
        self.assertEqual(result["recorded"], ["tr-000001", "tr-000002"])
        self.assertTrue((self.root / "default" / "lexicon.json").exists())

        again = self.dcg("translate", "昨日森で狼を見た", "--dictionary-only", "--no-record")
        self.assertEqual(again["mode_used"], "dictionary")

        lint = self.dcg("lint", expect=2)
        self.assertEqual({e["check"] for e in lint["reports"][0]["errors"]}, {"provisional"})
        self.assertEqual(sorted(self.dcg("confirm", "--introduced-in", "ep01")["confirmed"]), ["城", "守", "昨日", "竜騎士", "見る"])
        self.assertTrue(self.dcg("lint")["ok"])

    def test_gap_workflow(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("set-gap", "海", "--strategy", "untranslatable", "--gloss", "sea")
        self.dcg("set-gap", "神", "--strategy", "forbid")
        result = self.dcg("translate", "海と狼", "--no-record")
        self.assertEqual(result["sentences"][0]["translation"], "— vorak")
        error = self.dcg("translate", "神を見た", "--no-record", expect=1)
        self.assertIn("forbidden", error["error"])
        self.assertEqual(error["gaps"][0]["term"], "神")
        dry = self.dcg("translate", "神を見た", "--dry-run")
        self.assertEqual(dry["gaps"][0]["strategy"], "forbid")
        self.assertEqual([g["term"] for g in self.dcg("gaps")["gaps"]], ["海", "神"])

    def test_derived_language_and_bundle_roundtrip(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("create-language", "--id", "old", "--parent", "default")
        info_path = self.root / "old" / "language.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info["derivation"] = {"phonology_map": [["v", "w"]], "suffix_map": {}}
        info_path.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        result = self.dcg("translate", "狼", "--no-record", language="old")
        self.assertEqual(result["sentences"][0]["translation"], "worak")
        self.assertEqual(result["added_terms"][0]["origin"], "inherited")

        bundle_path = self.work / "old.json"
        self.dcg("export-language", "--out", str(bundle_path), language="old")
        self.dcg("import-language", str(bundle_path), "--as", "old-copy")
        a = self.dcg("export-language", language="old")
        b = self.dcg("export-language", language="old-copy")
        self.assertEqual(a["lexicon"], b["lexicon"])

    def test_import_and_export_options(self) -> None:
        self.dcg("create-language", "--id", "default")
        csv_path = self.work / "terms.csv"
        csv_path.write_text("term,gloss,pos,field,conlang,introduced_in,aliases,passthrough,note\n犬,dog,noun,beast,,ep00,いぬ,,\n王都,,proper,,Vraxan,ep00,,,\n", encoding="utf-8")
        self.assertEqual(self.dcg("import", str(csv_path), "--dry-run")["summary"], {"registered": 2, "skipped": 0, "error": 0})
        self.assertEqual(self.dcg("import", str(csv_path))["summary"]["registered"], 2)
        export = self.dcg("export", "--format", "tsv", "--columns", "term,conlang,aliases", "--sort", "conlang")
        self.assertEqual(export["content"].splitlines()[0], "term\tconlang\taliases")
        self.assertIn("犬", export["content"])
        written = self.dcg("export", "--out", str(self.work / "out.csv"))
        self.assertEqual(written["rows"], 2)

    def test_language_id_can_be_required(self) -> None:
        self.dcg("create-language", "--id", "default")
        with patch.dict(os.environ, {"DCG_REQUIRE_LANGUAGE_ID": "1"}):
            error = self.dcg("gaps", expect=1)
            self.assertIn("language_id is required", error["error"])
            self.assertEqual(self.dcg("gaps", language="default")["gaps"], [])

    def test_errors_are_json_with_exit_code_one(self) -> None:
        error = self.dcg("gaps", expect=1)
        self.assertIn("does not exist", error["error"])
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.assertIn("already in use", self.dcg("register", "犬", "--conlang", "vorak", expect=1)["error"])

    def test_main_prints_json(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--root", str(self.root), "list-languages"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["languages"], [])


if __name__ == "__main__":
    unittest.main()
