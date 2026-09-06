import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.ai_client import OpenAICompatibleConfig, OpenAICompatibleTextResolver
from src.autolang.dcg import DictionaryStore, DynamicConlangGenerator
from src.autolang.pipeline import DcgTextPipeline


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


class TestOpenAICompatibleConfig(unittest.TestCase):
    def test_defaults_and_env_overrides(self) -> None:
        with patch.dict(os.environ, {"DCG_API_BASE": "", "DCG_API_KEY_ENV": "", "DCG_MODEL": ""}):
            cfg = OpenAICompatibleConfig.from_env()
        self.assertEqual(cfg.api_base, "https://api.openai.com/v1")
        self.assertEqual(cfg.api_key_env, "OPENAI_API_KEY")
        self.assertEqual(cfg.model, "gpt-4o-mini")

        env = {"DCG_API_BASE": "https://llm.internal/v1", "DCG_API_KEY_ENV": "DCG_LLM_KEY", "DCG_MODEL": "local"}
        with patch.dict(os.environ, env):
            cfg = OpenAICompatibleConfig.from_env()
        self.assertEqual((cfg.api_base, cfg.api_key_env, cfg.model), ("https://llm.internal/v1", "DCG_LLM_KEY", "local"))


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


if __name__ == "__main__":
    unittest.main()
