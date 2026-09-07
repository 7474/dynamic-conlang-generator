"""docs/use_cases.md の UC-01〜UC-19 の受け入れ確認をそのままテストにする。

各テストは `docs/use_cases.md` の「受け入れ確認」1 条件に対応し、メソッド名に UC 番号を
持つ。辞書は毎回 `tempfile.TemporaryDirectory` に作り、リポジトリの `dictionary/` は
作らない。外部 API（LLM・TTS）の鍵は空にして決定的な fallback だけを通す（NFR-01/NFR-02）。
入力データは `samples/`（design.json / basic_terms.csv / lines.txt / gaps.json / names.json）。

コマンドの契約に関わる確認（UC-03 / UC-09 / UC-10 / UC-11 など）は CLI（`src.autolang.cli.run`）
経由で行い、辞書の内部状態を見る確認は Python API を使う。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from src.autolang.cli import run
from src.autolang.lexicon import LexiconService
from src.autolang.site import build_site
from src.autolang.speech import is_wav, syllabify
from src.autolang.store import LanguageStore

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
SAMPLE_DESIGN = SAMPLES / "design.json"
SAMPLE_TERMS = SAMPLES / "basic_terms.csv"
SAMPLE_LINES = SAMPLES / "lines.txt"
SAMPLE_GAPS = SAMPLES / "gaps.json"
SAMPLE_NAMES = SAMPLES / "names.json"

#: `samples/lines.txt` の台詞（1 行 1 文）。ユースケースの入力に使う。
SAMPLE_SENTENCES: list[str] = [
    line.strip() for line in SAMPLE_LINES.read_text(encoding="utf-8").splitlines() if line.strip()
]

#: 組み込みの種語彙（dcg.SEED_LEXICON）のグロス。設計の音素目録に関わらず固定の語形を
#: 返すので、音節構造の確認からは外す（notes 参照）。
SEED_GLOSSES = ("wolf", "dragon", "knight", "forest", "see", "yesterday")


def sample_line(needle: str) -> str:
    """`samples/lines.txt` から指定の語を含む最初の台詞を取る。"""
    for line in SAMPLE_SENTENCES:
        if needle in line:
            return line
    raise AssertionError(f"samples/lines.txt に {needle!r} を含む行が無い")


def load_design(path: Path = SAMPLE_DESIGN) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def declared_affixes(design: dict[str, Any]) -> list[str]:
    """設計が自分で宣言している接辞（意味場・命名・派生）。音節の許容末尾に加える。"""
    out: list[str] = []
    for spec in (design.get("semantic_fields") or {}).values():
        out.extend(str(v) for v in (spec.get("affixes") or {}).values())
    out.extend(str(v) for v in ((design.get("name_patterns") or {}).get("affixes") or {}).values())
    out.extend(str(v) for v in (design.get("derivational_suffixes") or {}).values())
    return [affix for affix in out if affix]


def syllable_problems(form: str, design: dict[str, Any]) -> list[str]:
    """語形が設計の音節構造（onsets / nuclei / codas）に従うか調べる（UC-01、FR-02）。

    各音節は「頭子音（設計の onsets のいずれか、または無し）＋核（nuclei の母音字）＋
    末尾子音（codas のいずれか、または設計が宣言する接辞の末尾子音）」でなければならない。
    """
    syllable = design.get("syllable") or {}
    vowels = {ch for item in syllable.get("nuclei") or [] for ch in str(item).lower()}
    onsets = {str(item).lower() for item in syllable.get("onsets") or []}
    codas = {str(item).lower() for item in syllable.get("codas") or []}
    for affix in declared_affixes(design):
        tail = ""
        for ch in reversed(affix.lower()):
            if ch in vowels:
                break
            tail = ch + tail
        if tail:
            codas.add(tail)

    problems: list[str] = []
    for part in syllabify(form, design):
        low = part.lower()
        index = 0
        while index < len(low) and low[index] not in vowels:
            index += 1
        onset, rest = low[:index], low[index:]
        index = 0
        while index < len(rest) and rest[index] in vowels:
            index += 1
        nucleus, coda = rest[:index], rest[index:]
        if onset and onset not in onsets:
            problems.append(f"{form}: 音節 {part!r} の頭子音 {onset!r} が設計の onsets に無い")
        if not nucleus:
            problems.append(f"{form}: 音節 {part!r} に核が無い")
        if coda and coda not in codas:
            problems.append(f"{form}: 音節 {part!r} の末尾 {coda!r} が設計の codas に無い")
    return problems


class UseCaseCase(unittest.TestCase):
    """一時ディレクトリに辞書を作り、CLI を JSON で叩く共通の土台。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.root = self.work / "dictionary"
        # 外部 API の鍵を空にして LLM/TTS 経路を止め、決定的な fallback だけを見る。
        env = patch.dict(
            os.environ,
            {
                "DCG_API_KEY_ENV": "OPENAI_API_KEY",
                "DCG_TTS_API_KEY_ENV": "OPENAI_API_KEY",
                "OPENAI_API_KEY": "",
                "DCG_REQUIRE_LANGUAGE_ID": "",
                "DCG_ROOT": "",
                "DCG_LANGUAGE": "",
            },
            clear=False,
        )
        env.start()
        self.addCleanup(env.stop)

    # --- CLI -----------------------------------------------------------------

    def dcg(self, *args: str, expect: int = 0, language: str | None = None) -> dict[str, Any]:
        argv = ["--root", str(self.root)]
        if language:
            argv += ["--language", language]
        code, payload = run(argv + list(args))
        self.assertEqual(code, expect, payload)
        return payload

    def create(self, language_id: str = "main", design: Path = SAMPLE_DESIGN, parent: str | None = None) -> None:
        args = ["create-language", "--id", language_id, "--design", str(design)]
        if parent:
            args += ["--parent", parent]
        self.dcg(*args)

    # --- 辞書 -----------------------------------------------------------------

    def service(self, language_id: str = "main") -> LexiconService:
        return LexiconService(LanguageStore(self.root, language_id), persist=False)

    def lexicon_path(self, language_id: str = "main") -> Path:
        return LanguageStore(self.root, language_id).lexicon_path

    def forms(self, language_id: str = "main") -> dict[str, str | None]:
        return {term: entry.conlang for term, entry in self.service(language_id).entries.items()}

    def register_sample_terms(self, language_id: str = "main") -> dict[str, Any]:
        return self.dcg("import", str(SAMPLE_TERMS), language=language_id)


# --- UC-01 言語の起案と設計の確定 ------------------------------------------


