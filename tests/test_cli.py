import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from src.autolang.cli import main
from src.autolang.speech import is_wav


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dictionary = Path(self.tmp.name) / "lexicon.json"

    def run_cli(self, *args: str) -> str:
        out = io.StringIO()
        with patch("sys.argv", ["dcg", "--dictionary", str(self.dictionary), *args]):
            with redirect_stdout(out):
                self.assertEqual(main(), 0)
        return out.getvalue().strip()

    def test_register_derive_and_translate(self) -> None:
        self.assertEqual(self.run_cli("register", "竜騎士", "dragon", "knight"), "Vrax-kenor")
        self.assertEqual(self.run_cli("derive", "vrax", "clan"), "vraxin")
        self.assertEqual(
            self.run_cli("translate", json.dumps({"object": "wolf", "past": True})), "vorak na"
        )

    def test_translate_text_completes_unknown_vocabulary(self) -> None:
        result = json.loads(self.run_cli("translate-text", "昨日森で狼を見た"))
        self.assertEqual(result["translation"], "nava sylva vorak mir na")
        self.assertIn("phonetic", result)

        unknown = json.loads(self.run_cli("translate-text", "猫が走る"))
        self.assertEqual(unknown["ordered_terms"], ["猫", "走"])
        self.assertEqual(len(unknown["translation"].split()), 2)

    def test_analyze_and_speech(self) -> None:
        semantics = json.loads(self.run_cli("analyze", "昨日森で狼を見た"))
        self.assertTrue(semantics["past"])

        out_path = Path(self.tmp.name) / "speech.wav"
        self.assertEqual(self.run_cli("speech", "vorak", "--out", str(out_path)), str(out_path))
        self.assertTrue(is_wav(out_path.read_bytes()))


if __name__ == "__main__":
    unittest.main()
