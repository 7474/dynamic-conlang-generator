"""音韻表現・発音ガイド・wav 生成（docs/design.md 3.5、FR-05）。

音節分割は言語設計の `syllable`（onsets/nuclei/codas）に従い、発音ガイドは
module 定数 `PRONUNCIATION_MAP` の決定的な写像で作る。外部 TTS へ渡すのは綴りでは
なく発音ガイドで、失敗時は必ずローカル合成 wav に落ちる（NFR-01 / NFR-02）。
"""

from __future__ import annotations

import io
import json
import math
import os
import wave
from dataclasses import dataclass
from typing import Any, Iterable
from urllib import request

from .dcg import DEFAULT_NUCLEI

#: 欠落マーカーの既定値（docs/design.md 2.5 の `gap_marker`）。
DEFAULT_GAP_MARKER = "—"
#: 休止（欠落マーカーの読み）。語区切り ` | ` と合わせて ` | … | ` になる。
PAUSE = "…"
#: 音節の区切りと語の区切り（docs/design.md 3.5-1）。
SYLLABLE_SEPARATOR = "."
WORD_SEPARATOR = " | "
#: 設計が無いときの母音字（`syllable.nuclei` が取れない場合の既定）。
FALLBACK_VOWELS = "".join(DEFAULT_NUCLEI)

#: IPA 近似の写像表（docs/design.md 3.5-1）。多字素を先に当てるため長さ順に走査する。
PRONUNCIATION_MAP: dict[str, str] = {
    # 二重字（1 字素より先に置換する）
    "ch": "tʃ",
    "sh": "ʃ",
    "zh": "ʒ",
    "th": "θ",
    "ph": "f",
    "kh": "x",
    "gh": "ɡ",
    "ng": "ŋ",
    "ny": "ɲ",
    "ll": "ʎ",
    "rr": "r",
    "qu": "kw",
    "ts": "ts",
    # 二重母音
    "ai": "aɪ",
    "au": "aʊ",
    "ei": "eɪ",
    "eu": "eʊ",
    "oi": "ɔɪ",
    "ou": "oʊ",
    # 1 字素
    "a": "a",
    "b": "b",
    "c": "k",
    "d": "d",
    "e": "e",
    "f": "f",
    "g": "ɡ",
    "h": "h",
    "i": "i",
    "j": "dʒ",
    "k": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "o": "o",
    "p": "p",
    "q": "k",
    "r": "ɾ",
    "s": "s",
    "t": "t",
    "u": "u",
    "v": "v",
    "w": "w",
    "x": "ks",
    "y": "j",
    "z": "z",
}

_MAX_GRAPHEME = max(len(key) for key in PRONUNCIATION_MAP)

#: `y` だけは位置で読みが変わる（後続が母音なら頭子音 `j`、そうでなければ核 `i`）。
SEMIVOWEL_NUCLEUS = "i"
_SEMIVOWEL_TRIGGERS = frozenset("aeiou")


@dataclass
class OpenAICompatibleTTSConfig:
    """External TTS settings. Environment only (NFR-04); CI passes secrets."""

    api_base: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini-tts"
    voice: str = "alloy"
    api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def from_env(cls) -> "OpenAICompatibleTTSConfig":
        return cls(
            api_base=os.getenv("DCG_TTS_API_BASE") or os.getenv("DCG_API_BASE") or cls.api_base,
            model=os.getenv("DCG_TTS_MODEL") or cls.model,
            voice=os.getenv("DCG_TTS_VOICE") or cls.voice,
            api_key_env=os.getenv("DCG_TTS_API_KEY_ENV") or os.getenv("DCG_API_KEY_ENV") or cls.api_key_env,
        )


# --- 音節分割 --------------------------------------------------------------


def _syllable_spec(design: dict[str, Any] | None) -> tuple[set[str], set[str]]:
    """設計から (母音字, 頭子音) を取り出す。設計が無ければ既定値（docs/design.md 2.5）。"""
    syllable = (design or {}).get("syllable") if isinstance(design, dict) else None
    syllable = syllable if isinstance(syllable, dict) else {}
    nuclei = [str(x).lower() for x in (syllable.get("nuclei") or []) if str(x).strip()]
    onsets = {str(x).lower() for x in (syllable.get("onsets") or []) if str(x).strip()}
    vowels = {ch for item in nuclei for ch in item if ch.isalpha()}
    return (vowels or set(FALLBACK_VOWELS)), onsets


