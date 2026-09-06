import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.mcp_adapter import DcgMcpAdapter, serve_stdio


@patch.dict(os.environ, {"OPENAI_API_KEY": ""})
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
        self.assertEqual(translated["mode_used"], "rule")

        speech = self.adapter.call_tool(
            "dcg.synthesize_speech",
            {
                "text": translated["translation"],
                "engine": "auto",
                "worker": {"provider": "openai_compatible", "tts_model": "gpt-4o-mini-tts"},
            },
        )
        self.assertEqual(speech["mime_type"], "audio/wav")
        self.assertEqual(speech["engine_used"], "local")
        raw = base64.b64decode(speech["audio_base64"])
        self.assertTrue(raw.startswith(b"RIFF"))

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

    def test_stdio_server_tools_list_and_call(self) -> None:
        in_stream = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
            + json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "dcg.derive_word", "arguments": {"base": "vrax", "category": "clan"}},
                }
            )
            + "\n"
        )
        out_stream = io.StringIO()
        serve_stdio(self.adapter, in_stream, out_stream)
        responses = [json.loads(line) for line in out_stream.getvalue().splitlines() if line.strip()]
        self.assertEqual(responses[0]["id"], 1)
        self.assertIn("tools", responses[0]["result"])
        self.assertEqual(responses[1]["id"], 2)
        content = responses[1]["result"]["content"][0]
        self.assertEqual(content["type"], "text")
        self.assertEqual(json.loads(content["text"])["value"], "vraxin")

    def test_tool_descriptors_match_specification(self) -> None:
        path = Path(__file__).resolve().parents[1] / "specs" / "mcp_tools.json"
        self.assertEqual(self.adapter.list_tools(), json.loads(path.read_text())["tools"])
        for tool in self.adapter.list_tools():
            self.assertIn("description", tool)
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_stdio_initialization_and_version_negotiation(self) -> None:
        for requested, expected in [
            ("2024-11-05", "2024-11-05"), ("2025-03-26", "2025-03-26"),
            ("unknown-version", "2025-03-26"),
        ]:
            with self.subTest(version=requested):
                messages = [
                    {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
                        "protocolVersion": requested, "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    }},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                ]
                out = io.StringIO()
                serve_stdio(self.adapter, io.StringIO("".join(json.dumps(x) + "\n" for x in messages)), out)
                responses = [json.loads(line) for line in out.getvalue().splitlines()]
                self.assertEqual([response["id"] for response in responses], [0, 1, 2])
                result = responses[0]["result"]
                self.assertEqual(result["protocolVersion"], expected)
                self.assertEqual(result["capabilities"], {"tools": {}})
                self.assertEqual(result["serverInfo"]["name"], "autolang-dcg")
                self.assertEqual(responses[1]["result"]["tools"], self.adapter.list_tools())
                self.assertEqual(responses[2]["result"], {})

    def test_invalid_public_arguments(self) -> None:
        for arguments in [{"jp": 5, "gloss": ["wolf"]}, {"jp": "狼", "gloss": "wolf"}]:
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    self.adapter.call_tool("dcg.register_term", arguments)
        for worker in ["invalid", ["invalid"], 1, False, "", []]:
            with self.subTest(worker=worker):
                with self.assertRaisesRegex(ValueError, "worker must be an object"):
                    self.adapter.call_tool("dcg.translate_text", {"text": "狼", "worker": worker})
        self.assertEqual(self.adapter.call_tool("dcg.list_dictionary", {}), {"entries": []})

    def test_unknown_text_is_completed_over_stdio(self) -> None:
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "dcg.translate_text", "arguments": {"text": "猫が走る", "mode": "worker"},
        }}
        out = io.StringIO()
        serve_stdio(self.adapter, io.StringIO(json.dumps(request) + "\n"), out)
        response = json.loads(out.getvalue())
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(payload["mode_used"], "rule")
        self.assertEqual(payload["ordered_terms"], ["猫", "走"])
        self.assertEqual({x["term"] for x in payload["added_terms"]}, {"猫", "走"})

    def test_empty_text_returns_stdio_error(self) -> None:
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "dcg.translate_text", "arguments": {"text": "。"},
        }}
        out = io.StringIO()
        serve_stdio(self.adapter, io.StringIO(json.dumps(request) + "\n"), out)
        self.assertIn("Unsupported input", json.loads(out.getvalue())["error"]["message"])

    def test_translate_text_defaults_to_auto_mode(self) -> None:
        """Web and MCP must agree on the default mode (spec contract)."""
        result = self.adapter.call_tool("dcg.translate_text", {"text": "昨日森で狼を見た"})
        self.assertEqual(result["mode_used"], "rule")
        self.assertEqual(result["translation"], "nava sylva vorak mir na")
        self.assertEqual(result["worker_model"], "rule-based-fallback")


if __name__ == "__main__":
    unittest.main()
