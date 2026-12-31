import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from allanva import memory as memory_module


class AgentRunStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patcher = patch.multiple(memory_module, APP_DIR=root, DB=root / "memory.sqlite3")
        self.patcher.start()
        self.memory = memory_module.Memory()

    def tearDown(self):
        self.memory.close()
        self.patcher.stop()
        self.temp.cleanup()

    def test_agent_run_persists_status_and_context(self):
        messages = [{"role": "user", "content": "Continue the build."}]
        run_id = self.memory.create_agent_run(messages, {"repair_attempts": {}})
        self.memory.save_agent_run(run_id, messages, status="paused",
                                   last_error="tool round limit")
        state = self.memory.load_agent_run(run_id)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(state["messages"], messages)
        self.assertEqual(self.memory.list_agent_runs()[0]["run_id"], run_id)

    def test_agent_run_storage_redacts_credentials(self):
        secret = "gsk_" + "Z" * 30
        run_id = self.memory.create_agent_run([
            {"role": "user", "content": "api_key=" + secret}
        ])
        state = self.memory.load_agent_run(run_id)
        self.assertNotIn(secret, str(state["messages"]))
        self.assertIn("[REDACTED]", str(state["messages"]))

    def test_agent_run_context_has_size_limit(self):
        run_id = self.memory.create_agent_run([{"role": "user", "content": "ok"}])
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            self.memory.save_agent_run(run_id, [{"role": "user", "content": "x" * (1024 * 1024 + 10)}])

    def test_clear_removes_saved_runs(self):
        run_id = self.memory.create_agent_run([{"role": "user", "content": "hello"}])
        self.memory.clear()
        self.assertIsNone(self.memory.load_agent_run(run_id))
        self.assertEqual(self.memory.list_agent_runs(), [])


if __name__ == "__main__":
    unittest.main()