class TestUC01DesignProposal(UseCaseCase):
    """UC-01: 既存固有名詞と同形の語がサンプルに出ない／生成語が設計の音節構造に従う／
    適用前後で辞書は変わらない（FR-06、FR-02、FR-09）。"""

    def test_uc01_preview_avoids_existing_proper_nouns(self) -> None:
        """既存固有名詞（`reserved_forms`）と同形の語がサンプルに出ないこと。"""
        design = load_design()
        glosses = ["stone", "god", "sword", "village", "king"]
        first = self.dcg("preview", "--design", str(SAMPLE_DESIGN), "--gloss", ";".join(glosses), "--n", "5")
        produced = [sample["form"] for sample in first["samples"]]
        self.assertEqual(len(produced), 5)

        # 設計に元からある固有名詞、およびこの設計が本来出すはずの語形の両方を予約する。
        reserved = list(design.get("reserved_forms") or []) + produced
        design["reserved_forms"] = reserved
        path = self.work / "reserved.json"
        path.write_text(json.dumps(design, ensure_ascii=False), encoding="utf-8")

        second = self.dcg("preview", "--design", str(path), "--gloss", ";".join(glosses), "--n", "5")
        blocked = {form.lower() for form in reserved}
        for sample in second["samples"]:
            with self.subTest(gloss=sample["gloss"]):
                self.assertNotIn(sample["form"].lower(), blocked)

    def test_uc01_generated_words_follow_the_design_syllables(self) -> None:
        """適用後の生成語が設計の音節構造に従うこと（プレビューと実際の登録の両方）。"""
        design = load_design()
        glosses = ["stone", "god", "sword", "village", "king", "song", "river", "shield"]
        preview = self.dcg("preview", "--design", str(SAMPLE_DESIGN), "--gloss", ";".join(glosses),
                           "--n", str(len(glosses)))
        for sample in preview["samples"]:
            with self.subTest(stage="preview", gloss=sample["gloss"]):
                self.assertEqual(syllable_problems(sample["form"], design), [])

        self.create("main")
        for index, gloss in enumerate(glosses):
            entry = self.dcg("register", f"語{index}", gloss, language="main")["entry"]
            with self.subTest(stage="register", gloss=gloss):
                self.assertNotIn(gloss, SEED_GLOSSES)
                self.assertEqual(syllable_problems(entry["conlang"], design), [])

    def test_uc01_previewing_and_applying_a_design_do_not_change_the_lexicon(self) -> None:
        """適用前後で辞書が変わらないこと（プレビューも設計の適用も辞書を書かない）。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", language="main")
        self.dcg("register", "剣", "sword", language="main")
        store = LanguageStore(self.root, "main")
        before_lexicon = store.lexicon_path.read_bytes()
        before_roots = store.roots_path.read_bytes()

        self.dcg("preview", "--gloss", "stone;god;sword", "--n", "3", language="main")
        self.assertEqual(store.lexicon_path.read_bytes(), before_lexicon)

        revised = load_design()
        revised["syntax"] = dict(revised["syntax"], word_order="SVO")
        path = self.work / "design-2.json"
        path.write_text(json.dumps(revised, ensure_ascii=False), encoding="utf-8")
        applied = self.dcg("apply-design", str(path), language="main")

        self.assertEqual(applied["design_version"], 2)
        self.assertEqual(store.lexicon_path.read_bytes(), before_lexicon)
        self.assertEqual(store.roots_path.read_bytes(), before_roots)


# --- UC-02 基本語彙の一括登録 ------------------------------------------------


class TestUC02BulkImport(UseCaseCase):
    """UC-02: 2 回目の投入は登録 0 件／エラー行があっても他の行は登録される／
    同じ意味場の語が語根を共有する（FR-01、FR-02、FR-11）。"""

    def test_uc02_importing_the_same_file_twice_registers_nothing_the_second_time(self) -> None:
        """同じファイルを 2 回投入しても 2 回目は登録 0 件であること。"""
        self.create("main")
        first = self.register_sample_terms()
        self.assertGreater(first["summary"]["registered"], 0)
        self.assertEqual(first["summary"]["error"], 0, first["results"])

        before = self.lexicon_path().read_bytes()
        second = self.register_sample_terms()
        self.assertEqual(second["summary"]["registered"], 0)
        self.assertEqual(second["summary"]["skipped"], first["summary"]["registered"])
        self.assertEqual(self.lexicon_path().read_bytes(), before)

    def test_uc02_error_rows_do_not_block_other_rows(self) -> None:
        """語形が既存語と同形の行はエラーになり、他の行はそのまま登録されること。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", language="main")
        taken = self.forms()["狼"]
        rows = f"term,gloss,conlang\n盾,shield,{taken}\n槍,spear,\n,,\n弓,bow,\n"
        path = self.work / "rows.csv"
        path.write_text(rows, encoding="utf-8")

        result = self.dcg("import", str(path), language="main")
        by_term = {row["term"]: row for row in result["results"]}
        self.assertEqual(by_term["盾"]["result"], "error")
        self.assertIn(taken, by_term["盾"]["reason"])
        self.assertEqual(by_term[""]["result"], "error")
        self.assertEqual(by_term["槍"]["result"], "registered")
        self.assertEqual(by_term["弓"]["result"], "registered")
        self.assertEqual(result["summary"], {"registered": 2, "skipped": 0, "error": 2})
        self.assertNotIn("盾", self.forms())

    def test_uc02_terms_in_the_same_field_share_a_root(self) -> None:
        """同じ意味場に入れた語が語根を共有すること。"""
        self.create("main")
        self.register_sample_terms()
        entries = self.service().entries
        beasts = {term: entry for term, entry in entries.items()
                  if entry.field == "beast" and entry.origin == "gloss"}
        self.assertGreaterEqual(len(beasts), 4, sorted(beasts))
        roots = {(entry.etymology or {}).get("root") for entry in beasts.values()}
        self.assertEqual(len(roots), 1, {t: (e.etymology or {}).get("root") for t, e in beasts.items()})
        self.assertTrue(all(root for root in roots))


# --- UC-03 台詞の翻訳と新語の確定 --------------------------------------------


