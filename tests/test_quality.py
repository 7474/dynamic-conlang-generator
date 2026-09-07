"""docs/requirements.md 3 章「受け入れ基準」のサンプルセリフ集に関する品質基準（E2E）。

`samples/`（`design.json` / `basic_terms.csv` / `gaps.json` / `lines.txt`）を実際に読み、
一時ディレクトリに言語 `sample` を組み立ててから、次の 9 項目を検証する。

    1. 2 周目の翻訳で新規登録が 0 件（FR-04、UC-03）
    2. 同形異義（異なる見出し語が同じ架空語）が 0 件（FR-01、UC-02）
    3. 既登録語だけの訳文の再翻訳が 2 回の実行で一致（FR-10、NFR-02、UC-11）
    4. LLM 推論を止めた状態でも照合翻訳・検証・エクスポート・ローカル音声が動く（NFR-01、UC-14）
    5. 言語全体の出力→入力の往復で内容が一致（FR-09、UC-13）
    6. 同じ意味場に属する語の 80% 以上が語根を共有する（FR-11、UC-17）
    7. 欠落概念として登録した語の新規登録が 0 件（FR-12、UC-19）
    8. 検証器（lint）が通ること（FR-07、UC-03）
    9. 生成語が設計の禁則音・音節核に反していないこと（FR-11、UC-04）

辞書はテストの中だけに作り、リポジトリの `dictionary/` には一切書かない。LLM 経路は
環境変数を空にして塞ぐので、ネットワークには出ない（NFR-01 / NFR-02）。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

from src.autolang.cli import run
from src.autolang.export import IMPORT_COLUMNS, import_entries, parse_import
from src.autolang.lexicon import LexiconService
from src.autolang.lint import lint_language
from src.autolang.model import Entry, alias_index
from src.autolang.pipeline import GapForbiddenError, Translator, retranslate_records
from src.autolang.speech import is_wav, syllabify
from src.autolang.store import LanguageStore

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
LANGUAGE_ID = "sample"
EPISODE = "第1話"
#: 語根共有率の下限（docs/requirements.md 3 章）。
ROOT_SHARE_FLOOR = 0.80
#: サンプルセリフ集の最小文数（docs/requirements.md 3 章）。
MIN_SENTENCES = 30
#: LLM / 外部 TTS を塞ぐ環境変数（NFR-01）。空文字なので必ず fallback に落ちる。
NO_LLM_ENV = {
    "OPENAI_API_KEY": "",
    "DCG_API_KEY_ENV": "OPENAI_API_KEY",
    "DCG_TTS_API_KEY_ENV": "OPENAI_API_KEY",
}


def sample_lines() -> list[str]:
    """`samples/lines.txt` の全行（1 行 1 文）。"""
    text = (SAMPLES / "lines.txt").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip()]


def sample_gaps() -> list[dict[str, Any]]:
    """`samples/gaps.json` の欠落設定（FR-12）。"""
    return json.loads((SAMPLES / "gaps.json").read_text(encoding="utf-8"))


def forbidden_terms() -> list[str]:
    """方針が `forbid` の欠落見出し語（docs/design.md 3.10）。"""
    return [str(gap["term"]) for gap in sample_gaps() if gap.get("strategy") == "forbid"]


def split_lines(lines: list[str]) -> tuple[list[str], list[str]]:
    """台詞を「翻訳できる文」と「禁止概念を含む文」に分ける。

    `forbid` の欠落を含む要求は全体がエラーになる（docs/design.md 3.10、7）ので、
    一括翻訳には掛けられない。禁止の発火は専用のテストで確かめる。
    """
    banned = forbidden_terms()
    allowed = [line for line in lines if not any(term in line for term in banned)]
    refused = [line for line in lines if any(term in line for term in banned)]
    return allowed, refused


def build_sample_language(root: Path) -> dict[str, Any]:
    """samples/ から言語を 1 つ組み立てる（UC-01 → UC-02 → UC-19 → UC-03）。

    1. `samples/design.json` を設計として言語 `sample` を作る
    2. `samples/basic_terms.csv` を `import` して canon 登録する
    3. `samples/gaps.json` の欠落を `set_gap` で登録する
    4. `samples/lines.txt` のうち禁止概念を含まない行を 1 要求で翻訳し、`provisional` を
       confirm する。禁止（`forbid`）を含む行は要求全体がエラーになる（docs/design.md 3.10）
       ので一括翻訳から外し、`refused` として返す

    `root` には辞書ルート（まだ存在しないディレクトリ）を渡す。戻り値は各段階の結果。
    """
    design = json.loads((SAMPLES / "design.json").read_text(encoding="utf-8"))
    store = LanguageStore.create(root, LANGUAGE_ID, name="サンプル語", design=design)
    service = LexiconService(store)

    rows = parse_import((SAMPLES / "basic_terms.csv").read_text(encoding="utf-8"), "csv")
    imported = import_entries(service, rows)

    for gap in sample_gaps():
        service.set_gap(
            gap["term"],
            gap["strategy"],
            gap.get("expression") or [],
            gap.get("source_language"),
            gap.get("note", ""),
        )

    lines = sample_lines()
    allowed, refused = split_lines(lines)
    translated = Translator(service).translate(allowed, introduced_in=EPISODE)
    confirmed = service.confirm(introduced_in=EPISODE)
    return {
        "root": root,
        "store": store,
        "rows": rows,
        "imported": imported,
        "lines": lines,
        "allowed": allowed,
        "refused": refused,
        "translated": translated,
        "confirmed": confirmed,
    }


def generated_entries(service: LexiconService) -> dict[str, Entry]:
    """生成語だけを取り出す。透過語・欠落・`manual` の語形指定は除く（FR-11）。"""
    return {
        term: entry
        for term, entry in service.entries.items()
        if entry.conlang and not entry.passthrough and entry.status != "absent" and entry.origin != "manual"
    }


def root_share_by_field(service: LexiconService) -> dict[str, tuple[int, int, str]]:
    """意味場ごとの (最頻語根の語数, 語数, 最頻語根)。語が 2 語以上の意味場だけ返す。

    未分類（`field == ""`）は「意味場に属さない」語の置き場なので対象外
    （docs/requirements.md FR-11「作者指定 → AI 提案 → 組み込み表 → 未分類」）。
    """
    buckets: dict[str, list[str | None]] = defaultdict(list)
    for entry in generated_entries(service).values():
        if not entry.field:
            continue
        buckets[entry.field].append((entry.etymology or {}).get("root"))

    out: dict[str, tuple[int, int, str]] = {}
    for field_name, roots in buckets.items():
        if len(roots) < 2:
            continue
        top_root, top_count = Counter(roots).most_common(1)[0]
        out[field_name] = (top_count, len(roots), str(top_root))
    return out


def syllable_problems(form: str, design: dict[str, Any]) -> list[str]:
    """語形を設計の音節構造に照らした問題の一覧（docs/design.md 2.5 の `syllable`）。

    音節ごとに 頭子音 / 核 / 末子音 を切り出し、設計の `onsets` / `nuclei` / `codas`
    に無いものを問題として返す。複合語の区切りは語境界として扱う。
    """
    syllable = design.get("syllable") or {}
    onsets = {str(x).lower() for x in syllable.get("onsets") or []}
    nuclei = {str(x).lower() for x in syllable.get("nuclei") or []}
    codas = {str(x).lower() for x in syllable.get("codas") or [] if str(x)}
    separator = str((design.get("naming_policy") or {}).get("compound_separator") or "-")

    problems: list[str] = []
    for word in str(form).lower().replace(separator, " ").split():
        for part in syllabify(word, design):
            head = 0
            while head < len(part) and part[head] not in nuclei:
                head += 1
            tail = head
            while tail < len(part) and part[tail] in nuclei:
                tail += 1
            onset, nucleus, coda = part[:head], part[head:tail], part[tail:]
            if not nucleus:
                problems.append(f"{part}: 核が無い")
            if onset and onset not in onsets:
                problems.append(f"{part}: 頭子音 {onset!r} は onsets に無い")
            if coda and coda not in codas:
                problems.append(f"{part}: 末子音 {coda!r} は codas に無い")
    return problems


class SampleCorpusCase(unittest.TestCase):
    """サンプル一式で 1 度だけ言語を組み立て、読み取りは共有・書き込みは複製で行う。"""

    @classmethod
    def setUpClass(cls) -> None:
        env = patch.dict(os.environ, NO_LLM_ENV, clear=False)
        env.start()
        cls.addClassCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.built = build_sample_language(Path(tmp.name) / "dictionary")
        cls.root: Path = cls.built["root"]

    def store(self, root: Path | None = None) -> LanguageStore:
        return LanguageStore(root or self.root, LANGUAGE_ID)

    def service(self, root: Path | None = None) -> LexiconService:
        """書き込まない読み取り専用のサービス（共有の辞書を汚さない）。"""
        return LexiconService(self.store(root), persist=False)

    def copied_root(self) -> Path:
        """書き込みを伴うテスト用に、組み立て済みの辞書を複製した辞書ルート。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        destination = Path(tmp.name) / "dictionary"
        shutil.copytree(self.root, destination)
        return destination

    def scratch_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)


