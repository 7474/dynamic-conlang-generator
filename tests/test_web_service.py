import json
import os
from http.client import HTTPConnection
from http.server import HTTPServer
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.autolang.mcp_adapter import DcgMcpAdapter
from src.autolang.web_service import DcgWebApp, _Handler


@patch.dict(os.environ, {"OPENAI_API_KEY": ""})
class TestWebService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.app = DcgWebApp(Path(self.tmp.name) / "lexicon.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_health(self) -> None:
        status, ctype, body = self.app.handle("GET", "/health", {}, b"")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/json")
        self.assertIn("ok", body.decode("utf-8"))

    def test_dictionary_and_export(self) -> None:
        payload = json.dumps({"jp": "竜騎士", "gloss": ["dragon", "knight"]}, ensure_ascii=False).encode("utf-8")
        status, _, _ = self.app.handle("POST", "/api/v1/dictionary", {}, payload)
        self.assertEqual(status, 201)

        status, _, body = self.app.handle("GET", "/api/v1/dictionary", {}, b"")
        self.assertEqual(status, 200)
        self.assertIn("竜騎士", body.decode("utf-8"))

        status, ctype, body = self.app.handle(
            "GET", "/api/v1/dictionary/export", {"format": ["tsv"]}, b""
        )
        self.assertEqual(status, 200)
        self.assertIn("tab-separated-values", ctype)
        self.assertIn("\t", body.decode("utf-8"))

    def test_homepage_escapes_dictionary_entries(self) -> None:
        self.app.generator.store.save({"<script>alert(1)</script>": "<b>x</b>"})
        status, ctype, body = self.app.handle("GET", "/", {}, b"")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        html = body.decode("utf-8")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_translate_text_and_speech(self) -> None:
        payload = json.dumps(
            {
                "text": "昨日森で狼を見た",
                "mode": "worker",
                "worker": {"provider": "openai_compatible", "model": "gpt-4o-mini"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/translate/text", {}, payload)
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertIn("translation", data)
        self.assertIn("added_terms", data)
        self.assertIn("phonetic", data)
        self.assertIn("worker_model", data)
        self.assertEqual(data["mode_used"], "rule")

        speech_payload = json.dumps(
            {
                "text": data["translation"],
                "engine": "worker",
                "worker": {"provider": "openai_compatible", "tts_model": "gpt-4o-mini-tts"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        response = self.app.handle_request("POST", "/api/v1/speech", {}, speech_payload)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "audio/wav")
        self.assertTrue(response.body.startswith(b"RIFF"))
        self.assertEqual(response.headers["X-DCG-Engine"], "local")

        status, ctype, body = self.app.handle("POST", "/api/v1/speech", {}, speech_payload)
        self.assertEqual((status, ctype), (200, "audio/wav"))
        self.assertTrue(body.startswith(b"RIFF"))

    def test_derive_and_design_endpoints(self) -> None:
        derive_payload = json.dumps({"base": "vrax", "category": "clan"}).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/derive", {}, derive_payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["value"], "vraxin")

        initial_payload = json.dumps({"settings": {"genre": "fantasy", "tone": "elegant"}}).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/design/initial", {}, initial_payload)
        self.assertEqual(status, 200)
        initial = json.loads(body.decode("utf-8"))
        self.assertIn("design", initial)

        revise_payload = json.dumps(
            {
                "current_design": initial["design"],
                "revision_request": {"request": "more compact compounds"},
            }
        ).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/design/revise", {}, revise_payload)
        self.assertEqual(status, 200)
        revised = json.loads(body.decode("utf-8"))
        self.assertIn("design", revised)

        review_payload = json.dumps(
            {
                "entries": [{"term": "狼", "conlang": "vorak"}],
                "review_request": {"goal": "consistency"},
            }
        ).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/design/review-lexicon", {}, review_payload)
        self.assertEqual(status, 200)
        self.assertIn("review", json.loads(body.decode("utf-8")))

    def test_web_and_mcp_share_fresh_dictionary(self) -> None:
        adapter = DcgMcpAdapter(Path(self.tmp.name) / "lexicon.json")
        adapter.call_tool("dcg.register_term", {"jp": "狼", "gloss": ["wolf"]})
        self.app.generator.register_term("森", ["forest"])
        for path in ["/", "/api/v1/dictionary", "/api/v1/dictionary/export"]:
            _, _, body = self.app.handle("GET", path, {}, b"")
            self.assertIn("狼", body.decode())
            self.assertIn("森", body.decode())
        self.assertEqual(len(adapter.call_tool("dcg.list_dictionary", {})["entries"]), 2)
        self.assertIn("森", adapter.call_tool("dcg.export_dictionary", {"format": "csv"})["content"])


@patch.dict(os.environ, {"OPENAI_API_KEY": ""})
class TestHttpHandler(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app = DcgWebApp(Path(self.tmp.name) / "lexicon.json")
        handler = type("TestHandler", (_Handler,), {"app": app})
        self.server = HTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, body=b"", headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=2)
        try:
            connection.request("POST", path, body=body, headers=headers or {})
            response = connection.getresponse()
            self.assertIn("application/json", response.getheader("Content-Type"))
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_invalid_and_oversized_lengths_rejected_before_body_read(self) -> None:
        for length, expected in [
            ("invalid", 400), ("-1", 400), ("1.5", 400),
            (str(_Handler.max_body_size + 1), 413), ("999999999999999999", 413),
        ]:
            with self.subTest(length=length):
                status, body = self.request("/api/v1/dictionary", headers={"Content-Length": length})
                self.assertEqual(status, expected)
                self.assertIn("error", body)

    def test_invalid_registration_and_worker_return_400(self) -> None:
        cases = [
            ("/api/v1/dictionary", {"jp": 1, "gloss": ["wolf"]}),
            ("/api/v1/dictionary", {"jp": "狼", "gloss": "wolf"}),
        ]
        for worker in ["invalid", ["invalid"], 1, False, "", []]:
            cases.append(("/api/v1/translate/text", {"text": "狼", "worker": worker}))
        for path, payload in cases:
            with self.subTest(payload=payload):
                status, body = self.request(path, json.dumps(payload).encode())
                self.assertEqual(status, 400)
                self.assertIn("error", body)

    def test_unknown_text_is_completed_by_rule_fallback(self) -> None:
        status, body = self.request(
            "/api/v1/translate/text", json.dumps({"text": "猫が走る", "mode": "worker"}).encode()
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["mode_used"], "rule")
        self.assertEqual(body["ordered_terms"], ["猫", "走"])
        self.assertEqual({x["term"] for x in body["added_terms"]}, {"猫", "走"})
        self.assertEqual(len(body["translation"].split()), 2)

    def test_empty_text_returns_400(self) -> None:
        for payload in [{"text": ""}, {"text": "  "}, {"text": "。"}, {"text": 5}]:
            with self.subTest(payload=payload):
                status, body = self.request(
                    "/api/v1/translate/text", json.dumps(payload).encode()
                )
                self.assertEqual(status, 400)
                self.assertIn("error", body)

    def test_non_object_payloads_return_400(self) -> None:
        for path, payload in [
            ("/api/v1/translate", {"semantics": "wolf"}),
            ("/api/v1/design/initial", {"settings": "fantasy"}),
            ("/api/v1/design/review-lexicon", {"entries": {}, "review_request": {}}),
            ("/api/v1/dictionary", ["not", "an", "object"]),
        ]:
            with self.subTest(path=path, payload=payload):
                status, body = self.request(path, json.dumps(payload).encode())
                self.assertEqual(status, 400)
                self.assertIn("error", body)

    def test_normal_request_and_malformed_json(self) -> None:
        status, _ = self.request(
            "/api/v1/dictionary", json.dumps({"jp": "狼", "gloss": ["wolf"]}).encode()
        )
        self.assertEqual(status, 201)
        status, _ = self.request("/api/v1/dictionary", b"{")
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
