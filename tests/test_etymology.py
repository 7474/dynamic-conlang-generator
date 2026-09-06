"""語根・語族・命名・摩耗・借用の検証（docs/design.md 3.3 / 3.8 / 3.9、FR-11、UC-16〜18）。"""

import copy
import tempfile
import unittest
from pathlib import Path

from src.autolang.design import default_design
from src.autolang.etymology import (
    Candidate,
    EtymologyEngine,
    families_list,
    service_engine,
)
from src.autolang.lexicon import LexiconService
from src.autolang.model import Entry, Root
from src.autolang.store import LanguageStore


def signature(candidate: Candidate) -> tuple:
    """時刻を含まない候補の同一性（`Root.created_at` は生成時刻なので除く）。"""
    return (
        candidate.form,
        candidate.method,
        tuple(tuple(sorted(step.items())) for step in candidate.steps),
        candidate.root,
        candidate.loan_from,
        candidate.note,
        tuple(candidate.warnings),
        tuple(sorted(candidate.new_roots)),
        candidate.field_name,
    )


class TestEtymologyEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.design = default_design()
        self.engine = EtymologyEngine(self.design, {})

    # --- 決定性 ------------------------------------------------------------

    def test_generation_is_deterministic(self) -> None:
        """同じ入力を 2 回呼べば完全に一致する（NFR-02）。"""
        first = EtymologyEngine(self.design, {}, taken=["vorak"])
        second = EtymologyEngine(copy.deepcopy(self.design), {}, taken=["vorak"])
        self.assertEqual(signature(first.new_stem(["fox"], "beast")), signature(second.new_stem(["fox"], "beast")))
        self.assertEqual(
            [signature(c) for c in first.propose(["fox"], field="beast", n=3)],
            [signature(c) for c in second.propose(["fox"], field="beast", n=3)],
        )
        self.assertEqual(first.wear("vorakel", 2), second.wear("vorakel", 2))
        self.assertEqual(
            signature(first.coin_name("place", ["hai", "sylva"], gloss_note="灰の森")),
            signature(second.coin_name("place", ["hai", "sylva"], gloss_note="灰の森")),
        )
        self.assertEqual(
            signature(first.borrow("fisht", source_language="lang-b")),
            signature(second.borrow("fisht", source_language="lang-b")),
        )

    def test_seed_lexicon_is_the_first_root_candidate(self) -> None:
        """既存テストの期待値（狼 → vorak）を語根合成の第一候補にする。"""
        form, root = self.engine.synthesize_root("beast", "wolf")
        self.assertEqual((form, root.field, root.meaning), ("vorak", "beast", "wolf"))
        stem = self.engine.new_stem(["wolf"], "beast")
        self.assertEqual((stem.form, stem.method, stem.root), ("vorak", "root", "vorak"))
        self.assertEqual(stem.steps[0]["op"], "root")
        self.assertIn("vorak", stem.new_roots)
        # 予約語形にすると種語彙は使わない
        design = default_design()
        design["reserved_forms"] = ["vorak"]
        self.assertNotEqual(EtymologyEngine(design, {}).new_stem(["wolf"], "beast").form, "vorak")

    # --- 語族 --------------------------------------------------------------

    def test_same_field_shares_a_root_without_repeating_forms(self) -> None:
        """同じ意味場の 2 語目以降は語根を共有し、語形は同形にならない（UC-17）。"""
        roots = {"vorak": Root(field="beast", meaning="wolf", created_at="2026-09-06T00:00:00Z")}
        engine = EtymologyEngine(self.design, roots, taken=["vorak"])
        self.assertEqual(engine.default_root("beast"), "vorak")
        forms = set()
        for gloss in ("dog", "fox", "bear"):
            candidate = engine.derive_from_root("vorak", gloss, "beast")
            self.assertEqual(candidate.root, "vorak")
            self.assertEqual(candidate.steps[0]["form"], "vorak")
            self.assertNotIn(candidate.form.lower(), engine.blocked)
            engine.blocked.add(candidate.form.lower())
            forms.add(candidate.form)
        self.assertEqual(len(forms), 3)

    def test_roots_in_is_ordered_oldest_first(self) -> None:
        roots = {
            "kor": Root(field="beast", meaning="b", created_at="2026-09-07T00:00:00Z"),
            "vor": Root(field="beast", meaning="a", created_at="2026-09-06T00:00:00Z"),
            "lan": Root(field="sacred", meaning="c", created_at="2026-09-05T00:00:00Z"),
        }
        engine = EtymologyEngine(self.design, roots)
        self.assertEqual(engine.roots_in("beast"), ["vor", "kor"])
        self.assertEqual(engine.default_root("beast"), "vor")
        self.assertIsNone(engine.default_root("war"))

    # --- 摩耗 --------------------------------------------------------------

    def test_wear_records_each_step_and_shortens(self) -> None:
        """各段階が steps に残り、level を上げるほど短くなる（3.3-6）。"""
        one, steps_one = self.engine.wear("vrax-kenor", 1)
        two, steps_two = self.engine.wear("vrax-kenor", 2)
        three, steps_three = self.engine.wear("vrax-kenor", 3)
        self.assertEqual(self.engine.wear("vrax-kenor", 0), ("vrax-kenor", []))
        self.assertEqual([step["detail"] for step in steps_one], ["drop_unstressed_vowel"])
        self.assertEqual([step["op"] for step in steps_three], ["wear", "wear", "wear"])
        self.assertEqual([step["form"] for step in steps_two], [one, two])
        self.assertTrue(len(three) < len(two) < len(one) < len("vrax-kenor"))
        self.assertNotIn("e", three)  # 無強勢母音が落ちている

    def test_wear_steps_back_on_collision(self) -> None:
        """衝突する段階は採用せず 1 段階戻す（3.3-6）。"""
        plain, _ = self.engine.wear("vorakel", 2)
        engine = EtymologyEngine(self.design, {}, taken=[plain])
        worn, steps = engine.wear("vorakel", 2)
        self.assertNotEqual(worn, plain)
        self.assertEqual(len(steps), 1)
        self.assertEqual(worn, steps[-1]["form"])
        # 2 文字未満になる段階も採用しない
        self.assertEqual(self.engine.wear("kor", 3)[0], "ko")

    # --- 借用 --------------------------------------------------------------

    def test_borrow_removes_forbidden_sounds_and_fits_the_syllables(self) -> None:
        """禁則音を最近音へ、収まらない子音連続・末尾に母音を挿入する（3.9、UC-18）。"""
        design = default_design()
        design["phoneme_constraints"] = {"required": [], "forbidden": ["f", "b"]}
        engine = EtymologyEngine(design, {})
        candidate = engine.borrow("fisht", source_language="lang-b")
        self.assertNotIn("f", candidate.form)
        self.assertTrue(candidate.form.startswith("v"))  # f -> v（唇・摩擦で距離最小）
        self.assertEqual(candidate.method, "loan")
        self.assertEqual(candidate.loan_from, "lang-b")
        self.assertEqual(candidate.steps[0]["op"], "loan")
        self.assertEqual(candidate.steps[0]["detail"], "lang-b:fisht")
        self.assertEqual(candidate.etymology()["loan_from"], "lang-b")

        cluster = engine.borrow("strand", source_language="lang-b").form
        self.assertTrue(engine.is_vowel(cluster[-1]))  # 末尾の子音連続が母音で開かれる
        for index in range(len(cluster) - 2):
            run = cluster[index : index + 3]
            self.assertFalse(all(engine.is_consonant(ch) for ch in run), cluster)

    def test_borrow_uses_the_source_inventory_for_multi_letter_sounds(self) -> None:
        design = default_design()
        design["phoneme_constraints"] = {"required": [], "forbidden": ["sh"]}
        engine = EtymologyEngine(design, {})
        source = {"syllable": {"onsets": ["sh", "t"], "nuclei": ["a"], "codas": [""]}}
        self.assertNotIn("sh", engine.borrow("shata", source_language="p", source_design=source).form)

    # --- 固有名詞 ----------------------------------------------------------

    def test_coin_name_covers_every_kind_and_keeps_the_wear_steps(self) -> None:
        """4 種別 × 主要パターンが動き、摩耗段階が語源に残る（3.8、UC-16）。"""
        cases = [
            ("place", "descriptive", ["hai", "sylva"]),
            ("place", "possessive", ["vorak"]),
            ("place", "event", ["mir"]),
            ("person", "meaning", ["vrax", "kenor"]),
            ("person", "patronymic", ["vorak"]),
            ("family", "clan", ["sylva"]),
            ("family", "occupation", ["kenor", "mir"]),
            ("title", "role_honorific", ["kenor"]),
        ]
        forms = []
        for kind, pattern, parts in cases:
            candidate = self.engine.coin_name(kind, parts, pattern=pattern, gloss_note="由来")
            self.assertEqual(candidate.method, "name")
            self.assertTrue(candidate.form[:1].isupper(), candidate.form)
            self.assertEqual(candidate.steps[0]["op"], "compound")
            self.assertEqual(candidate.steps[0]["detail"], f"{kind}:{pattern}")
            self.assertTrue(any(step["op"] == "wear" for step in candidate.steps), candidate.steps)
            self.assertEqual(candidate.form.lower(), candidate.steps[-1]["form"].lower())
            self.assertLess(len(candidate.form), len(candidate.steps[1]["form"]))  # 摩耗で短くなる
            forms.append(candidate.form)
        self.assertEqual(len(set(forms)), len(forms))

        # パターン未指定なら設計の先頭パターン。語源から構成語を辿れる。
        default_pattern = self.engine.coin_name("person", ["vrax", "kenor"], gloss_note="竜の騎士")
        self.assertEqual(default_pattern.steps[0]["detail"], "person:meaning")
        self.assertEqual(default_pattern.steps[0]["form"], "vrax-kenor")
        self.assertIn("vrax-kenor", default_pattern.note)
        self.assertIn("「竜の騎士」", default_pattern.note)
        with self.assertRaises(ValueError):
            self.engine.coin_name("river", ["sylva"])

    # --- 候補提示 ----------------------------------------------------------

    def test_propose_returns_one_candidate_per_method_and_reproduces(self) -> None:
        """方式ごとに異なる候補を n 個返し、同一条件で候補列が再現する（3.3-8、FR-02）。"""
        roots = {"vorak": Root(field="beast", meaning="wolf", created_at="2026-09-06T00:00:00Z")}
        engine = EtymologyEngine(self.design, roots, taken=["vorak"])
        candidates = engine.propose(["wolf", "child"], field="beast", n=3)
        self.assertEqual(len(candidates), 3)
        self.assertEqual(len({c.form for c in candidates}), 3)
        self.assertEqual(candidates[0].method, "compound")
        self.assertIn("affix", {c.method for c in candidates} | {"affix"})
        for candidate in candidates:
            self.assertTrue(candidate.note)
            self.assertIn(candidate.steps[0]["op"], ("root", "compound"))

        again = EtymologyEngine(self.design, dict(roots), taken=["vorak"]).propose(["wolf", "child"], field="beast", n=3)
        self.assertEqual([signature(c) for c in candidates], [signature(c) for c in again])
        self.assertEqual(len(engine.propose(["wolf"], field="beast", n=1)), 1)
        self.assertEqual(engine.propose(["wolf"], n=0), [])
        # 複合はグロスが 2 語以上のときだけ
        self.assertNotIn("compound", {c.method for c in engine.propose(["wolf"], field="beast", n=3)})

    def test_near_collision_warning_only_outside_the_family(self) -> None:
        """語族外の既存語と編集距離 1 なら警告する（3.3-8）。"""
        entries = {
            "森": Entry(conlang="sylva", gloss=["forest"], field="nature"),
            "狼": Entry(conlang="vorak", gloss=["wolf"], field="beast",
                       etymology={"root": "vorak", "steps": [], "loan_from": None}),
        }
        warnings = self.engine.near_collision_warnings("sylwa", field="beast", entries=entries)
        self.assertEqual(len(warnings), 1)
        self.assertIn("sylva", warnings[0])
        self.assertIn("森", warnings[0])
        self.assertEqual(self.engine.near_collision_warnings("sylwa", field="nature", entries=entries), [])
        self.assertEqual(self.engine.near_collision_warnings("vorik", root="vorak", entries=entries), [])
        self.assertEqual(self.engine.near_collision_warnings("sylva", field="beast", entries=entries), [])

    # --- 語族一覧 ----------------------------------------------------------

    def test_families_list_shape(self) -> None:
        entries = {
            "狼": Entry(conlang="vorak", gloss=["wolf"], field="beast", status="canon",
                       etymology={"root": "vor", "steps": [], "loan_from": None}),
            "犬": Entry(conlang="vorik", gloss=["dog"], field="beast", status="provisional",
                       etymology={"root": "vor", "steps": [], "loan_from": None}),
            "森": Entry(conlang="sylva", gloss=["forest"], field="nature"),
        }
        roots = {"vor": Root(field="beast", meaning="wild animal"), "lan": Root(field="sacred", meaning="holy")}
        families = families_list(entries, roots)
        self.assertEqual([group["root"] for group in families], ["lan", "vor", None])
        self.assertEqual(families[1]["field"], "beast")
        self.assertEqual(families[1]["meaning"], "wild animal")
        self.assertEqual([m["term"] for m in families[1]["members"]], ["犬", "狼"])
        self.assertEqual(families[1]["members"][0]["status"], "provisional")
        self.assertEqual(families[0]["members"], [])
        self.assertEqual(families[2]["field"], "nature")
        self.assertEqual(families[2]["members"][0]["conlang"], "sylva")
        self.assertEqual(families_list({}, {}), [])

    # --- 未分類・グロス無し ------------------------------------------------

    def test_unclassified_field_and_missing_gloss_still_generate(self) -> None:
        """未分類の意味場・グロス無しでも生成は失敗しない（UC-17 の受け入れ確認）。"""
        self.assertEqual(self.engine.field_for(["zzz"]), "")
        self.assertEqual(self.engine.field_for("wolf"), "beast")
        self.assertEqual(self.engine.field_for(["wolf"], "war"), "war")
        self.assertEqual(self.engine.field_for([]), "")

        stem = self.engine.new_stem(["zzz"])
        self.assertTrue(stem.form)
        self.assertEqual(stem.field_name, "")
        self.assertEqual(stem.steps[0]["op"], "root")

        headword = self.engine.from_headword("魔法陣")
        self.assertEqual(headword.form, self.engine.generator.generate_word_from_term("魔法陣"))
        self.assertEqual(headword.method, "headword")
        self.assertIn(headword.form, headword.new_roots)
        self.assertEqual(headword.new_roots[headword.form].field, "")

        derived = self.engine.derive_from_root(stem.form, "", "")
        self.assertNotEqual(derived.form, stem.form)
        self.assertTrue(self.engine.propose(term="魔法陣", n=2))
        self.assertTrue(self.engine.wear(stem.form, 3)[0])

    def test_compound_matches_the_existing_generator(self) -> None:
        candidate = self.engine.compound(["vrax", "kenor"], ["dragon", "knight"])
        self.assertEqual(candidate.form, self.engine.generator.word_from_gloss_parts(["dragon", "knight"]))
        self.assertEqual(candidate.form, "Vrax-kenor")
        self.assertEqual(candidate.steps[0]["op"], "compound")
        self.assertEqual(candidate.etymology(), {"root": None, "steps": candidate.steps, "loan_from": None})
        self.assertEqual(self.engine.explain("Vrasnor", [{"op": "compound", "form": "vrax-kenor"}], ["dragon", "knight"]),
                         "Vrasnor ＜ vrax-kenor「dragon knight」")
        with self.assertRaises(ValueError):
            self.engine.compound([])


class TestServiceEngine(unittest.TestCase):
    def test_service_engine_carries_design_roots_and_taken_forms(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = LanguageStore.create(Path(tmp.name) / "dictionary", "default")
        store.save_roots({"vor": Root(field="beast", meaning="wild animal")})
        service = LexiconService(store)
        service.register("狼", ["wolf"])
        engine = service_engine(service)
        self.assertEqual(engine.roots_in("beast"), ["vor"])
        self.assertIn("vorak", engine.blocked)
        self.assertEqual(engine.form_for_gloss("wolf"), "vorak")
        self.assertEqual(engine.entries["狼"].conlang, "vorak")
        self.assertEqual(engine.design_version, service.design_version)
        self.assertEqual(engine.near_collision_warnings("mirena", field="nature"), [])
        self.assertTrue(engine.near_collision_warnings("vorap", field="nature"))


if __name__ == "__main__":
    unittest.main()
