import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from allanva.agent import Agent


class FakeMemory:
    def __init__(self):
        self.saved = None

    def messages_for_summary(self, keep_recent=24, limit=60):
        return [
            {"id": i, "role": "user", "content": f"Important project decision {i}"}
            for i in range(1, 13)
        ]

    def conversation_summary(self):
        return "Earlier preference: keep local data private."

    def save_summary(self, summary, last_message_id):
        self.saved = (summary, last_message_id)


class FakeClient:
    def __init__(self, result="Updated project summary."):
        self.result = result
        self.calls = []

    def complete(self, messages, temperature=0.4):
        self.calls.append((messages, temperature))
        return self.result


class AgentSummaryTests(unittest.TestCase):
    def test_agent_refreshes_summary_after_enough_old_messages(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ):
            memory = FakeMemory()
            agent = Agent({
                "base_url": "https://api.example.test/v1",
                "model": "test-model",
                "api_key": "not-a-real-key",
            }, memory)
            client = FakeClient()
            agent.client = client
            agent._refresh_summary()
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(memory.saved, ("Updated project summary.", 12))
            prompt = client.calls[0][0][1]["content"]
            self.assertIn("Earlier preference", prompt)
            self.assertIn("Important project decision", prompt)
            self.assertEqual(client.calls[0][1], 0.1)

    def test_summary_failure_does_not_interrupt_agent(self):
        class FailingClient:
            def complete(self, *args, **kwargs):
                raise RuntimeError("provider unavailable")

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ):
            agent = Agent({
                "base_url": "https://api.example.test/v1",
                "model": "test-model",
                "api_key": "not-a-real-key",
            }, FakeMemory())
            agent.client = FailingClient()
            agent._refresh_summary()


if __name__ == "__main__":
    unittest.main()
