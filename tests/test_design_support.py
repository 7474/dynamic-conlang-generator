import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.design import default_design
from src.autolang.design_support import ConlangDesignSupport, apply_review, preview
from src.autolang.jsonutil import extract_json
from src.autolang.lexicon import LexiconService
from src.autolang.store import LanguageStore


def _chat_response(content: str):
    payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
    response = io.BytesIO(payload)
    response.__enter__ = lambda self=response: self
    response.__exit__ = lambda *args: False
    return response


class TestJsonUtil(unittest.TestCase):
    def test_extract_json_tolerates_code_fences(self) -> None:
        for text in [
            '{"a": 1}',
            '```json\n{"a": 1}\n```',
            '```\n{"a": 1}\n```',
            '  {"a": 1}  ',
        ]:
            with self.subTest(text=text):
                self.assertEqual(extract_json(text), {"a": 1})

    def test_extract_json_rejects_non_object(self) -> None:
        for text in ["[1, 2]", '"text"', "3"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    extract_json(text)


class TestDesignSupport(unittest.TestCase):
    def test_initial_design_fallback(self) -> None:
        support = ConlangDesignSupport(use_llm=False)
        result = support.propose_initial_design({"genre": "fantasy", "tone": "elegant"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("model_language", result.payload)

    def test_revision_fallback(self) -> None:
        support = ConlangDesignSupport(use_llm=False)
        current = {"model_language": "basque-like"}
        result = support.revise_design(current, {"request": "more soft vowels"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("revision_notes", result.payload)

    def test_lexicon_review_fallback_keeps_existing_mapping(self) -> None:
        support = ConlangDesignSupport(use_llm=False)
        result = support.review_lexicon([{"term": "狼", "conlang": "vorak"}], {"goal": "consistency"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertEqual(result.payload["suggestions"][0]["suggested"], "vorak")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_ai_response_wrapped_in_code_fence_is_accepted(self) -> None:
        """FR-06: a fenced JSON reply must not be downgraded to fallback."""
        support = ConlangDesignSupport()
        with patch("src.autolang.design_support.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response('```json\n{"model_language": "ainu-like"}\n```')
            result = support.propose_initial_design({"genre": "fantasy"})
        self.assertEqual(result.mode_used, "ai")
        self.assertEqual(result.payload, {"model_language": "ainu-like"})

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_unusable_ai_response_falls_back(self) -> None:
        """NFR-01: malformed or failed AI calls degrade instead of raising."""
        support = ConlangDesignSupport()
        for behaviour in [
            {"return_value": _chat_response("not json at all")},
            {"return_value": _chat_response("[1, 2]")},
            {"side_effect": OSError("connection reset")},
        ]:
            with self.subTest(behaviour=list(behaviour)[0]):
                with patch("src.autolang.design_support.request.urlopen", **behaviour):
                    result = support.propose_initial_design({"genre": "fantasy"})
                self.assertEqual(result.mode_used, "fallback")
                self.assertIn("model_language", result.payload)

    @patch.dict(os.environ, {"OPENAI_API_KEY": ""})
    def test_missing_api_key_uses_fallback(self) -> None:
        support = ConlangDesignSupport()
        result = support.propose_initial_design({"genre": "fantasy"})
        self.assertEqual(result.mode_used, "fallback")


class TestDerivationProposal(unittest.TestCase):
    def test_fallback_returns_the_derivation_shape(self) -> None:
        """docs/design.md 2.1 の derivation 形（phonology_map / suffix_map）を返す。"""
        support = ConlangDesignSupport(use_llm=False)
        result = support.propose_derivation(default_design(), {})
        self.assertEqual(result.mode_used, "fallback")
        self.assertEqual(sorted(result.payload), ["phonology_map", "suffix_map"])
        self.assertEqual(result.payload["phonology_map"][0], ["v", "w"])
        self.assertEqual(result.payload["suffix_map"]["in"], "en")
        for pair in result.payload["phonology_map"]:
            self.assertEqual(len(pair), 2)
            self.assertNotEqual(pair[0], pair[1])

    def test_fallback_is_deterministic(self) -> None:
        """NFR-02: 同じ親設計からは常に同じ派生規則。"""
        support = ConlangDesignSupport(use_llm=False)
        parent = default_design()
        first = support.propose_derivation(parent, {}).payload
        second = support.propose_derivation(parent, {}).payload
        self.assertEqual(first, second)

    def test_alternations_never_chain(self) -> None:
        """写像を順に当てても連鎖しない（出力側の音は入力側にしない）。"""
        support = ConlangDesignSupport(use_llm=False)
        design = default_design()
        design["syllable"] = {"onsets": ["s", "z", "m", "n"], "nuclei": ["a"], "codas": [""]}
        pairs = support.propose_derivation(design, {}).payload["phonology_map"]
        sources = {pair[0] for pair in pairs}
        targets = {pair[1] for pair in pairs}
        self.assertFalse(sources & targets)


class TestLexiconReviewProposal(unittest.TestCase):
    def setUp(self) -> None:
        self.support = ConlangDesignSupport(use_llm=False)
        self.entries = [
            {"term": "狼", "conlang": "vorak", "field": "beast", "root": "vor"},
            {"term": "剣", "conlang": "vorag", "field": "war", "root": "kar"},
            {"term": "長物", "conlang": "vorakenamira", "field": "speech", "root": "zel"},
            {"term": "森", "conlang": "sylva", "field": "nature", "root": "syl"},
        ]

    def test_fallback_flags_near_collisions_and_long_forms(self) -> None:
        """語族外で編集距離 1、音節数が既定より長い語だけを挙げる（docs/design.md 3.4-7）。"""
        result = self.support.propose_review(self.entries, {})
        self.assertEqual(result.mode_used, "fallback")
        by_term = {item["term"]: item for item in result.payload["suggestions"]}
        self.assertEqual(sorted(by_term), ["剣", "狼", "長物"])
        self.assertIn("編集距離 1", by_term["狼"]["reason"])
        self.assertIn("音節数", by_term["長物"]["reason"])
        self.assertNotIn("森", by_term)
        for item in result.payload["suggestions"]:
            self.assertEqual(sorted(item), ["current", "reason", "suggested", "term"])
            self.assertNotEqual(item["current"], item["suggested"])

    def test_fallback_is_deterministic(self) -> None:
        first = self.support.propose_review(self.entries, {}).payload
        second = self.support.propose_review(self.entries, {}).payload
        self.assertEqual(first, second)

    def test_locked_entries_are_not_proposed(self) -> None:
        entries = [dict(item, locked=item["term"] == "狼") for item in self.entries]
        terms = [item["term"] for item in self.support.propose_review(entries, {}).payload["suggestions"]]
        self.assertNotIn("狼", terms)


class TestApplyReview(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = LanguageStore.create(Path(self.tmp.name) / "dictionary", "default")
        self.service = LexiconService(self.store)
        self.service.register("狼", ["wolf"])
        self.service.register("森", ["forest"])

    def test_applies_and_keeps_the_old_form_as_an_alias(self) -> None:
        """採用分は revise で適用し、旧形は別名に残る（docs/design.md 3.4-7）。"""
        result = apply_review(self.service, [{"term": "狼", "current": "vorak", "suggested": "vorakil"}])
        self.assertEqual(result["dry_run"], False)
        self.assertEqual(result["skipped"], [])
        self.assertEqual(result["applied"][0]["suggested"], "vorakil")
        entry = LexiconService(self.store).find("狼")[1]
        self.assertEqual(entry.conlang, "vorakil")
        self.assertIn("vorak", entry.aliases)
        self.assertEqual(LexiconService(self.store).find("vorak")[0], "狼")

    def test_locked_entries_are_skipped(self) -> None:
        """FR-06: locked の語は対象外。理由付きで skipped に積む。"""
        self.service.lock("狼")
        result = apply_review(self.service, [{"term": "狼", "suggested": "vorakil"}])
        self.assertEqual(result["applied"], [])
        self.assertEqual(result["skipped"][0]["term"], "狼")
        self.assertIn("locked", result["skipped"][0]["reason"])
        self.assertEqual(LexiconService(self.store).find("狼")[1].conlang, "vorak")

    def test_unknown_and_colliding_and_unchanged_are_skipped(self) -> None:
        result = apply_review(
            self.service,
            [
                {"term": "無い語", "suggested": "zelan"},
                {"term": "狼", "suggested": "sylva"},
                {"term": "森", "suggested": "sylva"},
            ],
        )
        self.assertEqual(result["applied"], [])
        reasons = [item["reason"] for item in result["skipped"]]
        self.assertIn("辞書に無い見出し語", reasons)
        self.assertTrue(any("既に使われている" in reason for reason in reasons))
        self.assertIn("変更なし", reasons)

    def test_dry_run_writes_nothing(self) -> None:
        result = apply_review(self.service, [{"term": "狼", "suggested": "vorakil"}], dry_run=True)
        self.assertEqual(result["dry_run"], True)
        self.assertEqual(result["applied"][0]["suggested"], "vorakil")
        self.assertEqual(LexiconService(self.store).find("狼")[1].conlang, "vorak")


class TestPreview(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "dictionary"

    def test_samples_are_deterministic_and_complete(self) -> None:
        """FR-06 / UC-01: 設計案からサンプル語を返す。"""
        design = default_design()
        first = preview(design, ["wolf", "forest"], 2)
        second = preview(design, ["wolf", "forest"], 2)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 2)
        for sample in first:
            self.assertEqual(sorted(sample), ["field", "form", "gloss", "note"])
            self.assertTrue(sample["form"])
            self.assertTrue(sample["note"])

    def test_fills_samples_when_no_gloss_is_given(self) -> None:
        self.assertEqual(len(preview(default_design(), [], 3)), 3)
        self.assertEqual(preview(default_design(), [], 0), [])

    def test_reserved_forms_are_avoided(self) -> None:
        design = default_design()
        design["reserved_forms"] = ["vorak", "sylva"]
        forms = {sample["form"].lower() for sample in preview(design, ["wolf", "forest"], 2)}
        self.assertFalse(forms & {"vorak", "sylva"})

    def test_preview_does_not_persist_the_design(self) -> None:
        """docs/design.md 3.4-3: プレビューは設計を保存しない。"""
        store = LanguageStore.create(self.root, "default")
        service = LexiconService(store)
        before = sorted(path.name for path in self.root.rglob("*"))
        design = default_design()
        design["reserved_forms"] = ["zzz"]
        samples = preview(design, ["wolf"], 1)
        self.assertTrue(samples)
        self.assertEqual(sorted(path.name for path in self.root.rglob("*")), before)
        self.assertEqual(LexiconService(store).design_version, service.design_version)
        self.assertEqual(LexiconService(store).entries, {})


class TestFallbackTables(unittest.TestCase):
    def setUp(self) -> None:
        self.support = ConlangDesignSupport(use_llm=False)

    def test_classify_field_uses_the_builtin_table(self) -> None:
        """docs/design.md 3.4-8: AI 不可時は組み込み意味場表で分類する。"""
        result = self.support.classify_field(["wolf", "sword", "unknown-thing"])
        self.assertEqual(result.mode_used, "fallback")
        self.assertEqual(result.payload["fields"], {"wolf": "beast", "sword": "war", "unknown-thing": ""})

    def test_etymology_note_uses_the_template(self) -> None:
        result = self.support.etymology_note(
            "Vrax-kenor", [{"op": "compound", "form": "vrax-kenor"}], ["dragon", "knight"]
        )
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("「dragon knight」", result.payload["note"])

    def test_gap_candidates_are_deterministic(self) -> None:
        """FR-12: 欠落候補は返すだけで登録はしない。"""
        first = self.support.gap_candidates({"limit": 3}).payload["candidates"]
        second = self.support.gap_candidates({"limit": 3}).payload["candidates"]
        self.assertEqual(first, second)
        self.assertEqual(len(first), 3)
        for item in first:
            self.assertIn(item["strategy"], ("circumlocution", "borrow", "untranslatable", "forbid"))

    def test_circumlocution_uses_existing_forms(self) -> None:
        result = self.support.circumlocution_candidates(
            "電話", ["telephone"], {"speak": "zela", "far": "moran"}
        )
        self.assertEqual(result.mode_used, "fallback")
        candidate = result.payload["candidates"][0]
        self.assertEqual(candidate["parts"], ["zela", "moran"])
        self.assertIn("電話 ＜ zela moran", candidate["note"])

    def test_circumlocution_without_a_table_entry(self) -> None:
        candidate = self.support.circumlocution_candidates("影踏み", ["shadow", "step"]).payload["candidates"][0]
        self.assertEqual(candidate["parts"], ["shadow", "step"])


if __name__ == "__main__":
    unittest.main()