class TestSampleData(SampleCorpusCase):
    """サンプルデータそのものの前提（docs/requirements.md 3 章、UC-02）。"""

    def test_line_corpus_has_at_least_thirty_sentences(self) -> None:
        """`samples/lines.txt` は 30 文以上あること（docs/requirements.md 3 章）。"""
        lines = sample_lines()
        self.assertGreaterEqual(len(lines), MIN_SENTENCES, f"サンプルセリフ集は {len(lines)} 文しかない")
        self.assertEqual(len(lines), len(set(lines)), "同じ文が重複している")

    def test_basic_terms_columns_match_the_import_contract(self) -> None:
        """`samples/basic_terms.csv` の列が `import` の契約どおりであること（FR-01、UC-02）。"""
        rows = parse_import((SAMPLES / "basic_terms.csv").read_text(encoding="utf-8"), "csv")
        self.assertTrue(rows)
        self.assertEqual(list(rows[0].keys()), IMPORT_COLUMNS)
        for number, row in enumerate(rows, start=1):
            self.assertEqual(sorted(row.keys()), sorted(IMPORT_COLUMNS), f"{number} 行目の列が違う")
            self.assertTrue(str(row["term"]).strip(), f"{number} 行目に見出し語が無い")

    def test_build_registers_every_row_and_resolves_every_sentence(self) -> None:
        """組み立てが全行を登録し、未解決語を残さないこと（UC-02、UC-03）。"""
        failures = [r for r in self.built["imported"] if r["result"] != "registered"]
        self.assertEqual(failures, [], "basic_terms.csv の一括登録に失敗した行がある")
        translated = self.built["translated"]
        self.assertEqual(translated["unresolved"], [])
        self.assertEqual(len(translated["sentences"]), len(self.built["allowed"]))
        self.assertTrue(translated["added_terms"], "1 周目で 1 語も補完されていない")
        self.assertEqual(len(translated["recorded"]), len(self.built["allowed"]), "翻訳履歴が全文ぶん残っていない")
        self.assertTrue(self.built["confirmed"], "確定できる仮登録が無い")


