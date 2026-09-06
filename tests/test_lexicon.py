import json
import tempfile
import unittest
from pathlib import Path

from src.autolang.lexicon import LexiconService
from src.autolang.model import Entry
from src.autolang.store import LanguageStore


class TestLexiconService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"
        self.store = LanguageStore.create(self.root, "default")
        self.service = LexiconService(self.store)

    def reload(self) -> LexiconService:
        return LexiconService(self.store)

    def test_register_from_gloss_and_compound(self) -> None:
        wolf = self.service.register("狼", ["wolf"], introduced_in="第1話")
        self.assertEqual((wolf.conlang, wolf.origin, wolf.status, wolf.field), ("vorak", "gloss", "canon", "beast"))
        self.assertEqual(wolf.etymology["steps"][0]["op"], "root")
        rider = self.service.register("竜騎士", ["dragon", "knight"])
        self.assertEqual(rider.conlang, "Vrax-kenor")
        self.assertEqual(rider.etymology["steps"][0]["op"], "compound")
        self.assertEqual(self.reload().find("狼")[1].conlang, "vorak")
        # re-registering returns the stored entry unchanged
        self.assertEqual(self.service.register("狼", ["dragon"]).conlang, "vorak")

    def test_manual_form_and_uniqueness(self) -> None:
        self.service.register("狼", ["wolf"])
        with self.assertRaisesRegex(ValueError, "already in use"):
            self.service.register("犬", conlang="vorak")
        entry = self.service.register("王都", conlang="Vraxan", pos="proper")
        self.assertEqual((entry.origin, entry.etymology), ("manual", None))

    def test_generated_forms_avoid_collisions_and_reserved(self) -> None:
        base = self.service.generator.generate_word_from_term("猫")
        self.service.register("別語", conlang=base)
        cat = self.service.register("猫")
        self.assertNotEqual(cat.conlang, base)
        self.assertEqual((cat.origin, cat.status), ("synthetic", "canon"))

        store = LanguageStore.create(self.root, "reserved", design={"reserved_forms": ["vorak"]})
        service = LexiconService(store)
        self.assertNotEqual(service.register("狼", ["wolf"]).conlang, "vorak")

    def test_synthetic_forms_are_reproducible_across_languages(self) -> None:
        other = LexiconService(LanguageStore.create(self.root, "other"))
        self.assertEqual(self.service.register("魔法陣").conlang, other.register("魔法陣").conlang)

    def test_aliases_resolve_to_headword(self) -> None:
        self.service.register("狼", ["wolf"], aliases=["おおかみ"])
        self.service.add_alias("狼", "オオカミ")
        self.assertEqual(self.service.resolve("オオカミ").form, "vorak")
        self.assertEqual(self.service.find("おおかみ")[0], "狼")
        with self.assertRaises(ValueError):
            self.service.register("森", ["forest"], aliases=["おおかみ"]) and self.service.add_alias("森", "おおかみ")

    def test_passthrough(self) -> None:
        entry = self.service.register("123", passthrough=True)
        self.assertIsNone(entry.conlang)
        self.assertEqual(self.service.resolve("123").kind, "passthrough")

    def test_gaps(self) -> None:
        self.service.register("言葉", ["word"])
        gap = self.service.set_gap("嘘", "circumlocution", ["曲がる", "言葉"], note="嘘の概念が無い", gloss=["lie"])
        self.assertEqual((gap.status, gap.conlang, gap.gap.strategy), ("absent", None, "circumlocution"))
        self.assertEqual(self.service.resolve("嘘").kind, "gap")
        with self.assertRaisesRegex(ValueError, "already has a word"):
            self.service.set_gap("言葉", "forbid")
        with self.assertRaises(ValueError):
            self.service.set_gap("海", "borrow")  # needs source_language
        self.service.clear_gap("嘘")
        self.assertEqual(self.service.resolve("嘘").kind, "unresolved")
        with self.assertRaises(ValueError):
            self.service.clear_gap("言葉")

    def test_confirm_reject_by_episode(self) -> None:
        self.service.register("城", status="provisional", introduced_in="ep01")
        self.service.register("守", status="provisional", introduced_in="ep01")
        self.service.register("猫", status="provisional", introduced_in="ep02")
        self.assertEqual(sorted(self.service.confirm(introduced_in="ep01")), ["城", "守"])
        self.assertEqual(self.service.entries["城"].status, "canon")
        self.assertEqual(self.service.reject(introduced_in="ep02"), ["猫"])
        self.assertNotIn("猫", self.reload().entries)
        self.assertEqual(self.service.confirm(["城"]), [])  # already canon

    def test_revise_deprecate_lock(self) -> None:
        self.service.register("狼", ["wolf"])
        revised = self.service.revise("狼", "vorakh")
        self.assertEqual((revised.conlang, revised.aliases), ("vorakh", ["vorak"]))
        self.service.lock("狼")
        with self.assertRaisesRegex(ValueError, "locked"):
            self.service.revise("狼", "x")
        with self.assertRaisesRegex(ValueError, "locked"):
            self.service.deprecate("狼")
        self.service.lock("狼", locked=False)
        self.assertEqual(self.service.deprecate("狼").status, "deprecated")
        self.assertEqual(self.service.resolve("狼").kind, "unresolved")

    def test_parent_mapping_and_gap_inheritance(self) -> None:
        self.service.register("狼", ["wolf"])
        self.service.register("城", status="provisional")
        self.service.set_gap("海", "untranslatable")
        child_store = LanguageStore.create(self.root, "old", parent_language_id="default",
                                           derivation={"phonology_map": [["v", "w"]], "suffix_map": {"ak": "akh"}})
        child = LexiconService(child_store)

        wolf = child.resolve("狼")
        self.assertEqual((wolf.kind, wolf.form, wolf.parent_form), ("parent", "worakh", "vorak"))
        self.assertEqual(child.resolve("城").kind, "unresolved")  # parent provisional is not mapped
        self.assertEqual(child.resolve("海").kind, "gap")  # parent gap inherited

        child.register("海", ["sea"], conlang="mare")
        self.assertEqual(child.resolve("海").kind, "word")  # child override wins
        inherited = child.register_inherited("狼", wolf.form, wolf.parent_form)
        self.assertEqual((inherited.origin, inherited.status, inherited.etymology["steps"][0]["op"]), ("inherited", "provisional", "map"))

    def test_persist_false_does_not_write(self) -> None:
        dry = LexiconService(self.store, persist=False)
        dry.register("狼", ["wolf"])
        self.assertNotIn("狼", self.reload().entries)

    def test_invalid_registrations(self) -> None:
        for kwargs in [dict(term=""), dict(term="  "), dict(term="x", conlang="  ")]:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    self.service.register(**kwargs)
        self.assertEqual(self.reload().entries, {})

    def test_file_format_is_canonical(self) -> None:
        self.service.register("狼", ["wolf"])
        data = json.loads(self.store.lexicon_path.read_text(encoding="utf-8"))
        self.assertEqual(data["language_id"], "default")
        self.assertEqual(set(data["entries"]["狼"]), set(Entry(conlang="x").to_dict()))


