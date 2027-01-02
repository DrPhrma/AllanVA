import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import allanva.agent as agent_module
from allanva.agent import Agent


class MemoryStub:
    def __init__(self):
        self.runs = {}

    def create_agent_run(self, messages, metadata=None):
        run_id = "test-run"
        self.runs[run_id] = {"messages": list(messages), "status": "running"}
        return run_id

    def save_agent_run(self, run_id, messages, status="running",
                       current_tool=None, metadata=None, last_error="", create=False):
        self.runs[run_id] = {"messages": list(messages), "status": status,
                             "current_tool": current_tool, "metadata": metadata,
                             "last_error": last_error}

    def add(self, role, content):
        pass

    def messages_for_summary(self, keep_recent=24, limit=60):
        return []

    def conversation_summary(self):
        return ""

    def saved_notes(self, limit=15):
        return []

    def search_history(self, query, limit=6):
        return []

    def recent(self, limit=24):
        return []

    def record_tool_event(self, *args, **kwargs):
        pass


class ToolStub:
    definitions = []

    def __init__(self):
        self.calls = []

    def execute(self, name, arguments):
        self.calls.append((name, json.loads(arguments)))
        return {"success": False, "error": "deterministic test failure"}


class RepairModelStub:
    def __init__(self):
        self.calls = []

    def complete_message(self, messages, tools=None):
        self.calls.append(list(messages))
        if len(self.calls) <= 3:
            return {
                "tool_calls": [{
                    "id": f"call-{len(self.calls)}",
                    "function": {
                        "name": "run_workspace_check",
                        "arguments": '{"operation":"python_tests"}',
                    },
                }]
            }
        return {"content": "The tests still fail. I could not verify a repair."}


class BoundedRepairTests(unittest.TestCase):
    def test_failed_checks_get_two_bounded_repair_attempts_then_stop(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ), patch.object(agent_module, "nexus_memory", None):
            agent = Agent({
                "base_url": "https://api.example.test/v1",
                "model": "test-model",
                "api_key": "not-a-real-key",
            }, MemoryStub())
            tools = ToolStub()
            model = RepairModelStub()
            agent.tools = tools
            agent.client = model
            answer = agent.ask("Fix the failing tests in this workspace.")
        self.assertIn("could not verify a repair", answer)
        self.assertEqual(len(tools.calls), 2)
        self.assertIn("bounded repair attempt 1 of 2", json.dumps(model.calls[1]))
        self.assertIn("bounded repair attempt 2 of 2", json.dumps(model.calls[2]))
        self.assertIn("failed after two repair attempts", json.dumps(model.calls[3]))


if __name__ == "__main__":
    unittest.main()
