import tempfile
import unittest
from pathlib import Path

from src.autolang.mcp_adapter import DcgMcpAdapter


class TestMcpAdapter(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.adapter = DcgMcpAdapter(Path(self.tmp.name) / "lexicon.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_register_and_export(self) -> None:
        res = self.adapter.call_tool(
            "dcg.register_term", {"jp": "竜騎士", "gloss": ["dragon", "knight"]}
        )
        self.assertEqual(res["value"], "Vrax-kenor")

        exported = self.adapter.call_tool("dcg.export_dictionary", {"format": "csv"})
        self.assertIn("竜騎士", exported["content"])


if __name__ == "__main__":
    unittest.main()