class TestLexiconEtymology(unittest.TestCase):
    """語族優先の生成・語根の保存・摩耗・検索・継承（docs/design.md 3.3 / 3.7-5、UC-15 / UC-17）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"
        self.store = LanguageStore.create(self.root, "default")
        self.service = LexiconService(self.store)

    def test_same_field_shares_the_root_with_different_forms(self) -> None:
        wolf = self.service.register("狼", ["wolf"])
        dog = self.service.register("犬", ["dog"])
        fox = self.service.register("狐", ["fox"])
        roots = {e.etymology["root"] for e in (wolf, dog, fox)}
        self.assertEqual(roots, {"vorak"})
        forms = [wolf.conlang, dog.conlang, fox.conlang]
        self.assertEqual(len(set(forms)), 3)
        self.assertTrue(all(e.field == "beast" for e in (wolf, dog, fox)))
        self.assertEqual(dog.etymology["steps"][0]["op"], "root")
        self.assertIn(dog.etymology["steps"][1]["op"], ("affix", "ablaut"))
        self.assertEqual(self.service.same_root("狼"), ["犬", "狐"])

    def test_new_roots_are_saved_and_reused_after_reload(self) -> None:
        self.service.register("狼", ["wolf"])
        saved = self.store.load_roots()
        self.assertEqual(saved["vorak"].field, "beast")
        self.assertEqual(saved["vorak"].meaning, "wolf")

        reloaded = LexiconService(self.store)
        self.assertIn("vorak", reloaded.roots)
        dog = reloaded.register("犬", ["dog"])
        self.assertEqual(dog.etymology["root"], "vorak")
        self.assertNotEqual(dog.conlang, "vorak")
        self.assertEqual(sorted(self.store.load_roots()), ["vorak"])  # 派生は語根を増やさない

    def test_persist_false_does_not_write_roots(self) -> None:
        dry = LexiconService(self.store, persist=False)
        dry.register("狼", ["wolf"])
        self.assertIn("vorak", dry.roots)
        self.assertEqual(self.store.load_roots(), {})

    def test_word_kind_proper_wears_the_form(self) -> None:
        entry = self.service.register("竜騎士", ["dragon", "knight"], word_kind="proper")
        ops = [step["op"] for step in entry.etymology["steps"]]
        self.assertEqual(ops[0], "compound")
        self.assertEqual(entry.etymology["steps"][0]["form"], "Vrax-kenor")
        self.assertIn("wear", ops)
        self.assertNotEqual(entry.conlang, "Vrax-kenor")
        self.assertEqual(entry.etymology["steps"][-1]["form"], entry.conlang)

        other = LexiconService(LanguageStore.create(self.root, "proper"))
        by_pos = other.register("竜の騎士", ["dragon", "knight"], pos="proper")
        self.assertEqual(by_pos.conlang, entry.conlang)  # pos=proper は proper 扱い

        plain = LexiconService(LanguageStore.create(self.root, "plain"))
        self.assertEqual(plain.register("竜騎士", ["dragon", "knight"]).conlang, "Vrax-kenor")

    def test_unclassified_field_still_registers(self) -> None:
        entry = self.service.register("印", ["sigil"])
        self.assertEqual((entry.field, entry.origin), ("", "gloss"))
        self.assertTrue(entry.conlang)
        self.assertEqual(entry.etymology["steps"][0]["op"], "root")
        self.assertIn(entry.etymology["root"], self.store.load_roots())

    def test_near_collision_warning_is_readable(self) -> None:
        self.service.register("別語", conlang="sylvo", field="person")
        forest = self.service.register("森", ["forest"])
        self.assertEqual(forest.conlang, "sylva")
        self.assertTrue(any("sylvo" in w for w in self.service.last_warnings))
        self.service.register("狼", ["wolf"])
        self.assertEqual(self.service.last_warnings, [])  # 語族内・遠い語では警告しない

    def test_search_matches_every_field_and_filters(self) -> None:
        self.service.register("狼", ["wolf"], aliases=["おおかみ"], introduced_in="第1話")
        self.service.register("犬", ["dog"], introduced_in="第2話")
        self.service.register("城", status="provisional", introduced_in="第2話")
        self.service.revise("狼", "vorakh")

        self.assertEqual([r["term"] for r in self.service.search("狼")], ["狼"])
        self.assertEqual([r["term"] for r in self.service.search("vorakh")], ["狼"])
        self.assertEqual([r["term"] for r in self.service.search("wolf")], ["狼"])
        alias_hit = self.service.search("おおかみ")
        self.assertEqual([(r["term"], r["matched"]) for r in alias_hit], [("狼", "alias")])
        self.assertEqual(alias_hit[0]["conlang"], "vorakh")  # 旧形で引いても現行エントリ

        self.assertEqual([r["term"] for r in self.service.search("", status="provisional")], ["城"])
        self.assertEqual([r["term"] for r in self.service.search("", introduced_in="第2話")], ["城", "犬"])
        self.assertEqual([r["term"] for r in self.service.search("", field="beast")], ["犬", "狼"])
        self.assertEqual([r["term"] for r in self.service.search("", root="vorak")], ["犬", "狼"])
        self.assertEqual(len(self.service.search("", limit=1)), 1)
        self.assertEqual(self.service.search("o"), self.service.search("o"))  # 決定的

    def test_inherit_maps_parent_canon_words_once(self) -> None:
        self.service.register("狼", ["wolf"])
        self.service.register("城", status="provisional")
        self.service.set_gap("海", "untranslatable")
        child = LexiconService(LanguageStore.create(
            self.root, "old", parent_language_id="default",
            derivation={"phonology_map": [["v", "w"]], "suffix_map": {"ak": "akh"}}))

        preview = child.inherit(dry_run=True)
        self.assertEqual(preview, [{"term": "狼", "conlang": "worakh", "parent_form": "vorak"}])
        self.assertEqual(LexiconService(child.store).entries, {})

        added = child.inherit(introduced_in="ep01")
        self.assertEqual([row["term"] for row in added], ["狼"])  # provisional も gap も写さない
        entry = child.entries["狼"]
        self.assertEqual((entry.conlang, entry.origin, entry.status), ("worakh", "inherited", "provisional"))
        self.assertEqual(entry.etymology["steps"][0]["detail"], "default:vorak")
        self.assertEqual(child.inherit(), [])  # 2 回目は増えない
        self.assertEqual(sorted(LexiconService(child.store).entries), ["狼"])

    def test_borrow_gap_accepts_an_unknown_source_language(self) -> None:
        entry = self.service.set_gap("海", "borrow", source_language="neighbor", gloss=["sea"])
        self.assertEqual((entry.status, entry.gap.strategy, entry.gap.source_language), ("absent", "borrow", "neighbor"))
        self.assertEqual(self.service.resolve("海").kind, "gap")


if __name__ == "__main__":
    unittest.main()
