import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.ai_client import OpenAICompatibleConfig, OpenAICompatibleTextResolver
from src.autolang.lexicon import LexiconService
from src.autolang.pipeline import Translator
from src.autolang.store import LanguageStore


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
        self.assertEqual((cfg.api_base, cfg.api_key_env, cfg.model), ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"))

        env = {"DCG_API_BASE": "https://llm.internal/v1", "DCG_API_KEY_ENV": "DCG_LLM_KEY", "DCG_MODEL": "local"}
        with patch.dict(os.environ, env):
            cfg = OpenAICompatibleConfig.from_env()
        self.assertEqual((cfg.api_base, cfg.api_key_env, cfg.model), ("https://llm.internal/v1", "DCG_LLM_KEY", "local"))


@patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
class TestOpenAICompatibleTextResolver(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.service = LexiconService(LanguageStore.create(Path(self.tmp.name) / "dictionary", "default"))

    def test_llm_glosses_drive_registration(self) -> None:
        translator = Translator(self.service, OpenAICompatibleTextResolver())
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response(_RESOLVED)
            result = translator.translate(["猫が走った"], record=False)
        sentence = result["sentences"][0]
        self.assertEqual(sentence["used_terms"], ["猫", "走る"])
        self.assertEqual({a["term"] for a in result["added_terms"]}, {"猫", "走る"})
        # The LLM gloss drives family-first generation (docs/design.md 3.3): the
        # gloss decides the semantic field, and the field's root is recorded.
        entry = self.service.entries["猫"]
        self.assertEqual((entry.origin, entry.field), ("gloss", "beast"))
        self.assertEqual(entry.etymology["root"], entry.conlang)
        second = LexiconService(LanguageStore.create(Path(self.tmp.name) / "other", "default"))
        self.assertEqual(second.register("猫", ["cat"]).conlang, entry.conlang)
        self.assertTrue(sentence["translation"].endswith("na"))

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
        translator = Translator(self.service, OpenAICompatibleTextResolver())
        with patch("src.autolang.ai_client.request.urlopen") as urlopen:
            urlopen.return_value = _chat_response({"semantics": {}, "required_terms": [], "ordered_terms": ["剣", "盾"]})
            result = translator.translate(["剣と盾"], record=False)
        self.assertEqual(len(result["sentences"][0]["translation"].split()), 2)
        self.assertEqual({a["origin"] for a in result["added_terms"]}, {"synthetic"})

    def test_missing_api_key_raises(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                OpenAICompatibleTextResolver().resolve("猫")


if __name__ == "__main__":
    unittest.main()
