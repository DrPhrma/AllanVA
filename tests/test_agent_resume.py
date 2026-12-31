import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from allanva.agent import Agent
from allanva import memory as memory_module


class AgentResumeTests(unittest.TestCase):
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

    def make_agent(self):
        with patch.dict(os.environ, {
            "ALLANVA_WORKSPACE": str(Path(self.temp.name) / "workspace")
        }):
            return Agent({
                "base_url": "https://api.example.test/v1",
                "model": "test-model",
                "api_key": "not-a-real-key",
            }, self.memory, approval_callback=lambda _: False)

    def test_resume_does_not_repeat_uncertain_or_pending_tool_calls(self):
        calls = [
            {"id": "call-current", "type": "function", "function": {
                "name": "delete_paths", "arguments": "{\"paths\":[\"important.txt\"]}"}},
            {"id": "call-pending", "type": "function", "function": {
                "name": "write_text_file", "arguments": "{\"path\":\"new.txt\"}"}},
        ]
        messages = [{"role": "assistant", "content": None, "tool_calls": calls}]
        run_id = self.memory.create_agent_run(messages)
        self.memory.save_agent_run(
            run_id, messages, status="tool_started",
            current_tool={
                "id": "call-current", "name": "delete_paths",
                "arguments": {"paths": ["important.txt"]},
                "remaining_calls": [{
                    "id": "call-pending", "name": "write_text_file",
                    "arguments": {"path": "new.txt"},
                }],
            },
        )
        agent = self.make_agent()
        with patch.object(agent, "_run_messages", return_value="resumed safely") as run:
            result = agent.resume(run_id)
        self.assertEqual(result, "resumed safely")
        resumed_messages = run.call_args.args[0]
        tool_results = [m for m in resumed_messages if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_results],
                         ["call-current", "call-pending"])
        self.assertIn("uncertain", tool_results[0]["content"])
        self.assertIn("not_executed", tool_results[1]["content"])

    def test_ask_persists_completed_run(self):
        agent = self.make_agent()
        with patch.object(agent, "_memory_context", return_value=""), \\
             patch.object(agent.client, "complete_message",
                          return_value={"content": "The task is complete."}):
            answer = agent.ask("Please check the project.")
        self.assertEqual(answer, "The task is complete.")
        run = self.memory.list_agent_runs()[0]
        self.assertEqual(run["status"], "completed")
        state = self.memory.load_agent_run(run["run_id"])
        self.assertEqual(state["messages"][-1]["content"], "The task is complete.")

    def test_completed_run_returns_saved_answer_without_provider_call(self):
        messages = [{"role": "assistant", "content": "Already completed."}]
        run_id = self.memory.create_agent_run(messages)
        self.memory.save_agent_run(run_id, messages, status="completed")
        agent = self.make_agent()
        with patch.object(agent.client, "complete_message") as complete:
            result = agent.resume(run_id)
        self.assertEqual(result, "Already completed.")
        complete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
