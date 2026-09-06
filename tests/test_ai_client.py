import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.ai_client import OpenAICompatibleTextResolver
from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator
from src.autolang.pipeline import DcgTextPipeline
from src.autolang.web_service import DcgWebApp


def _chat_response(payload: dict):
    body = json.dumps(
        {"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]}
    ).encode("utf-8")
    response = io.BytesIO(body)
    response.__enter__ = lambda self=response: self
    response.__exit__ = lambda *args: False
    return response


_RESOLVED = {
    "semantics": {"past": True, "verb": "run"},
    "required_terms": [
        {"jp": "猫", "gloss": ["cat"]},
        {"jp": "走る", "gloss": ["run"]},
    ],
    "ordered_terms": ["猫", "走る"],
}


@patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
class TestOpenAICompatibleTextResolver(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.generator = DynamicConlangGenerator(
            DictionaryStore(Path(self.tmp.name) / "lexicon.json")
        )

    def test_resolves_and_registers_ai_supplied_terms(self) -> None:
        pipeline = DcgTextPipeline(self.generator, OpenAICompatibleTextResolver())
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response(_RESOLVED)
            result = pipeline.translate_text("猫が走った")

        self.assertEqual(result["ordered_terms"], ["猫", "走る"])
        self.assertEqual({x["term"] for x in result["added_terms"]}, {"猫", "走る"})
        # AI glosses go through the gloss-based generator, not the synthetic one.
        self.assertEqual(self.generator.dictionary["猫"], self.generator.generate_word_from_gloss("cat"))
        self.assertTrue(result["translation"].endswith("na"))

    def test_malformed_required_terms_are_ignored(self) -> None:
        resolver = OpenAICompatibleTextResolver()
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response(
                {
                    "semantics": "not-an-object",
                    "required_terms": ["猫", {"gloss": ["cat"]}, {"jp": "  "}, {"jp": "森", "gloss": ["forest"]}],
                    "ordered_terms": "not-a-list",
                }
            )
            resolved = resolver.resolve("森")
        self.assertEqual(resolved.semantics, {})
        self.assertEqual(resolved.required_terms, [{"jp": "森", "gloss": ["forest"]}])
        self.assertEqual(resolved.ordered_terms, [])

    def test_ordered_term_without_gloss_is_still_registered(self) -> None:
        """No token is silently dropped when the resolver omits a required term."""
        pipeline = DcgTextPipeline(self.generator, OpenAICompatibleTextResolver())
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response(
                {"semantics": {}, "required_terms": [], "ordered_terms": ["剣", "盾"]}
            )
            result = pipeline.translate_text("剣と盾")
        self.assertEqual(len(result["translation"].split()), 2)
        self.assertEqual({x["term"] for x in result["added_terms"]}, {"剣", "盾"})

    def test_missing_api_key_raises(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                OpenAICompatibleTextResolver().resolve("猫")


@patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
class TestWebServiceAiMode(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = DcgWebApp(Path(self.tmp.name) / "lexicon.json")

    def _translate(self, mode: str) -> dict:
        payload = json.dumps({"text": "猫が走った", "mode": mode}, ensure_ascii=False).encode()
        status, _, body = self.app.handle("POST", "/api/v1/translate/text", {}, payload)
        self.assertEqual(status, 200)
        return json.loads(body.decode("utf-8"))

    def test_ai_mode_reports_worker_model(self) -> None:
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response(_RESOLVED)
            data = self._translate("ai")
        self.assertEqual(data["mode_used"], "ai")
        self.assertEqual(data["worker_model"], "gpt-4o-mini")
        self.assertEqual(data["ordered_terms"], ["猫", "走る"])

    def test_ai_failure_falls_back_to_rules(self) -> None:
        """NFR-01: an AI outage still yields a translation."""
        with patch("src.autolang.ai_client.request.urlopen", side_effect=OSError("boom")):
            data = self._translate("auto")
        self.assertEqual(data["mode_used"], "rule")
        self.assertEqual(data["worker_model"], "rule-based-fallback")
        self.assertEqual(data["ordered_terms"], ["猫", "走"])
        self.assertTrue(data["translation"])


if __name__ == "__main__":
    unittest.main()
