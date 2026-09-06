import io
import json
import os
import unittest
from unittest.mock import patch

from src.autolang.design_support import ConlangDesignSupport
from src.autolang.jsonutil import extract_json
from src.autolang.worker import WorkerModelRequest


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
        support = ConlangDesignSupport(WorkerModelRequest(provider="none"))
        result = support.propose_initial_design({"genre": "fantasy", "tone": "elegant"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("model_language", result.payload)

    def test_revision_fallback(self) -> None:
        support = ConlangDesignSupport(WorkerModelRequest(provider="none"))
        current = {"model_language": "basque-like"}
        result = support.revise_design(current, {"request": "more soft vowels"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("revision_notes", result.payload)

    def test_lexicon_review_fallback_keeps_existing_mapping(self) -> None:
        support = ConlangDesignSupport(WorkerModelRequest(provider="none"))
        result = support.review_lexicon([{"term": "狼", "conlang": "vorak"}], {"goal": "consistency"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertEqual(result.payload["suggestions"][0]["suggested"], "vorak")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_ai_response_wrapped_in_code_fence_is_accepted(self) -> None:
        """FR-06: a fenced JSON reply must not be downgraded to fallback."""
        support = ConlangDesignSupport(WorkerModelRequest())
        with patch("src.autolang.design_support.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response('```json\n{"model_language": "ainu-like"}\n```')
            result = support.propose_initial_design({"genre": "fantasy"})
        self.assertEqual(result.mode_used, "ai")
        self.assertEqual(result.payload, {"model_language": "ainu-like"})

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_unusable_ai_response_falls_back(self) -> None:
        """NFR-01: malformed or failed AI calls degrade instead of raising."""
        support = ConlangDesignSupport(WorkerModelRequest())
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
        support = ConlangDesignSupport(WorkerModelRequest())
        result = support.propose_initial_design({"genre": "fantasy"})
        self.assertEqual(result.mode_used, "fallback")


if __name__ == "__main__":
    unittest.main()