def _compound_separator(design: dict[str, Any] | None) -> str:
    """複合語の区切り（`naming_policy.compound_separator`）。語の境界として扱う。"""
    policy = (design or {}).get("naming_policy") if isinstance(design, dict) else None
    policy = policy if isinstance(policy, dict) else {}
    return str(policy.get("compound_separator") or "-") or "-"


def _words(text: str, design: dict[str, Any] | None) -> list[str]:
    """訳文を語に割る。空白と複合語区切りが語の境界。"""
    separator = _compound_separator(design)
    cleaned = str(text or "")
    if separator:
        cleaned = cleaned.replace(separator, " ")
    return cleaned.split()


def _onset_length(cluster: str, onsets: set[str]) -> int:
    """子音連続のうち次の音節の頭に付ける長さ（最大頭子音の原則）。"""
    if not cluster:
        return 0
    if not onsets:
        return 1
    limit = min(len(cluster), max(len(item) for item in onsets))
    for size in range(limit, 0, -1):
        if cluster[-size:].lower() in onsets:
            return size
    return 0


def _syllabify_word(word: str, vowels: set[str], onsets: set[str]) -> list[str]:
    """1 語を音節に割る。母音の連続を 1 核とし、子音連続は最大頭子音で分ける。"""
    if not word:
        return []
    units: list[tuple[str, list[str]]] = []
    for ch in word:
        kind = "V" if ch.lower() in vowels else "C"
        if units and units[-1][0] == kind:
            units[-1][1].append(ch)
        else:
            units.append((kind, [ch]))
    if not any(kind == "V" for kind, _ in units):
        return [word]

    parts: list[str] = []
    pending = ""
    for kind, chars in units:
        text = "".join(chars)
        if kind == "C":
            pending += text
            continue
        if not parts:
            parts.append(pending + text)
        else:
            size = _onset_length(pending, onsets)
            head = pending[len(pending) - size :] if size else ""
            parts[-1] += pending[: len(pending) - size] if size else pending
            parts.append(head + text)
        pending = ""
    if pending:
        parts[-1] += pending
    return parts


def syllabify(text: str, design: dict[str, Any] | None = None) -> list[str]:
    """言語設計の音節構造で分割する（docs/design.md 3.5-1）。設計が無ければ既定値。"""
    vowels, onsets = _syllable_spec(design)
    out: list[str] = []
    for word in _words(text, design):
        out.extend(_syllabify_word(word, vowels, onsets))
    return out


# --- 音韻表現と発音ガイド --------------------------------------------------


def _passthrough_set(passthrough: Iterable[str]) -> set[str]:
    return {str(item).strip().lower() for item in (passthrough or ()) if str(item).strip()}


def _render_words(
    text: str,
    design: dict[str, Any] | None,
    gap_marker: str,
    passthrough: Iterable[str],
    ipa: bool,
) -> list[str]:
    """語ごとの表現を作る。透過語は綴りのまま、欠落マーカーは休止（docs/design.md 3.5-1）。"""
    vowels, onsets = _syllable_spec(design)
    keep = _passthrough_set(passthrough)
    marker = str(gap_marker or "")
    out: list[str] = []
    for word in _words(text, design):
        if marker and word == marker:
            out.append(PAUSE)
            continue
        if word.lower() in keep:
            out.append(word)
            continue
        syllables = _syllabify_word(word, vowels, onsets)
        if ipa:
            syllables = [transliterate(part) for part in syllables]
        out.append(SYLLABLE_SEPARATOR.join(part for part in syllables if part))
    return [item for item in out if item]


def transliterate(token: str) -> str:
    """1 語（または 1 音節）を IPA 近似に写す。多字素を優先し、写した結果は再走査しない。"""
    lower = str(token or "").lower()
    out: list[str] = []
    index = 0
    while index < len(lower):
        for size in range(_MAX_GRAPHEME, 0, -1):
            chunk = lower[index : index + size]
            if len(chunk) == size and chunk in PRONUNCIATION_MAP:
                value = PRONUNCIATION_MAP[chunk]
                if chunk == "y" and lower[index + 1 : index + 2] not in _SEMIVOWEL_TRIGGERS:
                    value = SEMIVOWEL_NUCLEUS  # 核の y（例 sylva）は母音として読む
                out.append(value)
                index += size
                break
        else:
            out.append(lower[index])
            index += 1
    return "".join(out)


