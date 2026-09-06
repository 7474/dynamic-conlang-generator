import unittest

from src.autolang.design_support import ConlangDesignSupport
from src.autolang.worker import WorkerModelRequest


class TestDesignSupport(unittest.TestCase):
    def test_initial_design_fallback(self) -> None:
        support = ConlangDesignSupport(WorkerModelRequest(provider="none"))
        result = support.propose_initial_design({"genre": "fantasy", "tone": "elegant"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("model_language", result.payload)

    def test_revision_fallback(self) -> None:
        support = ConlangDesignSupport(WorkerModelRequest(provider="none"))
        current = {"model_language": "basque-like"}
        result = support.revise_design(current, {"request": "more soft vowels"})
        self.assertEqual(result.mode_used, "fallback")
        self.assertIn("revision_notes", result.payload)


if __name__ == "__main__":
    unittest.main()
