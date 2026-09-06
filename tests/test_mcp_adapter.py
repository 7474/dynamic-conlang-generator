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

    def test_delegate_development_task(self) -> None:
        result = self.adapter.call_tool(
            "dcg.delegate_development_task",
            {
                "task_title": "Improve conlang phonology rules",
                "task_description": "Refine replacement table for better pronounceability.",
                "acceptance_criteria": ["Rules updated", "Tests added"],
                "constraints": ["Keep compatibility"],
                "preferred_worker": "luna",
            },
        )
        self.assertEqual(result["worker"], "luna")
        self.assertIn("Improve conlang phonology rules", result["delegation_prompt"])

    def test_design_and_review_support(self) -> None:
        initial = self.adapter.call_tool(
            "dcg.design_initial_language",
            {
                "settings": {"genre": "fantasy", "tone": "elegant"},
                "worker": {"provider": "openai_compatible", "model": "gpt-4o-mini"},
            },
        )
        self.assertIn("design", initial)
        self.assertIn("model_language", initial["design"])

        revised = self.adapter.call_tool(
            "dcg.revise_language_design",
            {
                "current_design": initial["design"],
                "revision_request": {"request": "Make battle terms harsher"},
            },
        )
        self.assertIn("design", revised)

        review = self.adapter.call_tool(
            "dcg.review_lexicon_changes",
            {
                "entries": [{"term": "狼", "conlang": "vorak"}],
                "review_request": {"goal": "consistency"},
            },
        )
        self.assertIn("review", review)


if __name__ == "__main__":
    unittest.main()
