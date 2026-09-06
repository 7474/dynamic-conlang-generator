import io
import json
import os
import unittest
import wave
from unittest.mock import patch

from src.autolang.speech import (
    OpenAICompatibleTTSConfig,
    is_wav,
    synthesize_openai_compatible,
    synthesize_tone_wav,
    synthesize_with_fallback,
    to_phonetic,
)


def _fake_response(payload: bytes):
    response = io.BytesIO(payload)
    response.__enter__ = lambda self=response: self
    response.__exit__ = lambda *args: False
    return response


class TestSpeech(unittest.TestCase):
    def test_phonetic(self) -> None:
        p = to_phonetic("Vrax-kenor")
        self.assertIn(".", p)

    def test_local_wav(self) -> None:
        data = synthesize_tone_wav("vrax")
        self.assertTrue(data.startswith(b"RIFF"))
        with wave.open(io.BytesIO(data), "rb") as handle:
            self.assertEqual(handle.getnchannels(), 1)
            self.assertGreater(handle.getnframes(), 0)

    def test_is_wav(self) -> None:
        self.assertTrue(is_wav(synthesize_tone_wav("vrax")))
        for payload in [b"", b"RIFF", b'{"error":"quota"}', b"RIFF____MP3 "]:
            with self.subTest(payload=payload):
                self.assertFalse(is_wav(payload))

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_non_wav_tts_response_is_rejected(self) -> None:
        """FR-05: never hand back an unplayable payload as audio/wav."""
        with patch("src.autolang.speech.request.urlopen") as urlopen:
            urlopen.return_value = _fake_response(json.dumps({"error": "quota"}).encode())
            with self.assertRaisesRegex(RuntimeError, "not a playable wav"):
                synthesize_openai_compatible("vorak")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_fallback_to_local_engine_when_tts_fails(self) -> None:
        """NFR-01: TTS failure must still return playable audio."""
        with patch("src.autolang.speech.request.urlopen", side_effect=OSError("boom")):
            audio, engine = synthesize_with_fallback("vorak", "auto", OpenAICompatibleTTSConfig())
        self.assertEqual(engine, "local")
        self.assertTrue(is_wav(audio))

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_remote_engine_used_when_it_returns_wav(self) -> None:
        expected = synthesize_tone_wav("remote")
        with patch("src.autolang.speech.request.urlopen") as urlopen:
            urlopen.return_value = _fake_response(expected)
            audio, engine = synthesize_with_fallback("vorak", "auto", OpenAICompatibleTTSConfig())
        self.assertEqual(engine, "openai")
        self.assertEqual(audio, expected)

    def test_local_engine_when_no_remote_config(self) -> None:
        for engine in ["local", "auto", "worker", "openai"]:
            with self.subTest(engine=engine):
                audio, used = synthesize_with_fallback("vorak", engine, None)
                self.assertEqual(used, "local")
                self.assertTrue(is_wav(audio))


if __name__ == "__main__":
    unittest.main()
