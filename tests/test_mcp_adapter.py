import base64
import tempfile
import unittest
from pathlib import Path

from src.autolang.mcp_adapter import DcgMcpAdapter


class TestMcpAdapter(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.adapter = DcgMcpAdapter(Path(self.tmp.name) / "lexicon.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_register_and_export(self) -> None:
        res = self.adapter.call_tool(
            "dcg.register_term", {"jp": "竜騎士", "gloss": ["dragon", "knight"]}
        )
        self.assertEqual(res["value"], "Vrax-kenor")

        exported = self.adapter.call_tool("dcg.export_dictionary", {"format": "csv"})
        self.assertIn("竜騎士", exported["content"])

    def test_translate_text_and_speech(self) -> None:
        translated = self.adapter.call_tool(
            "dcg.translate_text",
            {
                "text": "昨日森で狼を見た",
                "mode": "worker",
                "worker": {"provider": "openai_compatible", "model": "gpt-4o-mini"},
            },
        )
        self.assertIn("translation", translated)
        self.assertIn("phonetic", translated)
        self.assertIn("worker_model", translated)

        speech = self.adapter.call_tool(
            "dcg.synthesize_speech",
            {
                "text": translated["translation"],
                "engine": "worker",
                "worker": {"provider": "openai_compatible", "tts_model": "gpt-4o-mini-tts"},
            },
        )
        self.assertEqual(speech["mime_type"], "audio/wav")
        raw = base64.b64decode(speech["audio_base64"])
        self.assertTrue(raw.startswith(b"RIFF"))


if __name__ == "__main__":
    unittest.main()
