"""静的な辞書サイト（FR-08、UC-09 / UC-15）。標準ライブラリのみ。"""

import json
import tempfile
import unittest
from pathlib import Path

from src.autolang.lexicon import LexiconService
from src.autolang.model import TranslationRecord
from src.autolang.site import build_site
from src.autolang.store import LanguageStore

LANGUAGE_FILES = (
    "index.html",
    "lexicon.json",
    "etymology.html",
    "families.html",
    "gaps.html",
    "grammar.html",
    "translations.html",
)
HTML_FILES = tuple(name for name in LANGUAGE_FILES if name.endswith(".html"))


class SiteTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "dictionary"
        self.out = Path(self._tmp.name) / "site"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def make_service(self, language_id: str = "default", name: str = "ヴォラク語") -> LexiconService:
        store = LanguageStore.create(self.root, language_id, name=name)
        return LexiconService(store)

    def populated(self, language_id: str = "default") -> LexiconService:
        service = self.make_service(language_id)
        service.register("狼", ["wolf"], pos="noun", introduced_in="第1話", aliases=["おおかみ"])
        service.register("犬", ["dog"], pos="noun", introduced_in="第2話")
        service.register("竜騎士", ["dragon", "knight"], pos="noun", introduced_in="第3話")
        service.set_gap("海", "circumlocution", ["大きい", "水"], note="内陸の民なので海の語が無い",
                        gloss=["sea"], introduced_in="第1話")
        return service