def to_phonetic(
    text: str,
    design: dict[str, Any] | None = None,
    *,
    gap_marker: str = DEFAULT_GAP_MARKER,
    passthrough: Iterable[str] = (),
) -> str:
    """音韻表現（docs/design.md 3.5-1）。音節を `.`、語を ` | ` で区切る。

    `design` は任意で、省略すると既定の音節構造を使う。透過語は綴りのまま、欠落
    マーカーは休止（` | … | `）になる。
    """
    return WORD_SEPARATOR.join(_render_words(text, design, gap_marker, passthrough, ipa=False))


def pronunciation_guide(
    text: str,
    design: dict[str, Any] | None = None,
    *,
    gap_marker: str = DEFAULT_GAP_MARKER,
    passthrough: Iterable[str] = (),
) -> str:
    """IPA 近似の発音ガイド（docs/design.md 3.5-1、FR-05）。外部 TTS への入力に使う。

    写像は `PRONUNCIATION_MAP` だけに依る決定的な処理で、同じ入力は常に同じ結果になる。
    """
    return WORD_SEPARATOR.join(_render_words(text, design, gap_marker, passthrough, ipa=True))


def conlang_to_katakana(
    text: str,
    design: dict[str, Any] | None = None,
    *,
    gap_marker: str = DEFAULT_GAP_MARKER,
    passthrough: Iterable[str] = (),
) -> str:
    """Convert Latin conlang phrase into smooth Japanese katakana reading."""
    custom_map = ((design or {}).get("reading_map") or {}) if isinstance(design, dict) else {}
    keep = _passthrough_set(passthrough)
    marker = str(gap_marker or DEFAULT_GAP_MARKER)
    rules: list[tuple[str, str]] = [
        ("sarae", "サラエ"),
        ("rasso", "ラッソ"),
        ("shaashiaa", "シャアシア"),
        ("shaashieal", "シャアシエアル"),
        ("shaashi", "シャアシ"),
        ("shaasho", "シャアショ"),
        ("shaash", "シャアシュ"),
        ("zhemshen", "ジェムシェン"),
        ("sheshi", "シェシ"),
        ("shesh", "シェシュ"),
        ("zhemsh", "ジェムシュ"),
        ("zhem", "ジェム"),
        ("zhaa", "ジャア"),
        ("zaar", "ザール"),
        ("veal", "ヴェアル"),
        ("siel", "シエル"),
        ("siem", "シエム"),
        ("sia", "シア"),
        ("rael", "ラエル"),
        ("raae", "ラエ"),
        ("shaa", "シャア"),
        ("sha", "シャ"),
        ("she", "シェ"),
        ("shi", "シ"),
        ("sho", "ショ"),
        ("shu", "シュ"),
        ("sh", "シュ"),
        ("zha", "ジャ"),
        ("zhe", "ジェ"),
        ("zhi", "ジ"),
        ("zho", "ジョ"),
        ("zhu", "ジュ"),
        ("zh", "ジュ"),
        ("cha", "チャ"),
        ("che", "チェ"),
        ("chi", "チ"),
        ("cho", "チョ"),
        ("chu", "チュ"),
        ("ch", "チュ"),
        ("tha", "サ"),
        ("the", "セ"),
        ("thi", "シ"),
        ("tho", "ソ"),
        ("thu", "ス"),
        ("th", "ス"),
        ("tsa", "ツァ"),
        ("tse", "ツェ"),
        ("tsi", "ツィ"),
        ("tso", "ツォ"),
        ("tsu", "ツ"),
        ("ts", "ツ"),
        ("kaa", "カー"),
        ("raa", "ラー"),
        ("maa", "マー"),
        ("naa", "ナー"),
        ("saa", "サー"),
        ("vaa", "ヴァー"),
        ("faa", "ファー"),
        ("laa", "ラー"),
        ("zaa", "ザー"),
        ("aa", "アー"),
        ("ka", "カ"), ("ke", "ケ"), ("ki", "キ"), ("ko", "コ"), ("ku", "ク"),
        ("sa", "サ"), ("se", "セ"), ("si", "シ"), ("so", "ソ"), ("su", "ス"),
        ("ta", "タ"), ("te", "テ"), ("ti", "ティ"), ("to", "ト"), ("tu", "トゥ"),
        ("na", "ナ"), ("ne", "ネ"), ("ni", "ニ"), ("no", "ノ"), ("nu", "ヌ"),
        ("ha", "ハ"), ("he", "ヘ"), ("hi", "ヒ"), ("ho", "ホ"), ("hu", "フ"),
        ("fa", "ファ"), ("fe", "フェ"), ("fi", "フィ"), ("fo", "フォ"), ("fu", "フ"),
        ("ma", "マ"), ("me", "メ"), ("mi", "ミ"), ("mo", "モ"), ("mu", "ム"),
        ("ya", "ヤ"), ("ye", "イェ"), ("yi", "イ"), ("yo", "ヨ"), ("yu", "ユ"),
        ("ra", "ラ"), ("re", "レ"), ("ri", "リ"), ("ro", "ロ"), ("ru", "ル"),
        ("la", "ラ"), ("le", "レ"), ("li", "リ"), ("lo", "ロ"), ("lu", "ル"),
        ("wa", "ワ"), ("we", "ウェ"), ("wi", "ウィ"), ("wo", "ウォ"), ("wu", "ウ"),
        ("va", "ヴァ"), ("ve", "ヴェ"), ("vi", "ヴィ"), ("vo", "ヴォ"), ("vu", "ヴ"),
        ("za", "ザ"), ("ze", "ゼ"), ("zi", "ジ"), ("zo", "ゾ"), ("zu", "ズ"),
        ("ga", "ガ"), ("ge", "ゲ"), ("gi", "ギ"), ("go", "ゴ"), ("gu", "グ"),
        ("da", "ダ"), ("de", "デ"), ("di", "ディ"), ("do", "ド"), ("du", "ドゥ"),
        ("ba", "バ"), ("be", "ベ"), ("bi", "ビ"), ("bo", "ボ"), ("bu", "ブ"),
        ("pa", "パ"), ("pe", "ペ"), ("pi", "ピ"), ("po", "ポ"), ("pu", "プ"),
        ("a", "ア"), ("e", "エ"), ("i", "イ"), ("o", "オ"), ("u", "ウ"), ("y", "イ"),
        ("n", "ン"), ("m", "ム"), ("r", "ル"), ("l", "ル"), ("s", "ス"),
        ("k", "ク"), ("t", "ト"), ("v", "ヴ"), ("z", "ズ"), ("f", "フ"),
        ("g", "グ"), ("d", "ド"), ("b", "ブ"), ("p", "プ"), ("x", "クス"),
    ]
    if isinstance(custom_map, dict) and custom_map:
        extra = sorted(((str(k).lower(), str(v)) for k, v in custom_map.items() if str(k)), key=lambda kv: -len(kv[0]))
        rules = extra + rules

    rendered_words: list[str] = []
    for raw_word in _words(text, design):
        if marker and raw_word == marker:
            rendered_words.append(PAUSE)
            continue
        if raw_word.lower() in keep:
            rendered_words.append(raw_word)
            continue
        w = raw_word.lower()
        out: list[str] = []
        idx = 0
        while idx < len(w):
            matched = False
            for src, dst in rules:
                if w.startswith(src, idx):
                    out.append(dst)
                    idx += len(src)
                    matched = True
                    break
            if not matched:
                out.append(w[idx])
                idx += 1
        rendered_words.append("".join(out))
    return " ".join(rendered_words)


