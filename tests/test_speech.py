import unittest

from src.autolang.speech import synthesize_tone_wav, to_phonetic


class TestSpeech(unittest.TestCase):
    def test_phonetic(self) -> None:
        p = to_phonetic("Vrax-kenor")
        self.assertIn(".", p)

    def test_local_wav(self) -> None:
        data = synthesize_tone_wav("vrax")
        self.assertTrue(data.startswith(b"RIFF"))


if __name__ == "__main__":
    unittest.main()
