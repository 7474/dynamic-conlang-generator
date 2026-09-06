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

    def test_translate_text_and_speech(self) -> None:
        payload = json.dumps({"text": "昨日森で狼を見た", "mode": "rule"}, ensure_ascii=False).encode("utf-8")
        status, _, body = self.app.handle("POST", "/api/v1/translate/text", {}, payload)
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertIn("translation", data)
        self.assertIn("added_terms", data)
        self.assertIn("phonetic", data)

        speech_payload = json.dumps({"text": data["translation"], "engine": "local"}, ensure_ascii=False).encode("utf-8")
        status, ctype, body = self.app.handle("POST", "/api/v1/speech", {}, speech_payload)
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "audio/wav")
        self.assertTrue(body.startswith(b"RIFF"))


if __name__ == "__main__":
    unittest.main()