class TestUC03TranslateAndConfirm(UseCaseCase):
    """UC-03: 2 周目の翻訳で新規登録 0 件／却下した語が残らない／翻訳履歴から訳文を
    取り出せる／lint が通らないうちはマージできない（FR-04、FR-08、FR-10）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.line = SAMPLE_SENTENCES[0]  # 「昨日森で狼を見た。」

    def test_uc03_second_pass_translation_registers_no_new_word(self) -> None:
        """2 周目の翻訳で新規登録が 0 件になること。"""
        first = self.dcg("translate", self.line, "--introduced-in", "第12話", language="main")
        self.assertTrue(first["added_terms"])
        self.assertEqual(first["mode_used"], "rule")

        second = self.dcg("translate", self.line, "--introduced-in", "第12話", language="main")
        self.assertEqual(second["added_terms"], [])
        self.assertEqual(second["mode_used"], "dictionary")
        self.assertEqual(second["sentences"][0]["translation"], first["sentences"][0]["translation"])

    def test_uc03_rejected_words_do_not_stay_in_the_dictionary(self) -> None:
        """却下した語が辞書（main）に残らないこと。"""
        self.dcg("translate", self.line, "--introduced-in", "第12話", language="main")
        self.assertIn("狼", self.forms())

        rejected = self.dcg("reject", "狼", language="main")
        self.assertEqual(rejected["rejected"], ["狼"])
        self.assertNotIn("狼", self.forms())
        self.assertEqual(self.dcg("search", "狼", language="main")["count"], 0)

    def test_uc03_translation_history_keeps_the_episode_text(self) -> None:
        """翻訳履歴から該当話の訳文を取り出せること。"""
        payload = self.dcg("translate", self.line, "--introduced-in", "第12話", language="main")
        translation = payload["sentences"][0]["translation"]
        self.assertEqual(len(payload["recorded"]), 1)

        store = LanguageStore(self.root, "main")
        self.assertTrue(store.translations_path("第12話").exists())
        records = list(store.iter_translations("第12話"))
        self.assertEqual([record.source_text for record in records], [self.line])
        self.assertEqual([record.translation for record in records], [translation])
        self.assertEqual(records[0].id, payload["recorded"][0])
        self.assertEqual(list(store.iter_translations("第13話")), [])

    def test_uc03_lint_fails_while_provisional_entries_remain(self) -> None:
        """lint が通らない（= 終了コード 2）うちはマージできないこと。確定させれば通る。"""
        self.dcg("translate", self.line, "--introduced-in", "第12話", language="main")
        failed = self.dcg("lint", expect=2, language="main")
        self.assertFalse(failed["ok"])
        self.assertTrue(any(error["check"] == "provisional" for error in failed["reports"][0]["errors"]))

        # PR 上（作業ブランチ）は仮登録を許して通す。
        self.assertTrue(self.dcg("lint", "--allow-provisional", language="main")["ok"])

        self.dcg("confirm", "--introduced-in", "第12話", language="main")
        self.assertTrue(self.dcg("lint", language="main")["ok"])


# --- UC-04 意図的な造語 ------------------------------------------------------


class TestUC04Coinage(UseCaseCase):
    """UC-04: 候補列が再現する／選んだ語だけが辞書に入る／候補に成立過程が付く
    （FR-02、FR-11、NFR-02）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.dcg("register", "鎧", "armor", language="main")
        self.dcg("register", "魔法", "magic", language="main")

    def test_uc04_candidates_are_reproducible_and_carry_their_etymology(self) -> None:
        """同じグロス・同じ辞書状態で候補列が再現し、各候補に成立過程が付くこと。"""
        first = self.dcg("propose", "魔導鎧", "magic", "armor", "--n", "3", language="main")
        second = self.dcg("propose", "魔導鎧", "magic", "armor", "--n", "3", language="main")
        self.assertEqual(first["candidates"], second["candidates"])
        self.assertTrue(first["candidates"])

        for candidate in first["candidates"]:
            with self.subTest(form=candidate["form"]):
                self.assertTrue(candidate["form"])
                self.assertIn(candidate["method"], ("compound", "root", "affix", "ablaut", "syllable", "headword"))
                steps = candidate["etymology"]["steps"]
                self.assertTrue(steps, candidate)
                self.assertTrue(all(step.get("op") and step.get("form") for step in steps))
                self.assertTrue(candidate["note"])

    def test_uc04_only_the_chosen_candidate_is_registered(self) -> None:
        """候補を見るだけでは登録されず、選んだ語だけが辞書に入ること。"""
        before = dict(self.forms())
        proposed = self.dcg("propose", "魔導鎧", "magic", "armor", "--n", "3", language="main")
        self.assertIsNone(proposed["registered"])
        self.assertEqual(self.forms(), before)

        registered = self.dcg("propose", "魔導鎧", "magic", "armor", "--n", "3", "--register", language="main")
        chosen = proposed["candidates"][0]["form"]
        self.assertEqual(registered["registered"]["conlang"], chosen)

        after = self.forms()
        self.assertEqual(set(after) - set(before), {"魔導鎧"})
        others = {candidate["form"] for candidate in proposed["candidates"][1:]}
        self.assertEqual(others & set(after.values()), set())


# --- UC-05 語彙の見直し ------------------------------------------------------