# --- 音声 ------------------------------------------------------------------


def is_wav(data: bytes) -> bool:
    """Check the RIFF/WAVE container so callers never serve unplayable audio."""
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


_VOWEL_FORMANTS: dict[str, tuple[float, float, float]] = {
    "a": (730.0, 1090.0, 2440.0),
    "e": (530.0, 1840.0, 2480.0),
    "i": (270.0, 2290.0, 3010.0),
    "o": (570.0, 840.0, 2410.0),
    "u": (300.0, 870.0, 2240.0),
    "y": (270.0, 2100.0, 2800.0),
}


def synthesize_tone_wav(text: str) -> bytes:
    """Deterministic formant-based local speech synthesis (replaces raw sine beeps)."""
    sample_rate = 16000
    cleaned = str(text or "na").strip() or "na"
    frames = bytearray()
    phase = 0.0

    for idx, ch in enumerate(cleaned.lower()):
        if ch in {"—", "…"}:
            frames += b"\x00\x00" * int(sample_rate * 0.22)
            continue
        if ch.isspace() or ch in {"-", "|", "."}:
            silence_samples = int(sample_rate * 0.055)
            frames += b"\x00\x00" * silence_samples
            continue
        f0 = 145.0 + ((idx % 5) - 2) * 3.5
        if ch in _VOWEL_FORMANTS:
            f1, f2, f3 = _VOWEL_FORMANTS[ch]
            duration = 0.085
            samples = int(sample_rate * duration)
            for i in range(samples):
                t = i / sample_rate
                env = math.sin(math.pi * i / samples) ** 0.45
                glottal = (
                    0.55 * math.sin(2 * math.pi * f0 * t + phase)
                    + 0.30 * math.sin(2 * math.pi * (f0 * 2) * t)
                    + 0.15 * math.sin(2 * math.pi * (f0 * 3) * t)
                )
                reson = (
                    0.50 * math.sin(2 * math.pi * f1 * t)
                    + 0.32 * math.sin(2 * math.pi * f2 * t)
                    + 0.14 * math.sin(2 * math.pi * f3 * t)
                )
                val = int(11000 * env * (0.55 * glottal + 0.45 * reson))
                val = max(-32767, min(32767, val))
                frames += int(val).to_bytes(2, "little", signed=True)
            phase += 0.35
        else:
            # Consonant approximation: soft fricative / nasal / liquid transition
            duration = 0.045
            samples = int(sample_rate * duration)
            is_fricative = ch in {"s", "z", "f", "v", "h", "x"}
            is_voiced = ch in {"m", "n", "l", "r", "v", "z", "b", "d", "g", "w", "j"}
            c_freq = 1800.0 if is_fricative else (380.0 + (ord(ch) % 7) * 90.0)
            for i in range(samples):
                t = i / sample_rate
                env = math.sin(math.pi * i / samples) ** 0.6
                pseudo_noise = math.sin(2 * math.pi * c_freq * t) * math.cos(2 * math.pi * (c_freq * 1.37) * t)
                voiced_bar = math.sin(2 * math.pi * f0 * t) if is_voiced else 0.0
                mix = (0.55 * voiced_bar + 0.45 * pseudo_noise) if is_voiced else (0.75 * pseudo_noise)
                val = int(7500 * env * mix)
                val = max(-32767, min(32767, val))
                frames += int(val).to_bytes(2, "little", signed=True)

    if not frames:
        frames += b"\x00\x00" * int(sample_rate * 0.05)

    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return out.getvalue()


