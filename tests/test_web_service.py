import json
import tempfile
import unittest
from pathlib import Path

from src.autolang.web_service import DcgWebApp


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
        self.app.generator.dictionary = self.app.generator.store.load()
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

        speech_payload = json.dumps(
            {
                "text": data["translation"],
                "engine": "worker",
                "worker": {"provider": "openai_compatible", "tts_model": "gpt-4o-mini-tts"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        status, ctype, body = self.app.handle("POST", "/api/v1/speech", {}, speech_payload)
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "audio/wav")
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


if __name__ == "__main__":
    unittest.main()
