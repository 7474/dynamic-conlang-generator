import tempfile
import unittest
from pathlib import Path

from src.autolang.lexicon import LexiconService
from src.autolang.pipeline import GapForbiddenError, RuleBasedTextResolver, Translator, retranslate_records
from src.autolang.store import LanguageStore


class TestRuleBasedTextResolver(unittest.TestCase):
    def setUp(self) -> None:
        self.resolver = RuleBasedTextResolver()

    def test_segmentation(self) -> None:
        cases = {
            "昨日森で狼を見た": ["昨日", "森", "狼", "見る"],
            "猫が走る": ["猫", "走"],
            "竜騎士が魔法陣を描いた": ["竜騎士", "魔法陣", "描"],
            "おおかみをみた": ["おおかみ", "みた"],
            "Hello ドラゴン": ["Hello", "ドラゴン"],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.resolver.resolve(text).ordered_terms, expected)

    def test_known_terms_split_runs(self) -> None:
        resolver = RuleBasedTextResolver(known_terms={"魔法陣", "王都"})
        self.assertEqual(resolver.resolve("王都魔法陣").ordered_terms, ["王都", "魔法陣"])

    def test_markers_and_semantics(self) -> None:
        resolved = self.resolver.resolve("昨日森で狼を見た")
        self.assertTrue(resolved.semantics["past"])
        self.assertEqual(resolved.semantics["object"], "wolf")
        self.assertTrue(self.resolver.resolve("狼を見ないか").semantics["negation"])

    def test_empty_and_strict(self) -> None:
        for text in ["", "  ", "。", "、！？"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "Unsupported input"):
                    self.resolver.resolve(text)
        with self.assertRaisesRegex(ValueError, "Unsupported input"):
            RuleBasedTextResolver(strict=True).resolve("猫が走る")
        self.assertEqual(RuleBasedTextResolver(strict=True).resolve("昨日森で狼を見た").ordered_terms, ["昨日", "森", "狼", "見る"])


