import unittest

from src.autolang.development_delegate import (
    DevelopmentDelegationRequest,
    build_worker_delegation_packet,
)


class TestDevelopmentDelegate(unittest.TestCase):
    def test_packet_builder(self) -> None:
        req = DevelopmentDelegationRequest(
            task_title="Add feature",
            task_description="Implement endpoint",
            acceptance_criteria=["endpoint returns 200"],
            constraints=["minimal changes"],
            preferred_worker="sonnet",
        )
        packet = build_worker_delegation_packet(req)
        self.assertEqual(packet["worker"], "sonnet")
        self.assertIn("Acceptance Criteria", packet["delegation_prompt"])


if __name__ == "__main__":
    unittest.main()
