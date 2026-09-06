import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.autolang.lexicon import LexiconService
from src.autolang.lint import lint_language
from src.autolang.model import Entry, Gap
from src.autolang.pipeline import Translator, retranslate_records
from src.autolang.store import LanguageStore


def checks(report, kind="errors"):
    return sorted({item["check"] for item in getattr(report, kind)})


class TestLint(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.root = self.repo / "dictionary"
        self.store = LanguageStore.create(self.root, "default")
        self.service = LexiconService(self.store)

    def test_clean_language_passes(self) -> None:
        self.service.register("狼", ["wolf"])
        report = lint_language(self.store)
        self.assertTrue(report.ok)
        self.assertEqual(report.counts["canon"], 1)

    def test_schema_uniqueness_and_alias_errors(self) -> None:
        self.store.save_lexicon({
            "狼": Entry(conlang="vorak"),
            "犬": Entry(conlang="Vorak"),
            "嘘": Entry(conlang="x", status="absent", gap=Gap("forbid")),
            "森": Entry(conlang="sylva", aliases=["狼"]),
        })
        report = lint_language(self.store)
        self.assertEqual(checks(report), ["alias", "schema", "uniqueness"])

    def test_provisional_policy(self) -> None:
        self.service.register("城", status="provisional")
        self.assertEqual(checks(lint_language(self.store)), ["provisional"])
        report = lint_language(self.store, allow_provisional=True)
        self.assertTrue(report.ok)
        self.assertEqual(checks(report, "warnings"), ["provisional"])

        old = (datetime.now(timezone.utc) - timedelta(days=40)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        self.service.entries["城"].created_at = old
        self.store.save_lexicon(self.service.entries)
        self.assertIn("provisional-age", checks(lint_language(self.store, allow_provisional=True), "warnings"))

    def test_near_collision_warns_only_outside_family(self) -> None:
        self.store.save_lexicon({
            "狼": Entry(conlang="vorak", field="beast"),
            "犬": Entry(conlang="vorik", field="beast"),
            "塔": Entry(conlang="vorek", field="place"),
        })
        report = lint_language(self.store)
        warnings = [w for w in report.warnings if w["check"] == "near-collision"]
        self.assertEqual(len(warnings), 2)  # 塔 vs 狼, 塔 vs 犬; 狼 vs 犬 share a field

    def test_retranslate_mismatch_is_error_until_refreshed(self) -> None:
        Translator(self.service).translate(["昨日森で狼を見た"], introduced_in="ep01")
        self.service.confirm(introduced_in="ep01")
        self.assertTrue(lint_language(self.store).ok)
        self.service.revise("狼", "vorakh")
        self.assertEqual(checks(lint_language(self.store)), ["retranslate"])
        retranslate_records(self.service)
        self.assertTrue(lint_language(self.store).ok)

    def test_absent_rendered_as_word_is_error(self) -> None:
        Translator(self.service).translate(["狼を見た"], introduced_in="ep01")
        self.service.confirm(introduced_in="ep01")
        entries = self.service.entries
        entries["狼"] = Entry(conlang="vorak", status="absent", gap=Gap("forbid"))
        self.store.save_lexicon(entries)
        self.assertIn("gap", checks(lint_language(self.store)))

    def test_circumlocution_with_unknown_words_warns(self) -> None:
        self.service.set_gap("嘘", "circumlocution", ["曲がる"])
        self.assertIn("gap", checks(lint_language(self.store), "warnings"))

    def test_legacy_file_next_to_directory_warns(self) -> None:
        (self.root / "lexicon.json").write_text("{}", encoding="utf-8")
        self.assertIn("legacy", checks(lint_language(self.store), "warnings"))

    def test_locked_entries_are_compared_against_base(self) -> None:
        git = lambda *args: subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True)
        git("init", "-q")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        self.service.register("狼", ["wolf"])
        self.service.lock("狼")
        git("add", "-A")
        git("commit", "-q", "-m", "base")

        report = lint_language(self.store, base_ref="HEAD", repo_root=self.repo)
        self.assertTrue(report.ok)

        self.service.lock("狼", locked=False)
        self.service.revise("狼", "vorakh")
        report = lint_language(self.store, base_ref="HEAD", repo_root=self.repo)
        self.assertEqual(checks(report), ["locked"])

        report = lint_language(self.store, base_ref="nonexistent-ref", repo_root=self.repo)
        self.assertIn("locked", checks(report, "warnings"))


if __name__ == "__main__":
    unittest.main()
