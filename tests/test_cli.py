import io
import json
import re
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

    def test_parser_arguments_match_spec(self) -> None:
        from src.autolang.cli import build_parser

        parser = build_parser()
        sub = next(a for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict))
        spec_by_name = {c["name"]: c for c in SPEC["commands"]}
        self.assertEqual(sorted(sub.choices), sorted(spec_by_name))
        for name, subparser in sub.choices.items():
            actual: list[str] = []
            for action in subparser._actions:
                if action.dest == "help":
                    continue
                if action.option_strings:
                    actual.extend(action.option_strings)
                else:
                    actual.append(action.dest + ("..." if action.nargs in ("*", "+") else ""))
            self.assertEqual(actual, spec_by_name[name]["args"], f"argument mismatch for '{name}'")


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


class TestCliWordCraft(CliCase):
    """語生成・命名・摩耗・借用・写像（docs/design.md 3.3 / 3.8 / 3.9、FR-02 / FR-11）。"""

    def setUp(self) -> None:
        super().setUp()
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")

    def test_propose_returns_candidates_and_leaves_the_lexicon_alone(self) -> None:
        before = self.dcg("export", "--format", "json")["content"]
        result = self.dcg("propose", "剣", "sword", "--n", "3")
        self.assertEqual(result["field"], "war")
        self.assertEqual(len(result["candidates"]), 3)
        for candidate in result["candidates"]:
            self.assertEqual(sorted(candidate), ["etymology", "form", "method", "note", "warnings"])
            self.assertTrue(candidate["etymology"]["steps"])
        forms = [c["form"] for c in result["candidates"]]
        self.assertEqual(len(set(forms)), 3, forms)

        self.assertIsNone(result["registered"])
        self.assertEqual(self.dcg("export", "--format", "json")["content"], before)
        self.assertEqual(self.dcg("search", "剣")["count"], 0)
        self.assertEqual([c["form"] for c in self.dcg("propose", "剣", "sword", "--n", "3")["candidates"]], forms)

    def test_propose_with_register_writes_the_first_candidate(self) -> None:
        forms = [c["form"] for c in self.dcg("propose", "剣", "sword", "--n", "2")["candidates"]]
        result = self.dcg("propose", "剣", "sword", "--n", "2", "--register", "--introduced-in", "ep02")
        entry = result["registered"]
        self.assertEqual(entry["conlang"], forms[0])
        self.assertEqual(entry["origin"], "gloss")
        self.assertEqual(entry["field"], "war")
        self.assertEqual(entry["introduced_in"], "ep02")
        self.assertEqual(self.dcg("search", "剣")["count"], 1)
        # 語根は語の登録と同じ書き込みで残る（docs/design.md 7）
        self.assertIn(entry["etymology"]["root"], [f["root"] for f in self.dcg("families")["families"]])

    def test_propose_and_register_agree_at_every_wear_level(self) -> None:
        """摩耗は 3.3-6 の手順なので `propose` の候補にも掛かること（FR-02、UC-04）。

        `propose --register` は Skills の主要な登録経路なので、同じ入力に対して
        `register` と同じ語形にならなければ摩耗規則が事実上無効になる。
        """
        design = {"wear_rules": {"levels": {"proper": 2, "basic": 1, "default": 0}}}
        path = self.work / "wear.json"
        path.write_text(json.dumps(design), encoding="utf-8")
        self.dcg("apply-design", str(path))

        # まず何も登録せずに 3 段階を出す（登録すると次の段階が衝突して 1 段階戻る）
        candidates = {
            kind: self.dcg("propose", "犬", "dog", "--n", "1", "--word-kind", kind)["candidates"][0]
            for kind in ("default", "basic", "proper")
        }
        for kind in ("basic", "proper"):
            steps = [step["op"] for step in candidates[kind]["etymology"]["steps"]]
            self.assertIn("wear", steps, f"{kind} の候補に摩耗の段階が残っていない")
        self.assertLess(len(candidates["proper"]["form"]), len(candidates["default"]["form"]),
                        "摩耗度を上げても短くならない")

        # 同じ辞書状態なら propose の候補と register の語形が一致すること
        for kind in ("default", "basic", "proper"):
            term = f"犬-{kind}"
            expected = self.dcg("propose", term, "dog", "--n", "1", "--word-kind", kind)["candidates"][0]["form"]
            entry = self.dcg("register", term, "dog", "--word-kind", kind)["entry"]
            self.assertEqual(entry["conlang"], expected, f"{kind} で propose と register が食い違う")

    def test_propose_method_limits_the_generation_path(self) -> None:
        compound = self.dcg("propose", "竜騎士", "dragon", "knight", "--method", "compound", "--n", "1")
        self.assertEqual(compound["candidates"][0]["form"], "Vrax-kenor")
        self.assertEqual(compound["candidates"][0]["method"], "compound")
        stem = self.dcg("propose", "竜騎士", "dragon", "knight", "--method", "stem", "--n", "1")
        self.assertNotEqual(stem["candidates"][0]["method"], "compound")

    def test_coin_name_builds_a_pattern_and_keeps_the_wear_steps(self) -> None:
        args = ("coin-name", "place", "--parts", "ash;forest", "--origin", "灰の森", "--n", "2")
        result = self.dcg(*args)
        self.assertEqual(result["kind"], "place")
        self.assertEqual(result["pattern"], "descriptive")
        # 構成語は 3.3 の経路で解決される。"forest" は組み込みの種語彙、"ash" は
        # 語根から作られる（英語グロスのローマ字化ではない、docs/design.md 3.3-2）。
        self.assertEqual(result["parts"][1], "sylva")
        self.assertNotIn("ash", result["parts"][0])
        steps = result["candidates"][0]["etymology"]["steps"]
        self.assertEqual(steps[0]["op"], "compound")
        self.assertIn("wear", [step["op"] for step in steps])  # 固有名詞の摩耗（3.8-4）
        self.assertTrue(result["candidates"][0]["form"][:1].isupper())
        self.assertEqual(result, self.dcg(*args))
        self.assertEqual(self.dcg("search", "灰森")["count"], 0)

    def test_coin_name_registers_a_proper_noun(self) -> None:
        result = self.dcg("coin-name", "place", "--parts", "ash;forest", "--origin", "灰の森",
                          "--register", "--term", "灰森", "--introduced-in", "ep03")
        entry = result["registered"]
        self.assertEqual(entry["pos"], "proper")
        self.assertEqual(entry["conlang"], result["candidates"][0]["form"])
        self.assertEqual(entry["gloss"], ["ash", "forest"])
        self.assertEqual(entry["note"], "灰の森")
        self.assertEqual(self.dcg("search", "灰森")["results"][0]["conlang"], entry["conlang"])

        # 3.8-2: 未登録の構成語は provisional で補完され、語源から辿れる
        for part, form in zip(result["gloss"], result["parts"]):
            found = self.dcg("search", part)["results"]
            self.assertEqual([row["conlang"] for row in found if row["term"] == part], [form], part)
            self.assertEqual([row["status"] for row in found if row["term"] == part], ["provisional"], part)
        self.assertIn(result["parts"][1], entry["etymology"]["steps"][0]["form"])

    def test_coin_name_without_register_writes_nothing(self) -> None:
        before = self.dcg("search", "")["count"]
        self.dcg("coin-name", "person", "--parts", "iron;friend", "--origin", "鉄の友")
        self.assertEqual(self.dcg("search", "")["count"], before, "--register なしで辞書が変わった")

    def test_wear_follows_the_design_levels(self) -> None:
        worn = self.dcg("wear", "vorakan", "--level", "2")
        self.assertEqual(worn["worn"], "vokan")
        self.assertEqual([step["op"] for step in worn["steps"]], ["wear", "wear"])
        self.assertEqual(worn, self.dcg("wear", "vorakan", "--level", "2"))
        self.assertEqual(self.dcg("wear", "vorakan")["worn"], "vorakan")  # default は摩耗しない
        self.assertEqual(self.dcg("wear", "vorakan", "--kind", "proper")["worn"], "vokan")
        self.assertEqual(self.dcg("wear", "vorakan", "--kind", "basic")["worn"], "vorkan")

    def test_borrow_adapts_the_source_word(self) -> None:
        loan = self.dcg("borrow", "kaffee", "--from", "german")
        self.assertEqual(loan["source_language"], "german")
        self.assertEqual(loan["source_form"], "kaffee")
        self.assertEqual(loan["steps"][0]["op"], "loan")
        self.assertEqual(loan["steps"][0]["detail"], "german:kaffee")
        self.assertEqual(loan, self.dcg("borrow", "kaffee", "--from", "german"))
        self.assertEqual(self.dcg("search", "珈琲")["count"], 0)

        registered = self.dcg("borrow", "kaffee", "--from", "german", "--term", "珈琲", "--register")["registered"]
        self.assertEqual(registered["conlang"], loan["form"])
        self.assertEqual(registered["origin"], "loan")
        self.assertEqual(registered["status"], "provisional")
        self.assertEqual(registered["etymology"]["loan_from"], "german")
        self.assertEqual(self.dcg("search", "珈琲")["count"], 1)

    def test_preview_does_not_save_the_design(self) -> None:
        versions = self.dcg("design")["versions"]
        result = self.dcg("preview", "--gloss", "wolf;forest", "--n", "2")
        self.assertEqual([sample["gloss"] for sample in result["samples"]], ["wolf", "forest"])
        self.assertEqual([sample["field"] for sample in result["samples"]], ["beast", "nature"])
        self.assertEqual(result["design"]["version"], 1)
        self.assertEqual(self.dcg("design")["versions"], versions)
        self.assertEqual(result, self.dcg("preview", "--gloss", "wolf;forest", "--n", "2"))

    def test_families_lists_roots_and_their_members(self) -> None:
        self.dcg("register", "犬", "dog")
        families = self.dcg("families")["families"]
        beast = next(family for family in families if family["root"] == "vorak")
        self.assertEqual(beast["field"], "beast")
        self.assertEqual(sorted(member["term"] for member in beast["members"]), ["犬", "狼"])
        self.assertEqual(self.dcg("search", "犬")["results"][0]["root"], "vorak")  # 語族を共有する
        filtered = self.dcg("families", "--field", "beast")["families"]
        self.assertTrue(all(family["field"] == "beast" for family in filtered))
        self.assertEqual(len(filtered), 1)

    def test_grammar_returns_the_word_order_and_markers(self) -> None:
        grammar = self.dcg("grammar")["grammar"]
        self.assertEqual(grammar["word_order"], "SOV")
        self.assertEqual(grammar["sentence_frame"], "time location subject object verb")
        self.assertEqual(grammar["markers"], {"past": "na", "negation": "ne", "question": "ka", "plural": "-i"})
        self.assertEqual(grammar["gap_marker"], "—")

    def test_speech_sends_the_pronunciation_guide(self) -> None:
        spoken = self.dcg("speech", "vorak", "--out", str(self.work / "a.wav"), "--voice", "alto")
        self.assertEqual(spoken["phonetic"], "vo.rak")
        self.assertEqual(spoken["guide"], "vo.ɾak")
        self.assertEqual(spoken["engine_used"], "local")
        silent = self.dcg("speech", "vorak", "--out", str(self.work / "b.wav"), "--no-guide")
        self.assertEqual(silent["guide"], "")
        self.assertEqual(silent["phonetic"], "vo.rak")


