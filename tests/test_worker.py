import os
import unittest
from unittest.mock import patch

from src.autolang.worker import WorkerModelRequest

_CLEAR = {
    "DCG_API_BASE": "",
    "DCG_API_KEY_ENV": "",
    "DCG_ALLOWED_API_BASES": "",
    "DCG_ALLOWED_API_KEY_ENVS": "",
    "DCG_MODEL": "",
    "DCG_TTS_MODEL": "",
    "DCG_TTS_VOICE": "",
}


@patch.dict(os.environ, _CLEAR)
class TestWorkerModelRequest(unittest.TestCase):
    def test_rejects_untrusted_endpoint_and_key_env(self) -> None:
        worker = WorkerModelRequest.from_dict(
            {
                "provider": "openai_compatible",
                "api_base": "https://attacker.example",
                "api_key_env": "AWS_SECRET_ACCESS_KEY",
            }
        )
        self.assertEqual(worker.api_base, "https://api.openai.com/v1")
        self.assertEqual(worker.api_key_env, "OPENAI_API_KEY")

    def test_operator_can_switch_endpoint_and_models(self) -> None:
        """NFR-05: the OpenAI-compatible target is configurable by the operator."""
        env = {
            "DCG_API_BASE": "https://llm.internal/v1",
            "DCG_API_KEY_ENV": "DCG_LLM_KEY",
            "DCG_MODEL": "local-instruct",
            "DCG_TTS_MODEL": "local-tts",
            "DCG_TTS_VOICE": "narrator",
        }
        with patch.dict(os.environ, env):
            worker = WorkerModelRequest.from_dict({"provider": "openai_compatible"})
            self.assertEqual(worker.api_base, "https://llm.internal/v1")
            self.assertEqual(worker.api_key_env, "DCG_LLM_KEY")
            self.assertEqual(worker.model, "local-instruct")
            self.assertEqual(worker.as_text_config().api_base, "https://llm.internal/v1")
            self.assertEqual(worker.as_tts_config().model, "local-tts")
            self.assertEqual(worker.as_tts_config().voice, "narrator")

            # The public default is no longer trusted once the operator moved off it.
            redirected = WorkerModelRequest.from_dict(
                {"api_base": "https://api.openai.com/v1", "api_key_env": "OPENAI_API_KEY"}
            )
            self.assertEqual(redirected.api_base, "https://llm.internal/v1")
            self.assertEqual(redirected.api_key_env, "DCG_LLM_KEY")

    def test_additional_endpoints_can_be_allow_listed(self) -> None:
        env = {
            "DCG_ALLOWED_API_BASES": "https://llm.internal/v1, https://alt.internal/v1",
            "DCG_ALLOWED_API_KEY_ENVS": "DCG_LLM_KEY",
        }
        with patch.dict(os.environ, env):
            worker = WorkerModelRequest.from_dict(
                {"api_base": "https://alt.internal/v1", "api_key_env": "DCG_LLM_KEY"}
            )
            self.assertEqual(worker.api_base, "https://alt.internal/v1")
            self.assertEqual(worker.api_key_env, "DCG_LLM_KEY")

            blocked = WorkerModelRequest.from_dict({"api_base": "https://attacker.example"})
            self.assertEqual(blocked.api_base, "https://api.openai.com/v1")

    def test_tts_config_is_none_without_remote_provider(self) -> None:
        self.assertIsNone(WorkerModelRequest(provider="none").tts_config_or_none())
        self.assertIsNotNone(WorkerModelRequest().tts_config_or_none())

    def test_rejects_non_object_worker(self) -> None:
        for value in ["invalid", ["invalid"], 1, False, "", []]:
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "worker must be an object"):
                    WorkerModelRequest.from_dict(value)
        self.assertEqual(WorkerModelRequest.from_dict(None), WorkerModelRequest())


if __name__ == "__main__":
    unittest.main()