class TestBuildSite(SiteTestBase):
    def test_all_expected_files_exist(self) -> None:
        service = self.populated()
        written = build_site([service], self.out)

        self.assertTrue((self.out / "index.html").is_file())
        for filename in LANGUAGE_FILES:
            path = self.out / "default" / filename
            self.assertTrue(path.is_file(), f"{filename} が生成されていない")
            self.assertTrue(path.read_text(encoding="utf-8").strip(), f"{filename} が空")
        self.assertEqual(sorted(written), sorted(set(written)))
        self.assertEqual(
            {path.relative_to(self.out).as_posix() for path in written},
            {"index.html"} | {f"default/{name}" for name in LANGUAGE_FILES},
        )

    def test_dictionary_page_lists_words_and_search_data(self) -> None:
        service = self.populated()
        build_site([service], self.out)
        page = (self.out / "default" / "index.html").read_text(encoding="utf-8")
        self.assertIn("狼", page)
        self.assertIn("vorak", page)
        self.assertIn('id="lexicon-data"', page)
        self.assertIn('type="search"', page)
        # 外部依存を持たない（CDN も外部スタイルシートも読まない）。
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("<link", page)
        self.assertNotIn("src=\"//", page)

        data = json.loads((self.out / "default" / "lexicon.json").read_text(encoding="utf-8"))
        self.assertEqual(data["language_id"], "default")
        terms = [row["term"] for row in data["entries"]]
        self.assertEqual(terms, sorted(terms))
        self.assertIn("狼", terms)
        self.assertNotIn("海", terms)  # 欠落は欠落ページが持つ

    def test_other_pages_carry_their_content(self) -> None:
        service = self.populated()
        build_site([service], self.out)
        base = self.out / "default"
        self.assertIn("語源", (base / "etymology.html").read_text(encoding="utf-8"))
        self.assertIn("語族", (base / "families.html").read_text(encoding="utf-8"))
        gaps = (base / "gaps.html").read_text(encoding="utf-8")
        self.assertIn("海", gaps)
        self.assertIn("内陸の民なので海の語が無い", gaps)
        grammar = (base / "grammar.html").read_text(encoding="utf-8")
        self.assertIn(service.design["syntax"]["word_order"], grammar)

    def test_output_is_deterministic(self) -> None:
        service = self.populated()
        first = Path(self.out) / "a"
        second = Path(self.out) / "b"
        build_site([service], first)
        build_site([LexiconService(service.store)], second)
        for filename in LANGUAGE_FILES:
            self.assertEqual(
                (first / "default" / filename).read_bytes(),
                (second / "default" / filename).read_bytes(),
                f"{filename} が 2 回の生成で一致しない",
            )
        self.assertEqual((first / "index.html").read_bytes(), (second / "index.html").read_bytes())

    def test_escapes_author_text(self) -> None:
        service = self.make_service()
        service.register("<script>alert(1)</script>", ["wolf"], note='注記 "<img src=x onerror=alert(2)>"',
                         aliases=["a<b>c"])
        service.set_gap("海<hr>", "untranslatable", note="<b>演出</b>", gloss=["sea"])
        build_site([service], self.out)
        for filename in HTML_FILES:
            text = (self.out / "default" / filename).read_text(encoding="utf-8")
            self.assertNotIn("<script>alert(1)</script>", text)
            self.assertNotIn("<img src=x", text)
            self.assertNotIn("<b>演出</b>", text)
        page = (self.out / "default" / "index.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", page)
        # 埋め込み JSON もタグを閉じさせない。
        block = page.split('id="lexicon-data">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", block)
        self.assertIn("\\u003c", block)
        self.assertIn("&lt;hr&gt;", (self.out / "default" / "gaps.html").read_text(encoding="utf-8"))

    def test_empty_language_still_builds(self) -> None:
        service = self.make_service("empty", name="")
        written = build_site([service], self.out)
        self.assertTrue(written)
        for filename in LANGUAGE_FILES:
            self.assertTrue((self.out / "empty" / filename).is_file())
        page = (self.out / "empty" / "index.html").read_text(encoding="utf-8")
        self.assertIn("まだ語がない", page)
        self.assertEqual(json.loads((self.out / "empty" / "lexicon.json").read_text(encoding="utf-8"))["entries"], [])

    def test_no_services_still_builds_index(self) -> None:
        written = build_site([], self.out)
        self.assertEqual([path.name for path in written], ["index.html"])
        self.assertIn("言語がまだない", (self.out / "index.html").read_text(encoding="utf-8"))

    def test_index_lists_every_language_sorted(self) -> None:
        second = self.populated("arka")
        first = self.make_service("zeta", name="ゼータ語")
        build_site([first, second], self.out)
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="arka/index.html"', page)
        self.assertIn('href="zeta/index.html"', page)
        self.assertLess(page.index('href="arka/index.html"'), page.index('href="zeta/index.html"'))
        self.assertIn("ゼータ語", page)
        for language_id in ("arka", "zeta"):
            for filename in LANGUAGE_FILES:
                self.assertTrue((self.out / language_id / filename).is_file())

    def test_audio_is_only_emitted_for_supplied_ids(self) -> None:
        service = self.populated()
        record = TranslationRecord(
            id="tr-000001",
            language_id="default",
            design_version=service.design_version,
            introduced_in="第1話",
            source_text="昨日森で狼を見た",
            translation="nava sylva vorak mir na",
            phonetic="na.va | syl.va",
            semantics={},
            used_terms=["狼"],
            added_terms=[],
            gaps=[],
            mode_used="dictionary",
        )
        service.store.append_translation(record)

        build_site([LexiconService(service.store)], self.out)
        without = (self.out / "default" / "translations.html").read_text(encoding="utf-8")
        self.assertIn("昨日森で狼を見た", without)
        self.assertIn("nava sylva vorak mir na", without)
        self.assertNotIn("<audio", without)
        self.assertNotIn("data-dcg-audio", without)
        self.assertNotIn('id="audio-rate-toggle"', without)
        index_html = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn("訳文 1 件", index_html)

        build_site([LexiconService(service.store)], self.out, audio={"tr-000001": "audio/tr-000001.wav"})
        with_audio = (self.out / "default" / "translations.html").read_text(encoding="utf-8")
        self.assertIn('<audio controls preload="metadata" src="audio/tr-000001.wav">', with_audio)
        self.assertIn("<script data-dcg-audio>", with_audio)
        self.assertIn('id="audio-rate-toggle"', with_audio)

    def test_multi_language_switcher_preserves_current_tab(self) -> None:
        arka = self.populated("arka")
        zeta = self.make_service("zeta", name="ゼータ語")
        build_site([arka, zeta], self.out)

        arka_grammar = (self.out / "arka" / "grammar.html").read_text(encoding="utf-8")
        self.assertIn('<nav class="lang-switcher" aria-label="言語切替">', arka_grammar)
        self.assertIn('<a href="../arka/grammar.html" aria-current="page">', arka_grammar)
        self.assertIn('<a href="../zeta/grammar.html">ゼータ語</a>', arka_grammar)
        self.assertIn('<a href="grammar.html" class="current" aria-current="page">文法</a>', arka_grammar)

        single_out = self.out / "single"
        build_site([arka], single_out)
        single_page = (single_out / "arka" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('class="lang-switcher"', single_page)

    def test_scoped_multi_source_audio_avoids_id_collision(self) -> None:
        arka = self.populated("arka")
        zeta = self.make_service("zeta", name="ゼータ語")
        for svc, lang_id, phrase in ((arka, "arka", "nava vorak"), (zeta, "zeta", "zema kora")):
            svc.store.append_translation(
                TranslationRecord(
                    id="tr-000001",
                    language_id=lang_id,
                    design_version=svc.design_version,
                    introduced_in="第1話",
                    source_text="狼",
                    translation=phrase,
                    phonetic=phrase,
                    semantics={},
                    used_terms=[],
                    added_terms=[],
                    gaps=[],
                    mode_used="dictionary",
                )
            )

        build_site(
            [LexiconService(arka.store), LexiconService(zeta.store)],
            self.out,
            audio={
                "arka": {"tr-000001": ["speech/tr-000001.mp3", "speech/tr-000001.wav"]},
                "zeta": {"tr-000001": ["speech/tr-000001.wav"]},
            },
        )
        arka_page = (self.out / "arka" / "translations.html").read_text(encoding="utf-8")
        zeta_page = (self.out / "zeta" / "translations.html").read_text(encoding="utf-8")

        self.assertIn(
            '<audio controls preload="metadata">'
            '<source src="speech/tr-000001.mp3" type="audio/mpeg">'
            '<source src="speech/tr-000001.wav" type="audio/wav">'
            "</audio>",
            arka_page,
        )
        self.assertIn('<audio controls preload="metadata" src="speech/tr-000001.wav"></audio>', zeta_page)
        self.assertNotIn("audio/mpeg", zeta_page)

    def test_reader_facing_pages_hide_internal_spec_codes_and_support_deep_links(self) -> None:
        """Issue #7 / #10 / #11 / #12 / #13: 読者向け表示・カナ読み・URLクエリ検索・語根注記・構造/ロア分離。"""
        service = self.populated()
        service.roots[next(iter(service.roots))].note = "森と獣の源となる語根"
        service.save_roots()
        record = TranslationRecord(
            id="tr-000001",
            language_id="default",
            design_version=service.design_version,
            introduced_in="第1話",
            source_text="狼 を 見た",
            translation="vorak mir na",
            phonetic="vo.rak | mir | na",
            semantics={},
            used_terms=["狼"],
            added_terms=[],
            gaps=[],
            mode_used="dictionary",
            natural_translation="狼を見かけた。",
            context_note="森の境界にて",
        )
        service.store.append_translation(record)
        build_site([LexiconService(service.store)], self.out)

        for html_path in self.out.rglob("*.html"):
            text = html_path.read_text(encoding="utf-8")
            for internal_code in ("FR-08", "UC-14", "UC-17", "UC-19", "language_id:", "設計版 1"):
                self.assertNotIn(internal_code, text, str(html_path))

        dict_page = (self.out / "default" / "index.html").read_text(encoding="utf-8")
        self.assertIn("URLSearchParams", dict_page)
        self.assertIn("data-filter-reset", dict_page)
        self.assertIn("読み: ヴォラク", dict_page)

        families_page = (self.out / "default" / "families.html").read_text(encoding="utf-8")
        self.assertIn("森と獣の源となる語根", families_page)
        self.assertNotIn("海", families_page)  # absent 概念は語族ページの「語根なし」に出さない

        grammar_page = (self.out / "default" / "grammar.html").read_text(encoding="utf-8")
        self.assertIn("時 ― 場所 ― 主語 ― 目的語 ― 動詞", grammar_page)
        self.assertIn("過去", grammar_page)
        self.assertIn("否定", grammar_page)

        trans_page = (self.out / "default" / "translations.html").read_text(encoding="utf-8")
        self.assertIn("意訳: 狼を見かけた。", trans_page)
        self.assertIn("森の境界にて", trans_page)
        self.assertIn('id="tr-000001"', trans_page)
        self.assertNotIn("／tr-000001", trans_page)


if __name__ == "__main__":
    unittest.main()