class TestCliLanguageWork(CliCase):
    """派生言語・検索・見直し・辞書サイト（docs/design.md 3.4 / 3.7、FR-01 / FR-06 / FR-08）。"""

    def test_derive_language_maps_only_canon_words_and_inherit_is_idempotent(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("register", "城", "--status", "provisional")
        created = self.dcg("derive-language", "--id", "old", "--parent", "default", "--phonology", "v>w",
                           "--suffix", "in>en", "--inherit")
        self.assertEqual(created["created"]["parent_language_id"], "default")
        self.assertEqual(created["derivation"], {"phonology_map": [["v", "w"]], "suffix_map": {"in": "en"}})
        self.assertEqual([item["term"] for item in created["inherited"]], ["狼"])  # provisional の 城 は写さない
        self.assertEqual(created["inherited"][0]["conlang"], "worak")

        inherited = self.dcg("search", "狼", language="old")["results"][0]
        self.assertEqual(inherited["conlang"], "worak")
        self.assertEqual(inherited["origin"], "inherited")
        self.assertEqual(inherited["status"], "provisional")
        self.assertEqual(self.dcg("map", "vorak", language="old"),
                         {"form": "vorak", "mapped": "worak", "parent_language_id": "default"})

        again = self.dcg("inherit", language="old")  # 2 回目は増えない（docs/design.md 3.7-5）
        self.assertEqual(again["inherited"], [])
        self.assertEqual(again["count"], 0)
        self.assertEqual(self.dcg("search", "wor", language="old")["count"], 1)

        self.dcg("confirm", "城", language="default")
        dry = self.dcg("inherit", "--dry-run", language="old")
        self.assertEqual([item["term"] for item in dry["inherited"]], ["城"])
        self.assertEqual(self.dcg("search", "城", language="old")["count"], 0)  # --dry-run は書かない

    def test_derive_language_uses_a_proposed_derivation_when_none_is_given(self) -> None:
        self.dcg("create-language", "--id", "default")
        proposed = self.dcg("propose-derivation", "--parent", "default")
        self.assertEqual(proposed["parent_language_id"], "default")
        self.assertEqual(proposed["mode_used"], "fallback")
        self.assertTrue(proposed["derivation"]["phonology_map"])
        created = self.dcg("derive-language", "--id", "young", "--parent", "default")
        self.assertEqual(created["derivation"], proposed["derivation"])
        self.assertEqual(created["inherited"], [])

    def test_search_hits_aliases_and_narrows_down(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf", "--introduced-in", "ep01")
        self.dcg("alias", "狼", "おおかみ")
        self.dcg("register", "犬", "dog", "--status", "provisional", "--introduced-in", "ep02")

        alias_hit = self.dcg("search", "おおかみ")
        self.assertEqual(alias_hit["count"], 1)
        self.assertEqual(alias_hit["results"][0]["term"], "狼")  # 返るのは現行エントリ
        self.assertEqual(alias_hit["results"][0]["matched"], "alias")

        self.assertEqual(self.dcg("search", "o")["count"], 2)
        self.assertEqual([r["term"] for r in self.dcg("search", "o", "--status", "provisional")["results"]], ["犬"])
        self.assertEqual([r["term"] for r in self.dcg("search", "o", "--introduced-in", "ep01")["results"]], ["狼"])
        self.assertEqual(self.dcg("search", "o", "--limit", "1")["count"], 1)
        self.assertEqual(self.dcg("search", "o", "--field", "nature")["count"], 0)
        self.assertEqual(self.dcg("search", "o", "--root", "vorak")["count"], 2)

    def test_review_and_apply_review_round_trip(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "灯", "--conlang", "mirak", "--field", "nature")
        self.dcg("register", "鏡", "--conlang", "mirek", "--field", "war")

        review = self.dcg("review")
        self.assertEqual(review["mode_used"], "fallback")
        suggested = {item["term"]: item["suggested"] for item in review["suggestions"]}
        self.assertEqual(sorted(suggested), ["灯", "鏡"])
        self.assertTrue(all(item["reason"] for item in review["suggestions"]))
        self.assertEqual(self.dcg("review", "--field", "war")["count"], 0)  # 語族外の相手が居ない

        path = self.work / "review.json"
        path.write_text(json.dumps(review, ensure_ascii=False), encoding="utf-8")
        dry = self.dcg("apply-review", str(path), "--dry-run")
        self.assertTrue(dry["dry_run"])
        self.assertEqual(sorted(item["term"] for item in dry["applied"]), ["灯", "鏡"])
        self.assertEqual(self.dcg("search", "灯")["results"][0]["conlang"], "mirak")  # まだ書いていない

        applied = self.dcg("apply-review", str(path))
        self.assertFalse(applied["dry_run"])
        self.assertEqual(applied["skipped"], [])
        row = self.dcg("search", "灯")["results"][0]
        self.assertEqual(row["conlang"], suggested["灯"])
        self.assertIn("mirak", row["aliases"])  # 旧形は別名に残る
        self.assertEqual([item["reason"] for item in self.dcg("apply-review", str(path))["skipped"]],
                         ["変更なし", "変更なし"])  # 2 回目は何も起きない

    def test_apply_review_keeps_locked_entries(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("lock", "狼")
        path = self.work / "locked.json"
        path.write_text(json.dumps([{"term": "狼", "current": "vorak", "suggested": "vorek", "reason": "test"}],
                                   ensure_ascii=False), encoding="utf-8")
        result = self.dcg("apply-review", str(path))
        self.assertEqual(result["applied"], [])
        self.assertEqual(result["skipped"][0]["reason"], "locked のため対象外")
        self.assertEqual(self.dcg("search", "狼")["results"][0]["conlang"], "vorak")

    def test_site_writes_the_pages_of_every_language(self) -> None:
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("translate", "狼を見た", "--introduced-in", "ep01")
        self.dcg("create-language", "--id", "old", "--parent", "default")

        out = self.work / "site"
        result = self.dcg("site", "--out", str(out))
        self.assertEqual(result["out"], str(out))
        self.assertTrue((out / "index.html").exists())
        for name in ("index.html", "etymology.html", "families.html", "gaps.html", "grammar.html",
                     "translations.html", "lexicon.json"):
            self.assertTrue((out / "default" / name).exists(), name)
        self.assertEqual(result["files"], [str(path) for path in result["files"] if Path(path).exists()])
        self.assertFalse((out / "old").exists())

        every = self.dcg("site", "--out", str(self.work / "all"), "--all-languages")
        self.assertTrue((self.work / "all" / "old" / "index.html").exists())
        self.assertGreater(len(every["files"]), len(result["files"]))

    def test_site_links_audio_that_lives_under_the_output(self) -> None:
        """CI が作った wav を訳文ページから再生できること（docs/design.md 3.5-5、FR-05）。"""
        self.dcg("create-language", "--id", "default")
        self.dcg("register", "狼", "wolf")
        self.dcg("translate", "狼を見た", "--introduced-in", "ep01")
        self.dcg("confirm", "--introduced-in", "ep01")

        out = self.work / "site"
        speech = out / "default" / "speech"
        speech.mkdir(parents=True)
        self.dcg("speech", "vorak", "--engine", "local", "--out", str(speech / "tr-000001.wav"))

        # 音声を渡さなければ再生要素は出ない
        bare = self.dcg("site", "--out", str(out))
        self.assertEqual(bare["audio"], 0)
        self.assertNotIn("<audio", (out / "default" / "translations.html").read_text(encoding="utf-8"))

        result = self.dcg("site", "--out", str(out), "--audio-dir", str(out))
        self.assertEqual(result["audio"], 1)
        page = (out / "default" / "translations.html").read_text(encoding="utf-8")
        sources = re.findall(r'<audio[^>]*src="([^"]+)"', page)
        self.assertEqual(sources, ["speech/tr-000001.wav"])
        # ページからの相対パスとして実際に辿れること（Pages で再生できる形）
        self.assertTrue((out / "default" / sources[0]).exists())

        # 出力先の外の音声は配信されないので拒否する
        outside = self.work / "elsewhere"
        outside.mkdir()
        error = self.dcg("site", "--out", str(out), "--audio-dir", str(outside), expect=1)
        self.assertIn("must live under", error["error"])
        missing = self.dcg("site", "--out", str(out), "--audio-dir", str(self.work / "nope"), expect=1)
        self.assertIn("does not exist", missing["error"])

    def test_multi_language_without_default_and_confirm_all(self) -> None:
        """Issue #9 / #10: default 言語を作らない複数言語運用・confirm --all・inherit のメタデータ継承。"""
        self.dcg("create-language", "--id", "selva", "--name", "翠響語")
        self.dcg("register", "光", "light", "--pos", "noun", "--field", "sacred", "--note", "共鳴の光", language="selva")
        self.dcg("register", "槍", "spear", "--pos", "noun", "--field", "war", language="selva")
        derived = self.dcg(
            "derive-language",
            "--id", "proto_selva",
            "--name", "始原共鳴語",
            "--parent", "selva",
            "--phonology", "s>sh;a>aa",
            "--inherit",
            "--historical-relation", "ancestor",
        )
        self.assertEqual(derived["created"]["historical_relation"], "ancestor")
        self.assertEqual(derived["count"], 2)

        # confirm --all で introduced_in="" の継承語を一括確定できること
        confirmed = self.dcg("confirm", "--all", language="proto_selva")
        self.assertEqual(sorted(confirmed["confirmed"]), ["光", "槍"])

        # 親言語の gloss / pos / field / note / 写像語根が継承されていること
        entry = self.dcg("search", "光", language="proto_selva")["results"][0]
        self.assertEqual(entry["gloss"], ["light"])
        self.assertEqual(entry["pos"], "noun")
        self.assertEqual(entry["field"], "sacred")
        self.assertEqual(entry["note"], "共鳴の光")
        self.assertTrue(entry["root"])

        # default 言語が存在しなくても --all-languages で site と lint が通ること
        site_out = self.work / "multi_site"
        built = self.dcg("site", "--all-languages", "--out", str(site_out))
        self.assertEqual(built["languages"], ["proto_selva", "selva"])
        self.assertTrue((site_out / "proto_selva" / "index.html").is_file())
        self.assertTrue(self.dcg("lint", "--all-languages")["ok"])

    def test_translate_notes_and_manuscript_lint(self) -> None:
        """Issue #11: translate の意訳・演出注記保存と lint --manuscript の原稿照合。"""
        self.dcg("create-language", "--id", "selva", "--name", "翠響語")
        self.dcg("register", "私", "i", "--conlang", "ramel", "--pos", "pron", language="selva")
        self.dcg("register", "人柱", "pillar", "--conlang", "Rassovel", "--pos", "proper", language="selva")
        self.dcg(
            "translate",
            "私 は 人柱 で は ない",
            "--dictionary-only",
            "--introduced-in", "第1話",
            "--natural", "私は『人柱』なんかじゃない！",
            "--context-note", "魔導具誤訳：当該物品ハ規格外デス",
            language="selva",
        )

        ms_path = self.work / "ep01.md"
        ms_path.write_text("# 第1話\n「《ramel Rassovel ne》！」\n|戦槌《ポールハンマー》を担ぐ。\n", encoding="utf-8")
        checked = self.dcg("lint", "--all-languages", "--manuscript", str(ms_path))
        self.assertTrue(checked["ok"])
        self.assertEqual(checked["manuscripts"]["phrase_count"], 1)
        self.assertEqual(checked["manuscripts"]["phrases"][0]["recorded_id"], "tr-000001")

        bad_ms = self.work / "ep02.md"
        bad_ms.write_text("「《ramel unknownword》！」\n", encoding="utf-8")
        failed = self.dcg("lint", "--all-languages", "--manuscript", str(bad_ms), expect=2)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["manuscripts"]["unknown_tokens"][0]["token"], "unknownword")

    def test_site_isolates_audio_per_language_and_orders_mp3_before_wav(self) -> None:
        """複数言語が同じ tr-000001 を持っても衝突せず、MP3 を WAV より優先する。"""
        for lang_id, lang_name in (("alpha", "アルファ語"), ("beta", "ベータ語"), ("gamma", "ガンマ語")):
            self.dcg("create-language", "--id", lang_id, "--name", lang_name)
            self.dcg("--language", lang_id, "register", "狼", "wolf")
            self.dcg("--language", lang_id, "translate", "狼を見た", "--introduced-in", "ep01")
            self.dcg("--language", lang_id, "confirm", "--introduced-in", "ep01")

        out = self.work / "multi_site_audio"
        alpha_speech = out / "alpha" / "speech"
        beta_speech = out / "beta" / "speech"
        alpha_speech.mkdir(parents=True)
        beta_speech.mkdir(parents=True)
        self.dcg("speech", "vorak", "--engine", "local", "--out", str(alpha_speech / "tr-000001.wav"))
        (alpha_speech / "tr-000001.mp3").write_bytes(b"ID3fake-mp3")
        self.dcg("speech", "kora", "--engine", "local", "--out", str(beta_speech / "tr-000001.wav"))

        result = self.dcg("site", "--out", str(out), "--all-languages", "--audio-dir", str(out))
        self.assertEqual(result["audio"], 2)

        alpha_page = (out / "alpha" / "translations.html").read_text(encoding="utf-8")
        beta_page = (out / "beta" / "translations.html").read_text(encoding="utf-8")
        gamma_page = (out / "gamma" / "translations.html").read_text(encoding="utf-8")

        self.assertIn(
            '<audio controls preload="metadata">'
            '<source src="speech/tr-000001.mp3" type="audio/mpeg">'
            '<source src="speech/tr-000001.wav" type="audio/wav">'
            "</audio>",
            alpha_page,
        )
        self.assertIn('<audio controls preload="metadata" src="speech/tr-000001.wav"></audio>', beta_page)
        self.assertNotIn("../alpha/speech/", beta_page)
        self.assertNotIn("<audio", gamma_page)


if __name__ == "__main__":
    unittest.main()