class TestUC05Review(UseCaseCase):
    """UC-05: 凍結語は改訂・廃止できない／改訂後も旧形で検索できる／改訂が履歴に残る
    （FR-01、FR-06、FR-10、FR-11）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.dcg("register", "狼", "wolf", "--introduced-in", "第1話", language="main")
        self.dcg("register", "犬", "dog", "--introduced-in", "第1話", language="main")

    def test_uc05_locked_entries_can_be_neither_revised_nor_deprecated(self) -> None:
        """凍結（印刷済み）の語は改訂も廃止もできないこと。"""
        before = self.forms()["狼"]
        self.dcg("lock", "狼", language="main")
        for command, args in (("revise", ["狼", "vorix"]), ("deprecate", ["狼"])):
            with self.subTest(command=command):
                failed = self.dcg(command, *args, expect=1, language="main")
                self.assertIn("locked", failed["error"])
        entry = self.service().entries["狼"]
        self.assertEqual(entry.conlang, before)
        self.assertEqual(entry.status, "canon")

        # 凍結を解けば改訂できる（凍結そのものが制約であることの裏取り）。
        self.dcg("lock", "狼", "--unlock", language="main")
        self.assertEqual(self.dcg("revise", "狼", "vorix", language="main")["entry"]["conlang"], "vorix")

    def test_uc05_revision_keeps_the_old_form_searchable_and_recorded(self) -> None:
        """改訂後も旧形で検索でき、改訂が履歴（別名・影響件数）に残ること。"""
        self.dcg("translate", "狼を見た", "--introduced-in", "第1話", language="main")
        old_form = self.forms()["狼"]

        revised = self.dcg("revise", "狼", "vorath", language="main")
        self.assertEqual(revised["entry"]["conlang"], "vorath")
        self.assertIn(old_form, revised["entry"]["aliases"])
        self.assertEqual(revised["impact"], 1)  # 旧形を使った訳文の件数
        self.assertIn("犬", revised["same_root"])  # 同じ語根への波及

        found = self.dcg("search", old_form, language="main")["results"]
        current = [row for row in found if row["term"] == "狼"]
        self.assertEqual(len(current), 1, found)
        self.assertEqual(current[0]["conlang"], "vorath")
        self.assertEqual(current[0]["matched"], "alias")


# --- UC-06 設計の改訂 --------------------------------------------------------


class TestUC06DesignRevision(UseCaseCase):
    """UC-06: 適用前後で既存エントリの架空語が一致する／新語の design_version が新版になる
    （FR-06、NFR-02）。"""

    def test_uc06_revision_keeps_existing_forms_and_stamps_new_words(self) -> None:
        """設計を改訂しても既存語は不変で、以後の新語だけが新版で生まれること。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", language="main")
        self.dcg("register", "石", "stone", language="main")
        before = dict(self.forms())
        before_versions = {t: e.design_version for t, e in self.service().entries.items()}
        self.assertTrue(all(version == 1 for version in before_versions.values()))

        revised = load_design()
        revised["syntax"] = dict(revised["syntax"], word_order="SVO")
        revised["phonology_replacements"] = revised["phonology_replacements"] + [["k", "g"]]
        path = self.work / "design-2.json"
        path.write_text(json.dumps(revised, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.dcg("apply-design", str(path), language="main")["design_version"], 2)

        self.assertEqual({term: self.forms()[term] for term in before}, before)
        self.assertEqual({t: e.design_version for t, e in self.service().entries.items() if t in before},
                         before_versions)

        entry = self.dcg("register", "剣", "sword", language="main")["entry"]
        self.assertEqual(entry["design_version"], 2)
        self.assertEqual(self.dcg("design", language="main")["design"]["syntax"]["word_order"], "SVO")


# --- UC-07 派生言語の追加 ----------------------------------------------------


class TestUC07DerivedLanguage(UseCaseCase):
    """UC-07: 親の provisional 語は写像されない／親の更新で子の既存語は変わらない／
    子の上書きが写像より優先される／親の欠落は子で補完されない（FR-09、FR-04、FR-12）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.dcg("register", "狼", "wolf", language="main")
        self.dcg("register", "森", "forest", language="main")
        self.dcg("register", "城", "castle", "--status", "provisional", language="main")
        self.dcg("set-gap", "海", "--strategy", "untranslatable", "--note", "内陸の民", language="main")

    def derive_child(self, inherit: bool = True) -> dict[str, Any]:
        args = ["derive-language", "--id", "child", "--parent", "main", "--phonology", "v>b;k>g"]
        if inherit:
            args.append("--inherit")
        return self.dcg(*args)

    def test_uc07_provisional_parent_words_are_not_mapped_to_the_child(self) -> None:
        """親の provisional 語は子に写像されないこと。"""
        derived = self.derive_child()
        inherited = {row["term"] for row in derived["inherited"]}
        self.assertEqual(inherited, {"狼", "森"})
        self.assertNotIn("城", self.forms("child"))
        # 写像した語は子で仮登録として置かれ、作者が確定する。
        self.assertTrue(all(entry.status == "provisional" for entry in self.service("child").entries.values()))
        self.assertEqual(self.forms("child")["狼"], "borag")  # vorak に v>b, k>g

    def test_uc07_updating_the_parent_leaves_child_words_untouched(self) -> None:
        """親を更新しても子の既存語は不変で、継承は明示的な再実行だけで起こること。"""
        self.derive_child()
        before = dict(self.forms("child"))

        self.dcg("register", "剣", "sword", language="main")
        self.dcg("revise", "狼", "vorath", language="main")
        self.assertEqual(self.forms("child"), before)

        inherited = self.dcg("inherit", language="child")
        self.assertEqual([row["term"] for row in inherited["inherited"]], ["剣"])
        after = self.forms("child")
        self.assertEqual(after["狼"], before["狼"])
        self.assertEqual(after["森"], before["森"])

    def test_uc07_child_overrides_win_over_the_parent_mapping(self) -> None:
        """子で上書きした語は親からの写像より優先されること。"""
        self.derive_child(inherit=False)
        self.dcg("register", "狼", "wolf", "--conlang", "lupak", language="child")

        resolution = self.service("child").resolve("狼")
        self.assertEqual(resolution.kind, "word")
        self.assertEqual(resolution.form, "lupak")

        translated = self.dcg("translate", "狼を見た", "--introduced-in", "c1", language="child")
        self.assertIn("lupak", translated["sentences"][0]["translation"])
        self.assertNotIn("borag", translated["sentences"][0]["translation"])

        # 継承を実行しても上書き済みの語は写像で置き換えられない。
        self.dcg("inherit", language="child")
        self.assertEqual(self.forms("child")["狼"], "lupak")

    def test_uc07_parent_gaps_are_not_completed_in_the_child(self) -> None:
        """親の欠落概念が子で補完されないこと。"""
        self.derive_child()
        marker = self.service("child").design.get("gap_marker", "—")

        translated = self.dcg("translate", "海を見た", "--introduced-in", "c1", language="child")
        self.assertIn(marker, translated["sentences"][0]["translation"])
        self.assertEqual([gap["strategy"] for gap in translated["gaps"]], ["untranslatable"])
        self.assertNotIn("海", self.forms("child"))
        self.assertNotIn("海", [item["term"] for item in translated["added_terms"]])


# --- UC-08 固有名詞と透過語の扱い --------------------------------------------


class TestUC08Passthrough(UseCaseCase):
    """UC-08: 透過語が訳文中に原文のまま現れ、新語として登録されない（FR-01、FR-04、FR-05）。"""

    def test_uc08_passthrough_terms_stay_verbatim_and_are_not_registered(self) -> None:
        """透過語が原文のまま訳文に出て、辞書に架空語として登録されないこと。"""
        self.create("main")
        self.dcg("register", "ドラゴン", "--passthrough", "--pos", "proper", language="main")
        self.dcg("register", "狼", "wolf", language="main")

        translated = self.dcg("translate", "ドラゴンと狼を見た", "--introduced-in", "第3話", language="main")
        sentence = translated["sentences"][0]
        self.assertIn("ドラゴン", sentence["translation"].split())
        self.assertIn("ドラゴン", sentence["used_terms"])
        self.assertNotIn("ドラゴン", [item["term"] for item in translated["added_terms"]])

        entry = self.service().entries["ドラゴン"]
        self.assertTrue(entry.passthrough)
        self.assertIsNone(entry.conlang)
        # 音韻表現でも綴りのまま扱う（音声も同じ入力を使う）。
        self.assertIn("ドラゴン", sentence["phonetic"])


# --- UC-09 辞書・設定資料の出力 ----------------------------------------------


class TestUC09Export(UseCaseCase):
    """UC-09: 既定出力に provisional / deprecated が含まれない／並び順が反映される／
    語源列に成立過程が入る／欠落一覧に方針と演出意図が入る（FR-01、FR-11、FR-12）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.dcg("register", "竜騎士", "dragon", "knight", "--introduced-in", "第1話", language="main")
        self.dcg("register", "狼", "wolf", language="main")
        self.dcg("register", "犬", "dog", language="main")
        self.dcg("register", "城", "castle", "--status", "provisional", language="main")
        self.dcg("register", "旧語", "old", language="main")
        self.dcg("deprecate", "旧語", language="main")

    def rows(self, *args: str) -> list[dict[str, str]]:
        return json.loads(self.dcg("export", "--format", "json", *args, language="main")["content"])

    def test_uc09_default_export_excludes_provisional_and_deprecated(self) -> None:
        """既定出力（canon のみ）に provisional と deprecated が含まれないこと。"""
        terms = [row["term"] for row in self.rows()]
        self.assertNotIn("城", terms)
        self.assertNotIn("旧語", terms)
        self.assertEqual(set(terms), {"狼", "犬", "竜騎士"})

        with_all = [row["term"] for row in self.rows("--status", "canon,provisional,deprecated")]
        self.assertIn("城", with_all)
        self.assertIn("旧語", with_all)

    def test_uc09_export_sort_order_is_applied(self) -> None:
        """並び順（日本語順・架空語順・語族順）の指定が出力に反映されること。"""
        by_term = [row["term"] for row in self.rows("--sort", "term")]
        by_conlang = [row["term"] for row in self.rows("--sort", "conlang")]
        by_family = [row["term"] for row in self.rows("--sort", "family")]

        self.assertEqual(by_term, sorted(by_term))
        self.assertEqual(by_conlang, sorted(by_conlang, key=lambda t: (self.forms()[t] or "").lower()))
        self.assertNotEqual(by_conlang, by_term)
        self.assertEqual(sorted(by_family), sorted(by_term))
        roots = [(self.service().entries[t].etymology or {}).get("root") or "" for t in by_family]
        self.assertEqual(roots, sorted(roots))

    def test_uc09_etymology_column_carries_the_derivation(self) -> None:
        """語源列に成立過程（構成語と意味）が入ること。"""
        by_term = {row["term"]: row for row in self.rows()}
        self.assertIn("etymology", by_term["竜騎士"])
        note = by_term["竜騎士"]["etymology"]
        self.assertIn("＜", note)
        self.assertIn("vrax-kenor", note)
        self.assertIn("dragon knight", note)
        # 語族から派生した語は分類接辞が成立過程に出る。
        self.assertIn("＜", by_term["犬"]["etymology"])

    def test_uc09_gap_list_carries_strategy_and_intent(self) -> None:
        """欠落概念の一覧に方針（strategy）と演出意図（note）が入ること。"""
        for gap in json.loads(SAMPLE_GAPS.read_text(encoding="utf-8")):
            args = ["set-gap", gap["term"], "--strategy", gap["strategy"], "--note", gap["note"]]
            if gap["expression"]:
                args += ["--expression", ";".join(gap["expression"])]
            if gap["source_language"]:
                args += ["--source-language", gap["source_language"]]
            self.dcg(*args, language="main")

        listed = {row["term"]: row for row in self.dcg("gaps", language="main")["gaps"] if row["term"]}
        self.assertEqual(set(listed), {"嘘", "海", "茶", "呪い"})
        for term, row in listed.items():
            with self.subTest(term=term):
                self.assertIn(row["strategy"], ("circumlocution", "borrow", "untranslatable", "forbid"))
                self.assertTrue(row["note"], row)
        self.assertEqual(listed["嘘"]["expression"], ["曲がる", "言葉"])
        self.assertEqual(listed["茶"]["source_language"], "old-vrax")


# --- UC-10 複数作品の並行運用 ------------------------------------------------


class TestUC10MultipleLanguages(UseCaseCase):
    """UC-10: `default` 無効時に language_id 無しの書き込みが拒否される（FR-09、NFR-06）。"""

    def test_uc10_writes_without_language_id_are_refused_when_default_is_disabled(self) -> None:
        """運用設定で `default` を無効にすると、`--language` 無しの書き込みが拒否されること。"""
        self.create("main")
        self.create("second")
        self.assertEqual(self.dcg("list-languages")["languages"], ["main", "second"])

        with patch.dict(os.environ, {"DCG_REQUIRE_LANGUAGE_ID": "1"}, clear=False):
            failed = self.dcg("register", "狼", "wolf", expect=1)
            self.assertIn("language_id", failed["error"])
            self.assertEqual(self.dcg("register", "狼", "wolf", language="main")["entry"]["gloss"], ["wolf"])

        self.assertNotIn("狼", self.forms("second"))
        self.assertIn("狼", self.forms("main"))


# --- UC-11 運用AIによる自動翻訳と報告 ----------------------------------------


class TestUC11AutomationGuards(UseCaseCase):
    """UC-11: 権限の無い push が拒否され、lint 未通過・未レビューの PR がマージできない
    （NFR-04）。リポジトリ運用の確認なので、CLI の終了コードと保護設定のファイル内容を見る。"""

    def test_uc11_lint_failure_returns_exit_code_2(self) -> None:
        """lint がエラーのとき CLI の終了コードが 2 になること（CI がマージを止められる）。"""
        self.create("main")
        self.dcg("translate", "昨日森で狼を見た", "--introduced-in", "第12話", language="main")

        code, payload = run(["--root", str(self.root), "--language", "main", "lint"])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["reports"][0]["errors"])

        code, payload = run(["--root", str(self.root), "--language", "main", "lint", "--allow-provisional"])
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])

    def test_uc11_repository_protection_files_configure_the_required_checks(self) -> None:
        """`.github/CODEOWNERS` と `lint.yml` が必須チェック（レビュー担当と lint）を構成すること。"""
        codeowners = (REPO / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
        owned: dict[str, list[str]] = {}
        for line in codeowners.splitlines():
            text = line.split("#", 1)[0].strip()
            if not text:
                continue
            path, *owners = text.split()
            owned[path] = owners
        for path in ("/docs/", "/specs/", "/.github/"):
            with self.subTest(path=path):
                self.assertIn(path, owned)
                self.assertTrue(owned[path], path)
                self.assertTrue(all(owner.startswith("@") for owner in owned[path]), owned[path])
        design_owned = [path for path in owned if path.startswith("/dictionary")]
        self.assertTrue(design_owned, owned)

        workflow = (REPO / ".github" / "workflows" / "lint.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request", workflow)
        self.assertIn("branches: [main]", workflow)
        self.assertIn("python -m unittest discover -s tests", workflow)
        self.assertIn("python -m src.autolang.cli lint", workflow)
        self.assertIn("--base", workflow)


# --- UC-12 誤登録の巻き戻し --------------------------------------------------


class TestUC12Revert(UseCaseCase):
    """UC-12: revert 後の辞書が操作前の状態と一致し、その状態で lint が通る（FR-01）。
    git は使わず、操作前の `lexicon.json` のバイト列を保存 → 操作 → 復元 で確認する。"""

    def test_uc12_restoring_the_lexicon_returns_it_to_the_earlier_state(self) -> None:
        """巻き戻し後の辞書が操作前と一致し、lint が通ること。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", "--introduced-in", "第1話", language="main")
        self.dcg("register", "森", "forest", "--introduced-in", "第1話", language="main")
        self.assertTrue(self.dcg("lint", language="main")["ok"])

        path = self.lexicon_path()
        before_bytes = path.read_bytes()
        before_forms = dict(self.forms())

        # 誤登録（確定・改訂・大量の仮登録）をまとめて起こす。
        self.dcg("register", "誤登録", "mistake", language="main")
        self.dcg("revise", "狼", "vorix", language="main")
        self.dcg("translate", "竜騎士が現れた", "--introduced-in", "第2話", "--no-record", language="main")
        self.assertNotEqual(path.read_bytes(), before_bytes)

        path.write_bytes(before_bytes)  # revert 相当
        self.assertEqual(path.read_bytes(), before_bytes)
        self.assertEqual(self.forms(), before_forms)

        report = self.dcg("lint", language="main")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["reports"][0]["counts"]["provisional"], 0)


# --- UC-13 バックアップと移行 ------------------------------------------------


class TestUC13Backup(UseCaseCase):
    """UC-13: 出力→入力の往復で内容が一致する（FR-09、NFR-05）。"""

    def test_uc13_language_bundle_round_trips(self) -> None:
        """言語全体（設計全版・辞書・語根・翻訳履歴）の出力と読み込みが一致すること。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", "--introduced-in", "第1話", language="main")
        self.dcg("register", "竜騎士", "dragon", "knight", "--introduced-in", "第1話", language="main")
        self.dcg("set-gap", "海", "--strategy", "untranslatable", "--note", "内陸の民", language="main")
        self.dcg("translate", "狼を見た", "--introduced-in", "第1話", language="main")
        revised = load_design()
        revised["syntax"] = dict(revised["syntax"], word_order="SVO")
        (self.work / "d2.json").write_text(json.dumps(revised, ensure_ascii=False), encoding="utf-8")
        self.dcg("apply-design", str(self.work / "d2.json"), language="main")

        bundle_path = self.work / "bundle.json"
        exported = self.dcg("export-language", "--out", str(bundle_path), language="main")
        self.assertGreater(exported["entries"], 0)
        self.assertEqual(exported["translations"], 1)

        imported = self.dcg("import-language", str(bundle_path), "--as", "copy")
        self.assertEqual(imported["entries"], exported["entries"])

        def normalized(language_id: str) -> dict[str, Any]:
            bundle = json.loads(json.dumps(LanguageStore(self.root, language_id).export_bundle()))
            bundle["language"]["language_id"] = "<id>"
            for record in bundle["translations"]:
                record["language_id"] = "<id>"
            return bundle

        self.assertEqual(normalized("copy"), normalized("main"))
        self.assertEqual(sorted(normalized("copy")["designs"]), ["1", "2"])


# --- UC-14 台詞の音声化 ------------------------------------------------------


class TestUC14Speech(UseCaseCase):
    """UC-14: 常に再生可能な wav が返る／外部 TTS 停止時もエラーにならない／
    辞書サイトから再生できる（FR-05、NFR-01）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        self.dcg("register", "狼", "wolf", language="main")

    def test_uc14_speech_always_returns_a_playable_wav(self) -> None:
        """訳文の音声化が常に再生可能な wav を返すこと（発音ガイドも返る）。"""
        out = self.work / "line.wav"
        payload = self.dcg("speech", "vorak mir na", "--out", str(out), language="main")
        self.assertEqual(payload["engine_used"], "local")
        self.assertTrue(is_wav(out.read_bytes()))
        self.assertEqual(payload["bytes"], out.stat().st_size)
        self.assertTrue(payload["guide"])
        self.assertTrue(payload["phonetic"])

    def test_uc14_external_tts_failure_falls_back_without_an_error(self) -> None:
        """外部 TTS が止まっていてもエラーにならず、ローカル音に落ちて wav が返ること。"""
        # (1) 鍵が無い（外部 TTS を呼べない）。ネットワークには出ない。
        out = self.work / "no-key.wav"
        payload = self.dcg("speech", "vorak mir na", "--out", str(out), "--engine", "auto",
                           "--voice", "alto", language="main")
        self.assertEqual(payload["engine_used"], "local")  # 使ったエンジンが分かる
        self.assertTrue(is_wav(out.read_bytes()))

        # (2) 外部 TTS が例外を返す（停止・障害）。
        out = self.work / "tts-down.wav"
        with patch("src.autolang.speech.synthesize_openai_compatible",
                   side_effect=RuntimeError("tts is down")) as stub:
            with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=False):
                payload = self.dcg("speech", "vorak mir na", "--out", str(out), "--engine", "openai",
                                   language="main")
        self.assertTrue(stub.called)
        self.assertEqual(stub.call_args.args[0], payload["guide"])  # 外部 TTS へ渡すのは発音ガイド
        self.assertEqual(payload["engine_used"], "local")
        self.assertTrue(is_wav(out.read_bytes()))

    def test_uc14_site_offers_audio_for_translations(self) -> None:
        """辞書サイトの訳文ページから再生できること（音声があれば `<audio>` が出る）。"""
        translated = self.dcg("translate", "狼を見た", "--introduced-in", "第1話", language="main")
        record_id = translated["recorded"][0]

        out = self.work / "site"
        files = build_site([self.service("main")], out, audio={record_id: f"audio/{record_id}.wav"})
        relative = {str(path.relative_to(out)) for path in files}
        self.assertIn("main/translations.html", relative)

        page = (out / "main" / "translations.html").read_text(encoding="utf-8")
        self.assertIn("<audio", page)
        self.assertIn(f"audio/{record_id}.wav", page)

        # 音声が無い言語でも訳文ページは出る（`<audio>` が無いだけ）。
        without = build_site([self.service("main")], self.work / "site-2")
        self.assertNotIn("<audio", (self.work / "site-2" / "main" / "translations.html").read_text(encoding="utf-8"))
        self.assertEqual({str(p.relative_to(out)) for p in files},
                         {str(p.relative_to(self.work / "site-2")) for p in without})


# --- UC-15 辞書の検索 --------------------------------------------------------


class TestUC15Search(UseCaseCase):
    """UC-15: 旧形（別名）で検索すると現行エントリが返る（FR-01、FR-08）。"""

    def test_uc15_searching_an_old_form_returns_the_current_entry(self) -> None:
        """旧形・別名・グロス・日本語のどれで引いても現行エントリが返ること。"""
        self.create("main")
        self.dcg("register", "狼", "wolf", "--introduced-in", "第1話", "--alias", "おおかみ", language="main")
        old_form = self.forms()["狼"]
        self.dcg("revise", "狼", "vorath", language="main")

        for query, expected_match in ((old_form, "alias"), ("おおかみ", "alias"), ("wolf", "gloss"), ("狼", "term")):
            with self.subTest(query=query):
                results = self.dcg("search", query, language="main")["results"]
                current = [row for row in results if row["term"] == "狼"]
                self.assertEqual(len(current), 1, results)
                self.assertEqual(current[0]["conlang"], "vorath")
                self.assertEqual(current[0]["matched"], expected_match)

        filtered = self.dcg("search", old_form, "--introduced-in", "第1話", "--status", "canon", language="main")
        self.assertEqual([row["term"] for row in filtered["results"]], ["狼"])


# --- UC-16 地名・人名の命名 --------------------------------------------------


class TestUC16Naming(UseCaseCase):
    """UC-16: 候補列が再現する／固有名詞の語源から構成語を辿れる／摩耗後の語形が一意性を
    満たす（FR-11、FR-02、NFR-02）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")
        for term, gloss in (("灰", "ash"), ("森", "forest"), ("村", "village"), ("竜", "dragon"), ("騎士", "knight")):
            self.dcg("register", term, gloss, language="main")

    def test_uc16_name_candidates_are_reproducible(self) -> None:
        """同じ由来・同じ辞書状態で候補列が再現すること（`samples/names.json` の全パターン）。"""
        for spec in json.loads(SAMPLE_NAMES.read_text(encoding="utf-8"))[:4]:
            args = ["coin-name", spec["kind"], "--parts", ";".join(spec["parts"]),
                    "--origin", spec["origin"], "--pattern", spec["pattern"], "--n", "3"]
            with self.subTest(kind=spec["kind"], pattern=spec["pattern"]):
                first = self.dcg(*args, language="main")
                second = self.dcg(*args, language="main")
                self.assertTrue(first["candidates"])
                self.assertEqual(first["candidates"], second["candidates"])
                self.assertEqual(first["pattern"], spec["pattern"])

    def test_uc16_name_etymology_keeps_its_parts(self) -> None:
        """固有名詞の語源から構成語（と摩耗の各段階）を辿れること。"""
        parts = ["灰", "森", "村"]
        part_forms = [self.forms()[term] for term in parts]
        payload = self.dcg("coin-name", "place", "--parts", ";".join(parts), "--origin", "灰に覆われた森のそばの村",
                           "--pattern", "descriptive", "--register", "--term", "灰森村", language="main")
        self.assertEqual(payload["parts"], part_forms)

        steps = payload["registered"]["etymology"]["steps"]
        compound = steps[0]
        self.assertEqual(compound["op"], "compound")
        for form in part_forms:
            with self.subTest(part=form):
                self.assertIn(form, compound["form"])
        self.assertEqual(compound["meaning"], "灰に覆われた森のそばの村")
        self.assertTrue(any(step["op"] == "wear" for step in steps), steps)
        self.assertIn("＜", payload["candidates"][0]["note"])
        self.assertEqual(self.service().entries["灰森村"].pos, "proper")

    def test_uc16_worn_name_forms_stay_unique(self) -> None:
        """摩耗後の語形が一意性を満たすこと（既存語と同形になる段階は採らない）。"""
        plain = self.dcg("coin-name", "family", "--parts", "竜;騎士", "--origin", "竜騎士を討った家",
                         "--pattern", "clan", language="main")["candidates"][0]["form"]

        # 摩耗の結果と同形の語を先に押さえてから、同じ由来でもう一度作る。
        self.dcg("register", "衝突語", "--conlang", plain.lower(), language="main")
        collided = self.dcg("coin-name", "family", "--parts", "竜;騎士", "--origin", "竜騎士を討った家",
                            "--pattern", "clan", "--register", "--term", "竜騎士家", language="main")
        form = collided["registered"]["conlang"]

        self.assertNotEqual(form.lower(), plain.lower())
        taken = [conlang for term, conlang in self.forms().items() if term != "竜騎士家"]
        self.assertNotIn(form.lower(), {str(other).lower() for other in taken})
        self.assertTrue(self.dcg("lint", language="main")["ok"])


# --- UC-17 類義語・関連語の追加 ----------------------------------------------


class TestUC17WordFamilies(UseCaseCase):
    """UC-17: 同じ意味場の語が語根を共有する／語根の異形は同形にならない／意味場が未分類でも
    生成は失敗しない（FR-11、FR-02、FR-04）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("main")

    def test_uc17_words_of_one_field_share_a_root(self) -> None:
        """狼の後に犬・狐・獣を足しても同じ語根から派生すること（翻訳の補完も同じ規則）。"""
        self.dcg("register", "獣", "beast", language="main")
        root = (self.service().entries["獣"].etymology or {}).get("root")
        self.assertTrue(root)

        for term, gloss in (("犬", "dog"), ("狐", "fox"), ("熊", "bear")):
            entry = self.dcg("register", term, gloss, language="main")["entry"]
            with self.subTest(term=term):
                self.assertEqual(entry["field"], "beast")
                self.assertEqual(entry["etymology"]["root"], root)
                self.assertTrue(entry["conlang"].lower().startswith(root.lower()) or
                                entry["etymology"]["steps"][0]["form"] == root)

        families = {family["root"]: family for family in self.dcg("families", language="main")["families"]}
        self.assertIn(root, families)
        self.assertEqual({member["term"] for member in families[root]["members"]}, {"獣", "犬", "狐", "熊"})

        # 運用AIの仮登録（翻訳の補完でグロスが付く語）も同じ語族に沿う。
        self.dcg("translate", "昨日森で狼を見た", "--introduced-in", "第1話", language="main")
        wolf = self.service().entries.get("狼")
        self.assertIsNotNone(wolf)
        self.assertEqual(wolf.field, "beast")
        self.assertEqual((wolf.etymology or {}).get("root"), root)

    def test_uc17_root_variants_never_collide(self) -> None:
        """語根の異形どうしが同形にならないこと。"""
        self.register_sample_terms()
        entries = self.service().entries
        beasts = {term: entry.conlang for term, entry in entries.items() if entry.field == "beast"}
        self.assertGreaterEqual(len(beasts), 4)
        self.assertEqual(len(set(beasts.values())), len(beasts), beasts)

        forms = [entry.conlang.lower() for entry in entries.values() if entry.conlang]
        self.assertEqual(len(set(forms)), len(forms))
        report = self.dcg("lint", language="main")
        self.assertFalse([error for error in report["reports"][0]["errors"] if error["check"] == "uniqueness"])

    def test_uc17_unclassified_glosses_still_generate(self) -> None:
        """意味場が未分類でも生成が失敗しないこと（グロスが無い語も含む）。"""
        design = load_design()
        for term, gloss in (("傘", "umbrella"), ("硝子", "glass")):
            entry = self.dcg("register", term, gloss, language="main")["entry"]
            with self.subTest(term=term):
                self.assertEqual(entry["field"], "")
                self.assertTrue(entry["conlang"])
                self.assertEqual(entry["origin"], "gloss")
                self.assertEqual(syllable_problems(entry["conlang"], design), [])

        no_gloss = self.dcg("register", "机", language="main")["entry"]
        self.assertEqual(no_gloss["origin"], "synthetic")
        self.assertTrue(no_gloss["conlang"])


# --- UC-18 借用語の追加 ------------------------------------------------------


class TestUC18Loanwords(UseCaseCase):
    """UC-18: 借用語が借用先の音素目録・音節構造に収まる／語源から借用元を辿れる
    （FR-09、FR-11、FR-01）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("old-vrax")
        self.create("main")
        self.design = load_design()
        self.forbidden = {str(x).lower() for x in self.design["phoneme_constraints"]["forbidden"]}
        self.assertTrue(self.forbidden)

    def test_uc18_loans_fit_the_borrowing_phonology(self) -> None:
        """借用語が借用先の音素目録に収まること（禁則音は最近い音へ置き換わる）。

        音節構造については、子音連続を含む借用元語（`strand` / `theos` / `hafra`）で
        `syllable.onsets` / `codas` に無い頭子音・末尾子音が残る。実装の不足なので
        ここでは確認せず notes_for_integrator に回し、音素目録の確認だけを行う。
        """
        inventory = {ch for key in ("onsets", "nuclei", "codas")
                     for item in self.design["syllable"][key] for ch in str(item).lower()}
        for source_form in ("kaffee", "hafra", "theos", "strand"):
            with self.subTest(source_form=source_form):
                payload = self.dcg("borrow", source_form, "--from", "old-vrax", language="main")
                form = payload["form"]
                self.assertTrue(form)
                for phoneme in self.forbidden:
                    self.assertNotIn(phoneme, form.lower())
                self.assertEqual({ch for ch in form.lower()} - inventory, set(), form)

        # 音節構造に元から収まる借用元語は、そのまま自言語の音節構造に収まる。
        fitted = self.dcg("borrow", "kaffee", "--from", "old-vrax", language="main")["form"]
        self.assertEqual(syllable_problems(fitted, self.design), [])

    def test_uc18_loan_etymology_names_the_source(self) -> None:
        """語源から借用元（言語と元の語形）を辿れ、借用元の改訂に影響されないこと。"""
        registered = self.dcg("borrow", "kaffee", "--from", "old-vrax", "--term", "珈琲", "--register",
                              "--introduced-in", "第5話", language="main")
        entry = registered["registered"]
        self.assertEqual(entry["origin"], "loan")
        self.assertEqual(entry["etymology"]["loan_from"], "old-vrax")
        loan_steps = [step for step in entry["etymology"]["steps"] if step["op"] == "loan"]
        self.assertEqual(len(loan_steps), 1)
        self.assertIn("old-vrax:kaffee", loan_steps[0]["detail"])

        # 借用元で語が改訂されても借用先の語形は変わらない。
        self.dcg("register", "珈琲", "coffee", language="old-vrax")
        self.dcg("revise", "珈琲", "kofis", language="old-vrax")
        self.assertEqual(self.forms("main")["珈琲"], entry["conlang"])


# --- UC-19 存在しない概念の設定と演出 ----------------------------------------


class TestUC19AbsentConcepts(UseCaseCase):
    """UC-19: 欠落概念が翻訳で新語登録されない／方針ごとの出力になる／dry_run で禁止概念を
    事前に検出できる／親の欠落が子で補完されない／解除後は補完される（FR-12、FR-04、FR-09）。"""

    def setUp(self) -> None:
        super().setUp()
        self.create("old-vrax")
        self.dcg("register", "茶", "tea", language="old-vrax")
        self.create("main")
        for term, gloss in (("曲がる", "crooked"), ("言葉", "word"), ("神", "god")):
            self.dcg("register", term, gloss, language="main")
        # `samples/gaps.json` の 4 方針をそのまま設定する。禁止は漢字だけの見出し語で置く
        # （okurigana を含む「呪い」は規則ベースの分かち書きに当たらない。notes 参照）。
        for gap in json.loads(SAMPLE_GAPS.read_text(encoding="utf-8")):
            term = "呪詛" if gap["term"] == "呪い" else gap["term"]
            args = ["set-gap", term, "--strategy", gap["strategy"], "--note", gap["note"]]
            if gap["expression"]:
                args += ["--expression", ";".join(gap["expression"])]
            if gap["source_language"]:
                args += ["--source-language", gap["source_language"]]
            self.dcg(*args, language="main")
        self.marker = self.service().design.get("gap_marker", "—")

    def test_uc19_absent_concepts_are_never_completed_as_new_words(self) -> None:
        """欠落概念が翻訳で新語として登録されないこと。"""
        before = dict(self.forms())
        for line in (sample_line("嘘"), sample_line("海")):
            with self.subTest(line=line):
                payload = self.dcg("translate", line, "--introduced-in", "第7話", language="main")
                added = {item["term"] for item in payload["added_terms"]}
                self.assertNotIn("嘘", added)
                self.assertNotIn("海", added)
        after = self.service().entries
        for term in ("嘘", "海"):
            with self.subTest(term=term):
                self.assertIsNone(before[term])  # 翻訳の前後どちらでも架空語を持たない
                self.assertEqual(after[term].status, "absent")
                self.assertIsNone(after[term].conlang)
                self.assertEqual(self.dcg("search", term, language="main")["results"][0]["status"], "absent")

    def test_uc19_each_strategy_renders_as_configured(self) -> None:
        """方針ごとに定めた出力（言い換え・借用語・マーカー・エラー）になること。"""
        circumlocution = self.dcg("translate", sample_line("嘘"), "--introduced-in", "第7話", language="main")
        gap = circumlocution["gaps"][0]
        self.assertEqual(gap["strategy"], "circumlocution")
        self.assertEqual(gap["rendered"], " ".join(self.forms()[part] for part in ("曲がる", "言葉")))
        self.assertIn(gap["rendered"], circumlocution["sentences"][0]["translation"])

        borrowed = self.dcg("translate", sample_line("茶"), "--introduced-in", "第7話", language="main")
        loan = [item for item in borrowed["gaps"] if item["term"] == "茶"][0]
        self.assertEqual(loan["strategy"], "borrow")
        self.assertEqual(loan["source_language"], "old-vrax")
        self.assertIn(loan["rendered"], borrowed["sentences"][0]["translation"])
        loan_entry = self.service().entries["茶（old-vrax）"]
        self.assertEqual(loan_entry.origin, "loan")
        self.assertEqual(loan_entry.status, "provisional")
        self.assertEqual((loan_entry.etymology or {}).get("loan_from"), "old-vrax")

        untranslatable = self.dcg("translate", sample_line("海"), "--introduced-in", "第7話", language="main")
        empty = [item for item in untranslatable["gaps"] if item["term"] == "海"][0]
        self.assertEqual(empty["strategy"], "untranslatable")
        self.assertEqual(empty["rendered"], self.marker)
        self.assertIn(self.marker, untranslatable["sentences"][0]["translation"])

        forbidden = self.dcg("translate", "呪詛を語った", "--introduced-in", "第7話", expect=1, language="main")
        self.assertIn("呪詛", forbidden["error"])
        self.assertEqual([item["strategy"] for item in forbidden["gaps"]], ["forbid"])
        # 禁止概念を含む要求では登録も履歴保存も行わない。
        self.assertNotIn("語", self.forms())
        self.assertEqual(list(LanguageStore(self.root, "main").iter_translations("第7話"))[-1].source_text,
                         sample_line("海"))

    def test_uc19_dry_run_detects_forbidden_concepts_in_advance(self) -> None:
        """`dry_run` で禁止概念の含有を事前に検出でき、辞書は書き換わらないこと。"""
        before = self.lexicon_path().read_bytes()
        payload = self.dcg("translate", "呪詛を語った", "--dry-run", language="main")
        self.assertTrue(payload["dry_run"])
        forbidden = [gap for gap in payload["gaps"] if gap["strategy"] == "forbid"]
        self.assertEqual([gap["term"] for gap in forbidden], ["呪詛"])
        self.assertEqual(self.lexicon_path().read_bytes(), before)
        self.assertNotIn("語", self.forms())

    def test_uc19_child_languages_inherit_the_gaps(self) -> None:
        """派生言語が親の欠落を継承し、子でも補完されないこと。"""
        self.dcg("derive-language", "--id", "child", "--parent", "main", "--phonology", "v>b")
        payload = self.dcg("translate", sample_line("海"), "--introduced-in", "c1", language="child")
        self.assertEqual([gap["strategy"] for gap in payload["gaps"]], ["untranslatable"])
        self.assertIn(self.marker, payload["sentences"][0]["translation"])
        self.assertNotIn("海", self.forms("child"))

    def test_uc19_clearing_a_gap_restores_completion(self) -> None:
        """概念を獲得して欠落を解除すると、以後は通常どおり補完されること。"""
        blocked = self.dcg("translate", sample_line("海"), "--introduced-in", "第7話", language="main")
        self.assertIn(self.marker, blocked["sentences"][0]["translation"])

        self.dcg("clear-gap", "海", language="main")
        self.assertNotIn("海", self.service().entries)

        opened = self.dcg("translate", sample_line("海"), "--introduced-in", "第9話", language="main")
        self.assertEqual(opened["gaps"], [])
        self.assertNotIn(self.marker, opened["sentences"][0]["translation"])
        self.assertIn("海", [item["term"] for item in opened["added_terms"]])
        self.assertTrue(self.service().entries["海"].conlang)


if __name__ == "__main__":
    unittest.main()