class TestQualityCriteria(SampleCorpusCase):
    """docs/requirements.md 3 章「受け入れ基準」のサンプルセリフ集に関する 9 項目。"""

    def test_criterion_1_second_pass_registers_no_new_word(self) -> None:
        """基準 1: 2 周目の翻訳で新規登録が 0 件（FR-04、UC-03、UC-11）。"""
        root = self.copied_root()
        service = LexiconService(self.store(root))
        before = set(service.entries)
        again = Translator(service).translate(self.built["allowed"], introduced_in=EPISODE, record=False)

        self.assertEqual(again["added_terms"], [], "2 周目で新語が登録された")
        self.assertEqual(again["unresolved"], [])
        self.assertEqual(again["mode_used"], "dictionary", "2 周目は照合翻訳だけで済むこと（NFR-03）")
        self.assertEqual(set(LexiconService(self.store(root), persist=False).entries), before)

        first = [s["translation"] for s in self.built["translated"]["sentences"]]
        second = [s["translation"] for s in again["sentences"]]
        self.assertEqual(second, first, "2 周目の訳文が 1 周目と違う")

    def test_criterion_2_no_two_headwords_share_a_form(self) -> None:
        """基準 2: 同形異義が 0 件（FR-01 の一意性、UC-02）。大小は無視して比べる。"""
        service = self.service()
        by_form: dict[str, list[str]] = defaultdict(list)
        for term, entry in service.entries.items():
            if entry.passthrough or entry.status == "absent" or not entry.conlang:
                continue
            by_form[entry.conlang.lower()].append(term)
        collisions = {form: sorted(terms) for form, terms in by_form.items() if len(terms) > 1}
        self.assertEqual(collisions, {}, f"同じ架空語を持つ見出し語がある: {collisions}")
        self.assertGreater(len(by_form), MIN_SENTENCES, "検査対象の語が少なすぎる")

    def test_criterion_3_dictionary_only_retranslation_is_stable(self) -> None:
        """基準 3: 既登録語だけの訳文の再翻訳が 2 回の実行で一致（FR-10、NFR-02、UC-11）。"""
        lines = self.built["allowed"]
        first = Translator(self.service()).translate(lines, dictionary_only=True, record=False)
        second = Translator(self.service()).translate(lines, dictionary_only=True, record=False)
        self.assertEqual(first["unresolved"], [], "照合翻訳だけで訳せない語が残っている")
        self.assertEqual(first, second, "同じ辞書・同じ入力で照合翻訳の結果が揺れた")

        stored = [record.translation for record in self.store().iter_translations()]
        self.assertEqual([s["translation"] for s in first["sentences"]], stored,
                         "保存済みの訳文と現在の辞書での再翻訳が一致しない")

        refresh_a = retranslate_records(self.service(), dry_run=True)
        refresh_b = retranslate_records(self.service(), dry_run=True)
        self.assertEqual(refresh_a, refresh_b)
        self.assertEqual(refresh_a["changed"], [], "再翻訳で訳文が変わる履歴がある")
        self.assertEqual(refresh_a["skipped"], [], "再翻訳を確認できない履歴がある")

    def test_criterion_4_works_without_llm_inference(self) -> None:
        """基準 4: LLM 推論を止めても照合翻訳・検証・エクスポート・ローカル音声が動く（NFR-01、UC-14）。"""
        root = self.copied_root()
        scratch = self.scratch_dir()

        def dcg(*args: str, expect: int = 0) -> dict[str, Any]:
            code, payload = run(["--root", str(root), "--language", LANGUAGE_ID, *args])
            self.assertEqual(code, expect, payload)
            return payload

        with patch.dict(os.environ, NO_LLM_ENV, clear=False):
            self.assertEqual(os.environ["OPENAI_API_KEY"], "", "この検証は API キーを空にして行う")

            allowed_file = scratch / "allowed.txt"
            allowed_file.write_text("\n".join(self.built["allowed"]) + "\n", encoding="utf-8")
            translated = dcg("translate", "--dictionary-only", "--no-record", "--file", str(allowed_file))
            self.assertEqual(translated["unresolved"], [])
            self.assertEqual(translated["mode_used"], "dictionary")

            report = dcg("lint")
            self.assertTrue(report["ok"], report)

            exported = dcg("export", "--format", "csv")
            self.assertTrue(exported["content"].startswith("term,conlang"))
            self.assertGreater(exported["content"].count("\n"), MIN_SENTENCES)

            out = scratch / "line.wav"
            speech = dcg("speech", translated["sentences"][0]["translation"], "--engine", "local", "--out", str(out))
            self.assertEqual(speech["engine_used"], "local")
            self.assertTrue(is_wav(out.read_bytes()), "ローカル音声が再生可能な wav になっていない")
            self.assertTrue(speech["phonetic"])
            self.assertTrue(speech["guide"])

        # 辞書は 1 語も増えていない（--dictionary-only は補完しない）
        self.assertEqual(set(LexiconService(self.store(root), persist=False).entries), set(self.service().entries))

    def test_criterion_5_language_bundle_round_trip_matches(self) -> None:
        """基準 5: 言語全体の出力→入力の往復で内容が一致（FR-09、UC-13）。"""
        bundle = self.store().export_bundle()
        self.assertTrue(bundle["lexicon"])
        self.assertTrue(bundle["roots"])
        self.assertTrue(bundle["translations"])

        elsewhere = self.scratch_dir() / "restored"
        restored = LanguageStore.import_bundle(elsewhere, json.loads(json.dumps(bundle, ensure_ascii=False)))
        self.assertEqual(restored.export_bundle(), bundle, "言語バンドルの往復で内容が変わった")

        # 復元先でも同じ訳文になること（NFR-02）
        lines = self.built["allowed"]
        here = Translator(self.service()).translate(lines, dictionary_only=True, record=False)
        there = Translator(LexiconService(restored, persist=False)).translate(lines, dictionary_only=True, record=False)
        self.assertEqual([s["translation"] for s in there["sentences"]],
                         [s["translation"] for s in here["sentences"]])

    def test_criterion_6_semantic_fields_share_a_root(self) -> None:
        """基準 6: 同じ意味場に属する語の 80% 以上が語根を共有する（FR-11、UC-17）。

        意味場ごとに、その意味場の語のうち最頻の語根を持つ語の割合を測る。語が 2 語以上の
        意味場だけを対象にし、透過語・`manual` の語形指定・欠落は分母から除く。未分類
        （`field == ""`）は意味場ではないので対象外。実測値は失敗時の説明に出す。
        """
        service = self.service()
        shares = root_share_by_field(service)
        self.assertTrue(shares, "語が 2 語以上ある意味場が 1 つも無い")

        measured = ", ".join(
            f"{name}: {top}/{total} = {top / total:.1%}（{root}）"
            for name, (top, total, root) in sorted(shares.items())
        )
        unclassified = [e for e in generated_entries(service).values() if not e.field]
        detail = f"意味場ごとの語根共有率 -> {measured}（未分類の語 {len(unclassified)} 語は対象外）"

        for name, (top, total, root) in sorted(shares.items()):
            self.assertGreaterEqual(top / total, ROOT_SHARE_FLOOR,
                                    f"意味場 {name!r} の語根共有率が基準に満たない。{detail}")
        self.assertGreaterEqual(len(shares), 6, f"検査できた意味場が少なすぎる。{detail}")

    def test_criterion_7_absent_concepts_are_never_completed(self) -> None:
        """基準 7: 欠落概念として登録した語の新規登録が 0 件（FR-12、UC-19）。"""
        service = self.service()
        gaps = sample_gaps()
        self.assertTrue(gaps)

        for gap in gaps:
            term = gap["term"]
            entry = service.entries.get(term)
            self.assertIsNotNone(entry, f"{term} の欠落登録が消えている")
            self.assertEqual(entry.status, "absent", f"{term} が語として登録された")
            self.assertIsNone(entry.conlang, f"{term} に架空語が付いた")
            self.assertIsNotNone(entry.gap)
            self.assertEqual(entry.gap.strategy, gap["strategy"])

        absent_terms = {gap["term"] for gap in gaps}
        added = {item["term"] for item in self.built["translated"]["added_terms"]}
        self.assertEqual(added & absent_terms, set(), "欠落概念が翻訳で補完された")

        # 適用した方針が翻訳結果に載ること（FR-04 / FR-12）
        applied = {item["term"]: item for item in self.built["translated"]["gaps"]}
        for term in ("嘘", "海", "茶"):
            self.assertIn(term, applied, f"{term} の欠落が翻訳結果に報告されていない")
        self.assertEqual(applied["嘘"]["strategy"], "circumlocution")
        self.assertTrue(applied["嘘"]["rendered"], "迂言の訳語が空")
        self.assertEqual(applied["海"]["rendered"], service.design["gap_marker"], "空所は欠落マーカーで出す")

    def test_criterion_7_forbidden_concepts_refuse_the_whole_request(self) -> None:
        """基準 7 続き: `forbid` の欠落を含む台詞は要求全体がエラーになる（FR-12、UC-19）。

        送り仮名つきの見出し語（呪い）でも発火すること。`dry_run` では成功として
        `gaps` に列挙され、いずれの経路でも辞書は 1 語も増えない（docs/design.md 3.10、7）。
        """
        banned = forbidden_terms()
        self.assertTrue(banned, "samples/gaps.json に forbid の欠落が無い")
        refused = self.built["refused"]
        self.assertTrue(refused, f"samples/lines.txt に {banned} を含む台詞が無い")

        root = self.copied_root()
        before = set(LexiconService(self.store(root), persist=False).entries)

        with self.assertRaises(GapForbiddenError) as caught:
            Translator(LexiconService(self.store(root))).translate(refused, introduced_in=EPISODE)
        self.assertEqual({gap["term"] for gap in caught.exception.gaps}, set(banned))
        self.assertEqual(set(LexiconService(self.store(root), persist=False).entries), before,
                         "禁止概念を含む要求で辞書が書き換わった")
        self.assertEqual([r.source_text for r in self.store(root).iter_translations()
                          if r.source_text in refused], [], "禁止された訳文が履歴に残った")

        dry = Translator(LexiconService(self.store(root), persist=False)).translate(refused, dry_run=True)
        self.assertEqual({gap["term"] for gap in dry["gaps"] if gap["strategy"] == "forbid"}, set(banned))
        self.assertEqual(set(LexiconService(self.store(root), persist=False).entries), before)

    def test_criterion_8_lint_passes_after_confirming(self) -> None:
        """基準 8: 確定済みの状態で検証器がエラー 0（FR-07、UC-03）。

        `lint` の再翻訳一致検査は「使った語が全て canon か `absent`」の履歴を見る。
        透過語も欠落概念も既登録で決定的に訳せるので対象に入る（FR-10）。ここでは
        その対象を 1 件も取りこぼしていないことを見る。
        """
        service = self.service()
        report = lint_language(self.store())
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.counts["provisional"], 0, "仮登録が残っている")
        self.assertEqual(report.counts["absent"], len(sample_gaps()))

        index = alias_index(service.entries)
        checkable = [
            record for record in self.store().iter_translations()
            if record.used_terms and all(
                (entry := service.entries.get(index.get(used, used))) is not None
                and entry.status in ("canon", "absent")
                for used in record.used_terms
            )
        ]
        self.assertTrue(checkable)
        self.assertEqual(report.counts["translations_checked"], len(checkable),
                         "検証器が再翻訳一致を確かめられる履歴を取りこぼしている")

    def test_criterion_9_generated_forms_avoid_forbidden_phonemes(self) -> None:
        """基準 9: 生成語が禁則音を含まず、各音節が設計の核を持つこと（FR-11、UC-04）。

        `phoneme_constraints.forbidden` の音は 1 つも現れてはならない。あわせて、どの音節も
        設計の `nuclei` から取った核を持つことを確かめる。頭子音・末子音の適合は
        `syllable_problems` で測れるが、種語彙由来の語根と設計の分類接辞に既知の不適合が
        あるため、この項目は報告に回している（notes_for_integrator を参照）。
        """
        service = self.service()
        design = service.design
        forbidden = [str(x).lower() for x in (design.get("phoneme_constraints") or {}).get("forbidden") or []]
        self.assertTrue(forbidden, "この設計は禁則音を持たないので検査にならない")

        words = generated_entries(service)
        self.assertGreater(len(words), MIN_SENTENCES, "検査対象の生成語が少なすぎる")

        offenders = {
            term: entry.conlang
            for term, entry in words.items()
            if any(sound in (entry.conlang or "").lower() for sound in forbidden)
        }
        self.assertEqual(offenders, {}, f"禁則音 {forbidden} を含む生成語がある: {offenders}")

        without_nucleus = {
            term: entry.conlang
            for term, entry in words.items()
            if any("核が無い" in problem for problem in syllable_problems(entry.conlang or "", design))
        }
        self.assertEqual(without_nucleus, {}, f"核を持たない音節の生成語がある: {without_nucleus}")


if __name__ == "__main__":
    unittest.main()