class TestTranslator(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"
        self.store = LanguageStore.create(self.root, "default")
        self.service = LexiconService(self.store)
        self.translator = Translator(self.service)

    def test_completion_then_dictionary_mode(self) -> None:
        first = self.translator.translate(["昨日森で狼を見た"], introduced_in="ep01")
        self.assertEqual(first["sentences"][0]["translation"], "nava sylva vorak mir na")
        self.assertEqual(first["mode_used"], "rule")
        self.assertEqual({a["term"] for a in first["added_terms"]}, {"昨日", "森", "狼", "見る"})
        self.assertTrue(all(a["status"] == "provisional" for a in first["added_terms"]))
        self.assertEqual(first["recorded"], ["tr-000001"])

        second = Translator(LexiconService(self.store)).translate(["昨日森で狼を見た"], record=False)
        self.assertEqual(second["mode_used"], "dictionary")
        self.assertEqual(second["added_terms"], [])
        self.assertEqual(second["sentences"][0]["translation"], first["sentences"][0]["translation"])

    def test_multi_sentence_request_shares_new_words(self) -> None:
        result = self.translator.translate(["猫が走る", "猫を見た"], record=False)
        self.assertEqual([a["term"] for a in result["added_terms"]].count("猫"), 1)
        forms = [s["translation"].split()[0] for s in result["sentences"]]
        self.assertEqual(forms[0], forms[1])

    def test_dictionary_only_lists_unresolved_and_writes_nothing(self) -> None:
        result = self.translator.translate(["昨日森で猫を見た"], dictionary_only=True, record=False)
        self.assertEqual(result["unresolved"], ["昨日", "森", "猫", "見る"])
        self.assertEqual(result["recorded"], [])
        self.assertEqual(LexiconService(self.store).entries, {})

    def test_dry_run_returns_candidates_without_writing(self) -> None:
        result = Translator(LexiconService(self.store, persist=False)).translate(["猫が走る"], dry_run=True)
        self.assertIn("candidates", result)
        self.assertNotIn("added_terms", result)
        self.assertEqual(LexiconService(self.store).entries, {})
        self.assertEqual(list(self.store.iter_translations()), [])

    def test_passthrough_and_markers(self) -> None:
        self.service.register("123", passthrough=True)
        self.service.register("狼", ["wolf"])
        result = self.translator.translate(["123の狼たちを見ないか"], record=False)
        translation = result["sentences"][0]["translation"]
        self.assertTrue(translation.startswith("123 vorak"))
        self.assertTrue(translation.endswith("-i ne ka"))

    def test_gap_strategies(self) -> None:
        self.service.register("狼", ["wolf"])
        self.service.register("言葉", ["word"])
        self.service.register("曲がる", ["bend"])
        self.service.set_gap("嘘", "circumlocution", ["曲がる", "言葉"])
        self.service.set_gap("海", "untranslatable")
        self.service.set_gap("神", "forbid")
        translator = Translator(self.service)

        result = translator.translate(["嘘と海と狼"], record=False)
        translation = result["sentences"][0]["translation"]
        self.assertEqual(translation.split()[:2], [self.service.entries["曲がる"].conlang, self.service.entries["言葉"].conlang])
        self.assertIn("—", translation)
        self.assertEqual({g["term"]: g["strategy"] for g in result["gaps"]}, {"嘘": "circumlocution", "海": "untranslatable"})
        self.assertEqual(result["mode_used"], "dictionary")
        self.assertEqual(LexiconService(self.store).entries["嘘"].status, "absent")

        with self.assertRaises(GapForbiddenError):
            translator.translate(["神を見た"], record=False)
        dry = translator.translate(["神を見た"], dry_run=True)
        self.assertEqual(dry["gaps"][0]["strategy"], "forbid")

    def test_circumlocution_parts_are_completed_or_placeholdered(self) -> None:
        self.service.set_gap("嘘", "circumlocution", ["曲がる", "言葉"])
        dry = Translator(self.service).translate(["嘘"], dry_run=True)
        self.assertEqual(dry["unresolved"], ["曲がる", "言葉"])
        self.assertEqual(dry["sentences"][0]["translation"], "[曲がる] [言葉]")
        live = Translator(self.service).translate(["嘘"], record=False)
        self.assertEqual({a["term"] for a in live["added_terms"]}, {"曲がる", "言葉"})

    def test_derived_language_inherits_and_records_map(self) -> None:
        self.service.register("狼", ["wolf"])
        child = LexiconService(LanguageStore.create(self.root, "old", parent_language_id="default",
                                                    derivation={"phonology_map": [["v", "w"]], "suffix_map": {}}))
        result = Translator(child).translate(["狼を見た"], record=False)
        self.assertTrue(result["sentences"][0]["translation"].startswith("worak"))
        self.assertEqual(result["added_terms"][0]["origin"], "inherited")

    def test_reproducible_across_stores(self) -> None:
        other = LexiconService(LanguageStore.create(self.root, "other"))
        a = self.translator.translate(["昨日猫を見た"], record=False)["sentences"][0]["translation"]
        b = Translator(other).translate(["昨日猫を見た"], record=False)["sentences"][0]["translation"]
        self.assertEqual(a, b)

    def test_retranslate_refreshes_records_after_revision(self) -> None:
        self.translator.translate(["昨日森で狼を見た"], introduced_in="ep01")
        self.service.confirm(introduced_in="ep01")
        self.service.revise("狼", "vorakh")
        preview = retranslate_records(self.service, dry_run=True)
        self.assertEqual(preview["changed"][0]["after"], "nava sylva vorakh mir na")
        self.assertEqual(list(self.store.iter_translations())[0].translation, "nava sylva vorak mir na")
        retranslate_records(self.service)
        record = list(self.store.iter_translations())[0]
        self.assertEqual((record.id, record.translation), ("tr-000001", "nava sylva vorakh mir na"))

    def test_empty_request_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.translator.translate([])


class TestGapPolicies(unittest.TestCase):
    """存在しない概念の方針（docs/design.md 3.10、FR-12、UC-19）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"
        self.store = LanguageStore.create(self.root, "default")
        self.service = LexiconService(self.store)

    def _source_language(self, terms: dict[str, str]) -> LexiconService:
        """借用元言語を作る。`terms` は見出し語 -> 語形。"""
        service = LexiconService(LanguageStore.create(self.root, "coastal"))
        for term, form in terms.items():
            service.register(term, [], form)
        return service

    def test_borrow_registers_the_adapted_loanword(self) -> None:
        self._source_language({"海": "mazgo"})
        self.service.design["phoneme_constraints"] = {"required": [], "forbidden": ["z"]}
        self.service.set_gap("海", "borrow", source_language="coastal", gloss=["sea"], field="nature")

        result = Translator(self.service).translate(["海を見た"], introduced_in="ep02", record=False)
        gap = result["gaps"][0]
        self.assertEqual((gap["term"], gap["strategy"], gap["source_language"]), ("海", "borrow", "coastal"))

        entries = LexiconService(self.store).entries
        loan = entries["海（coastal）"]
        self.assertEqual((loan.status, loan.origin, loan.field), ("provisional", "loan", "nature"))
        self.assertEqual(loan.etymology["loan_from"], "coastal")
        self.assertEqual(loan.etymology["steps"][0]["op"], "loan")
        self.assertEqual(loan.etymology["steps"][0]["detail"], "coastal:mazgo")
        self.assertNotIn("z", loan.conlang or "")  # 禁則音は自言語の最近音に置き換わる
        self.assertEqual(gap["rendered"], loan.conlang)
        self.assertTrue(result["sentences"][0]["translation"].startswith(loan.conlang or ""))
        # 「外来語でのみ存在する」ので absent エントリは残る
        self.assertEqual(entries["海"].status, "absent")

    def test_borrow_reuses_the_loanword_on_the_next_translation(self) -> None:
        self._source_language({"海": "mazgo"})
        self.service.set_gap("海", "borrow", source_language="coastal")
        first = Translator(self.service).translate(["海を見た"], record=False)

        second = Translator(LexiconService(self.store)).translate(["海を見た"], record=False)
        self.assertEqual(second["sentences"][0]["translation"], first["sentences"][0]["translation"])
        self.assertEqual(second["added_terms"], [])
        self.assertEqual(second["mode_used"], "dictionary")

    def test_borrow_without_a_source_word_falls_back_to_the_marker(self) -> None:
        self._source_language({})  # 借用元の言語はあるが「海」が無い
        self.service.set_gap("海", "borrow", source_language="coastal")

        result = Translator(self.service).translate(["海を見た"], record=False)
        gap = result["gaps"][0]
        self.assertEqual(gap["rendered"], "—")
        self.assertIn("coastal", gap["reason"])
        self.assertIn("—", result["sentences"][0]["translation"])

        entries = LexiconService(self.store).entries
        self.assertNotIn("海（coastal）", entries)  # 借用元でも自言語でも語を作らない
        self.assertEqual([term for term, entry in entries.items() if entry.origin == "loan"], [])
        self.assertEqual(entries["海"].status, "absent")

    def test_borrow_from_an_unknown_language_is_not_an_error(self) -> None:
        self.service.set_gap("海", "borrow", source_language="nowhere")
        result = Translator(self.service).translate(["海を見た"], record=False)
        self.assertEqual(result["gaps"][0]["rendered"], "—")
        self.assertIn("nowhere", result["gaps"][0]["reason"])
        self.assertNotIn("海（nowhere）", LexiconService(self.store).entries)

    def test_borrow_dry_run_returns_a_candidate_without_writing(self) -> None:
        self._source_language({"海": "mazgo"})
        self.service.set_gap("海", "borrow", source_language="coastal")

        result = Translator(LexiconService(self.store, persist=False)).translate(["海を見た"], dry_run=True)
        candidate = next(c for c in result["candidates"] if c["term"] == "海（coastal）")
        self.assertEqual((candidate["origin"], candidate["status"]), ("loan", "provisional"))
        self.assertEqual(result["sentences"][0]["gaps"][0]["rendered"], candidate["conlang"])
        self.assertNotIn("海（coastal）", LexiconService(self.store).entries)

    def test_uc19_absent_field_word_is_not_completed(self) -> None:
        self.service.design["absent_fields"] = {"nature": {"strategy": "untranslatable", "note": "内陸の民"}}

        result = Translator(self.service).translate(["昨日森で狼を見た"], record=False)
        self.assertEqual(result["sentences"][0]["translation"], "nava — vorak mir na")
        self.assertEqual(result["gaps"], [{"term": "森", "strategy": "untranslatable", "rendered": "—",
                                           "scope": "field", "field": "nature", "note": "内陸の民"}])
        entries = LexiconService(self.store).entries
        self.assertNotIn("森", entries)  # 欠落は補完の対象にならない
        self.assertEqual({"昨日", "狼", "見る"}, set(entries))

    def test_uc19_cleared_absent_field_is_completed_again(self) -> None:
        self.service.design["absent_fields"] = {"nature": {"strategy": "untranslatable"}}
        Translator(self.service).translate(["森を見た"], record=False)
        self.assertNotIn("森", self.service.entries)

        self.service.design["absent_fields"] = {}
        result = Translator(self.service).translate(["森を見た"], record=False)
        added = {item["term"]: item for item in result["added_terms"]}
        self.assertEqual(result["sentences"][0]["translation"], "sylva mir na")
        self.assertEqual(added["森"]["field"], "nature")  # 語族優先の生成が効いている
        self.assertEqual(added["森"]["root"], "sylva")

    def test_absent_field_can_borrow_too(self) -> None:
        self._source_language({"森": "silwa"})
        self.service.design["absent_fields"] = {"nature": {"strategy": "borrow", "source_language": "coastal"}}

        result = Translator(self.service).translate(["森を見た"], record=False)
        loan = LexiconService(self.store).entries["森（coastal）"]
        self.assertEqual(loan.origin, "loan")
        self.assertEqual(result["gaps"][0]["scope"], "field")
        self.assertTrue(result["sentences"][0]["translation"].startswith(loan.conlang or ""))

    def test_phonetic_reads_syllables_pauses_and_passthrough(self) -> None:
        self.service.register("123", passthrough=True)
        self.service.register("狼", ["wolf"])
        self.service.set_gap("海", "untranslatable")

        sentence = Translator(self.service).translate(["123の海と狼"], record=False)["sentences"][0]
        self.assertEqual(sentence["translation"], "123 — vorak")
        self.assertEqual(sentence["phonetic"], "123 | … | vo.rak")

    def test_forbidden_request_writes_nothing(self) -> None:
        self.service.set_gap("神", "forbid")
        with self.assertRaises(GapForbiddenError):
            Translator(self.service).translate(["神を見た"], introduced_in="ep01")
        # docs/design.md 7: 禁止概念を含む要求は登録も履歴保存も行わない
        self.assertEqual(set(LexiconService(self.store).entries), {"神"})
        self.assertEqual(list(self.store.iter_translations()), [])

    def test_same_input_and_dictionary_translate_identically(self) -> None:
        self._source_language({"海": "mazgo"})
        self.service.set_gap("海", "borrow", source_language="coastal")
        Translator(self.service).translate(["昨日森で海を見た"], introduced_in="ep01", record=False)

        first = Translator(LexiconService(self.store)).translate(["昨日森で海を見た"], record=False)
        second = Translator(LexiconService(self.store)).translate(["昨日森で海を見た"], record=False)
        self.assertEqual(first, second)
        self.assertEqual(first["added_terms"], [])
        self.assertEqual(first["mode_used"], "dictionary")


if __name__ == "__main__":
    unittest.main()
