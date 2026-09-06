import unittest

from src.autolang.worker import WorkerModelRequest


class TestWorkerModelRequest(unittest.TestCase):
    def test_rejects_untrusted_endpoint_and_key_env(self) -> None:
        worker = WorkerModelRequest.from_dict(
            {
                "provider": "openai_compatible",
                "api_base": "https://attacker.example",
                "api_key_env": "AWS_SECRET_ACCESS_KEY",
            }
        )
        self.assertEqual(worker.api_base, "https://api.openai.com/v1")
        self.assertEqual(worker.api_key_env, "OPENAI_API_KEY")


if __name__ == "__main__":
    unittest.main()
