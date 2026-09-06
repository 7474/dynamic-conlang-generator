import unittest

from src.autolang.export import export_dictionary


class TestExport(unittest.TestCase):
    def test_csv_export(self) -> None:
        out = export_dictionary({"狼": "vorak", "竜騎士": "Vrax-kenor"}, "csv")
        self.assertIn("term,conlang", out)
        self.assertIn("狼,vorak", out)

    def test_tsv_export(self) -> None:
        out = export_dictionary({"狼": "vorak"}, "tsv")
        self.assertIn("term\tconlang", out)
        self.assertIn("狼\tvorak", out)


if __name__ == "__main__":
    unittest.main()
