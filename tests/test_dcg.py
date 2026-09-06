import unittest

from src.autolang.dcg import RuleSet, WordGenerator, detect_markers, edit_distance


class TestWordGenerator(unittest.TestCase):
    def setUp(self) -> None:
        self.gen = WordGenerator()

    def test_gloss_generation_and_compounds(self) -> None:
        self.assertEqual(self.gen.generate_word_from_gloss("wolf"), "vorak")
        self.assertEqual(self.gen.word_from_gloss_parts(["dragon", "knight"]), "Vrax-kenor")
        self.assertEqual(self.gen.word_from_gloss_parts(["look"]), "luka")

    def test_derive_word(self) -> None:
        self.assertEqual(self.gen.derive_word("vrax", "clan"), "vraxin")
        self.assertEqual(self.gen.derive_word("vrax", "child"), "vraxel")
        with self.assertRaises(ValueError):
            self.gen.derive_word("vrax", "unknown")

    def test_term_synthesis_is_deterministic(self) -> None:
        other = WordGenerator()
        for term in ["猫", "魔法陣", "ドラゴン"]:
            with self.subTest(term=term):
                word = self.gen.generate_word_from_term(term)
                self.assertEqual(word, other.generate_word_from_term(term))
                self.assertRegex(word, r"^[a-z]+$")
                self.assertGreaterEqual(len(word), 4)
        with self.assertRaises(ValueError):
            self.gen.generate_word_from_term("  ")

    def test_unique_form_avoids_taken_and_reserved(self) -> None:
        gen = WordGenerator(RuleSet(reserved_forms=("musar",)))
        base = gen.generate_word_from_term("猫")
        self.assertEqual(base, "musar")
        form = gen.unique_form(lambda n: base if n == 0 else gen.generate_word_from_term(f"猫#{n}"), set())
        self.assertNotEqual(form, "musar")
        form2 = gen.unique_form(lambda n: "abc", {"ABC"})
        self.assertTrue(form2.startswith("abc") and form2 != "abc")

    def test_semantics_follow_word_order_and_markers(self) -> None:
        semantics = {"time": "yesterday", "location": "forest", "subject": "knight", "object": "wolf", "verb": "see", "past": True}
        self.assertEqual(self.gen.translate_semantics(semantics), "nava sylva kenor vorak mir na")

        svo = WordGenerator(RuleSet(syntax={"word_order": "SVO", "past": "ta", "negation": "ne", "question": "ka", "plural": "-i"}))
        self.assertEqual(svo.translate_semantics({"subject": "knight", "object": "wolf", "verb": "see", "negation": True, "question": True}),
                         "kenor mir vorak ne ka")
        self.assertEqual(svo.translate_semantics({"object": "wolf", "plural": True, "past": True}), "vorak -i ta")

    def test_semantics_use_registered_lookup(self) -> None:
        self.assertEqual(self.gen.translate_semantics({"object": "cat"}, {"cat": "nyar"}), "nyar")

    def test_analyze_japanese_sentence(self) -> None:
        semantics = self.gen.analyze_japanese_sentence("昨日森で狼を見た")
        self.assertTrue(semantics["past"])
        self.assertEqual(semantics["object"], "wolf")


class TestHelpers(unittest.TestCase):
    def test_detect_markers(self) -> None:
        self.assertEqual(detect_markers("狼を見た"), {"past": True, "negation": False, "question": False, "plural": False})
        self.assertTrue(detect_markers("狼を見ない")["negation"])
        self.assertTrue(detect_markers("狼を見たか")["question"])
        self.assertTrue(detect_markers("狼を見た？")["question"])
        self.assertTrue(detect_markers("狼たちを見た")["plural"])
        self.assertTrue(detect_markers("狼を見なかった")["negation"])

    def test_edit_distance(self) -> None:
        self.assertEqual(edit_distance("vorak", "vorak"), 0)
        self.assertEqual(edit_distance("vorak", "vorik"), 1)
        self.assertEqual(edit_distance("vorak", "vora"), 1)
        self.assertEqual(edit_distance("vorak", "sylva"), 5)


if __name__ == "__main__":
    unittest.main()