def synthesize_openai_compatible(
    text: str,
    cfg: OpenAICompatibleTTSConfig | None = None,
    *,
    voice: str | None = None,
) -> bytes:
    """外部 TTS で wav を作る。`voice` は設定の `voice` より優先する（docs/design.md 3.5-2）。"""
    cfg = cfg or OpenAICompatibleTTSConfig.from_env()
    api_key = os.getenv(cfg.api_key_env)
    if not api_key:
        raise RuntimeError(f"{cfg.api_key_env} is not set")

    endpoint = cfg.api_base.rstrip("/") + "/audio/speech"
    payload = {
        "model": cfg.model,
        "voice": str(voice).strip() if voice and str(voice).strip() else cfg.voice,
        "input": text,
        "response_format": "wav",
    }
    req = request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
        },
        method="POST",
    )
    with request.urlopen(req, timeout=60) as resp:
        audio = resp.read()

    if not is_wav(audio):
        raise RuntimeError("TTS response is not a playable wav payload")
    return audio


def synthesize_with_fallback(
    text: str,
    engine: str,
    tts_config: OpenAICompatibleTTSConfig | None,
    *,
    voice: str | None = None,
    guide: str | None = None,
) -> tuple[bytes, str]:
    """Synthesize wav audio, always degrading to the local engine on failure.

    外部 TTS へ渡すのは綴りではなく発音ガイド（FR-05）。`guide` が無ければ
    `pronunciation_guide(text)` を使う。`voice` は要求単位の声の指定。
    Returns the audio and the engine that actually produced it.
    """
    if engine in {"openai", "auto"} and tts_config is not None:
        try:
            spoken = str(guide).strip() if guide and str(guide).strip() else pronunciation_guide(text)
            return synthesize_openai_compatible(spoken, tts_config, voice=voice), "openai"
        except Exception:
            return synthesize_tone_wav(text), "local"
    return synthesize_tone_wav(text), "local"
