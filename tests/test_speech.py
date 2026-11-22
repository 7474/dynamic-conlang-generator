import io
import json
import os
import unittest
import wave
from unittest.mock import patch

from src.autolang.design import default_design
from src.autolang.speech import (
    OpenAICompatibleTTSConfig,
    is_wav,
    pronunciation_guide,
    syllabify,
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

    def test_phonetic_splits_by_syllable(self) -> None:
        """FR-05: 1 文字ずつではなく音節で区切る（docs/design.md 3.5-1）。"""
        design = default_design()
        self.assertEqual(
            to_phonetic("nava sylva vorak mir na", design),
            "na.va | syl.va | vo.rak | mir | na",
        )
        self.assertEqual(syllabify("vorak", design), ["vo", "rak"])

    def test_syllable_split_follows_the_design(self) -> None:
        """音節構造は言語設計の onsets/nuclei に従う。"""
        design = default_design()
        design["syllable"] = {"onsets": ["v", "k", "r"], "nuclei": ["a", "o"], "codas": ["", "k"]}
        # y は核に無いので子音扱いになり、核は a/o だけ。頭子音は最大 1 音
        self.assertEqual(syllabify("vorykav", design), ["vory", "kav"])
        # 既定の設計では y は核なので割り方が変わる
        self.assertEqual(syllabify("vorykav", default_design()), ["vo", "ry", "kav"])

    def test_phonetic_passthrough_and_gap_marker(self) -> None:
        """透過語は綴りのまま、欠落マーカーは休止（FR-05）。"""
        design = default_design()
        text = "nava — Tokyo vorak"
        rendered = to_phonetic(text, design, gap_marker="—", passthrough=["Tokyo"])
        self.assertEqual(rendered, "na.va | … | Tokyo | vo.rak")

    def test_pronunciation_guide_is_deterministic(self) -> None:
        """NFR-02: 同じ入力は常に同じ発音ガイドになる。"""
        design = default_design()
        first = pronunciation_guide("nava sylva vorak", design)
        second = pronunciation_guide("nava sylva vorak", design)
        self.assertEqual(first, second)
        self.assertEqual(first, "na.va | sil.va | vo.ɾak")

    def test_pronunciation_guide_maps_digraphs_first(self) -> None:
        """多字素は 1 字素より先に置換する（ch/sh/zh/th、c→k、x→ks、y→j）。"""
        self.assertEqual(pronunciation_guide("chan"), "tʃan")
        self.assertEqual(pronunciation_guide("shar"), "ʃaɾ")
        self.assertEqual(pronunciation_guide("zhem"), "ʒem")
        self.assertEqual(pronunciation_guide("thal"), "θal")
        self.assertEqual(pronunciation_guide("cax"), "kaks")
        self.assertEqual(pronunciation_guide("yara"), "ja.ɾa")

    def test_pronunciation_guide_passthrough_and_gap_marker(self) -> None:
        rendered = pronunciation_guide("vorak — Tokyo", passthrough=["tokyo"], gap_marker="—")
        self.assertEqual(rendered, "vo.ɾak | … | Tokyo")

    def test_local_wav_preserves_silence_for_gap_markers(self) -> None:
        """欠落マーカー `—` は通常の語間より長い無音休止になること。"""
        plain = synthesize_tone_wav("nava vorak")
        with_gap = synthesize_tone_wav("nava — vorak")
        with wave.open(io.BytesIO(plain), "rb") as h1, wave.open(io.BytesIO(with_gap), "rb") as h2:
            self.assertGreater(h2.getnframes(), h1.getnframes() + int(16000 * 0.15))
        only_gap = synthesize_tone_wav("—")
        with wave.open(io.BytesIO(only_gap), "rb") as h3:
            raw = h3.readframes(h3.getnframes())
        self.assertTrue(all(b == 0 for b in raw))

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

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_voice_and_guide_reach_the_tts_request(self) -> None:
        """FR-05: 声は要求単位で指定でき、外部 TTS への入力は発音ガイド。"""
        expected = synthesize_tone_wav("remote")
        with patch("src.autolang.speech.request.urlopen") as urlopen:
            urlopen.return_value = _fake_response(expected)
            audio, engine = synthesize_with_fallback(
                "vorak", "auto", OpenAICompatibleTTSConfig(), voice="sage", guide="vo.ɾak"
            )
        self.assertEqual((engine, audio), ("openai", expected))
        payload = json.loads(urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(payload["voice"], "sage")
        self.assertEqual(payload["input"], "vo.ɾak")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_guide_defaults_to_the_pronunciation_guide(self) -> None:
        """ガイド未指定でも綴りではなく発音ガイドを送る（FR-05）。"""
        with patch("src.autolang.speech.request.urlopen") as urlopen:
            urlopen.return_value = _fake_response(synthesize_tone_wav("remote"))
            synthesize_with_fallback("nava vorak", "auto", OpenAICompatibleTTSConfig())
        payload = json.loads(urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(payload["input"], pronunciation_guide("nava vorak"))
        self.assertEqual(payload["voice"], "alloy")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"})
    def test_voice_falls_back_to_the_configured_one(self) -> None:
        with patch("src.autolang.speech.request.urlopen") as urlopen:
            urlopen.return_value = _fake_response(synthesize_tone_wav("remote"))
            synthesize_openai_compatible("vorak", OpenAICompatibleTTSConfig(voice="verse"))
        payload = json.loads(urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(payload["voice"], "verse")

    def test_local_engine_when_no_remote_config(self) -> None:
        for engine in ["local", "auto", "worker", "openai"]:
            with self.subTest(engine=engine):
                audio, used = synthesize_with_fallback("vorak", engine, None)
                self.assertEqual(used, "local")
                self.assertTrue(is_wav(audio))

    def test_conlang_to_katakana_and_formant_audio(self) -> None:
        """Issue #8 / #13: カナ転写とフォルマント合成音声。"""
        from src.autolang.speech import conlang_to_katakana

        self.assertEqual(conlang_to_katakana("masaman nenel"), "マサマン ネネル")
        self.assertEqual(conlang_to_katakana("shaashi — Niko", passthrough=["Niko"]), "シャアシ … Niko")
        wav_a = synthesize_tone_wav("sasi")
        wav_b = synthesize_tone_wav("sasi")
        self.assertEqual(wav_a, wav_b)
        with wave.open(io.BytesIO(wav_a), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertGreater(wf.getnframes(), 1000)


if __name__ == "__main__":
    unittest.main()
