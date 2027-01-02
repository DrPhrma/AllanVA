import json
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

    def test_private_email_and_ui_content_are_not_persisted_in_run_checkpoints(self):
        email_args = {
            "to": ["person@example.com"], "cc": ["copy@example.org"],
            "subject": "Confidential subject", "body": "private email body",
        }
        messages = [
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "email-call", "type": "function", "function": {
                    "name": "compose_email_draft",
                    "arguments": json.dumps(email_args),
                }},
                {"id": "screen-call", "type": "function", "function": {
                    "name": "inspect_screen", "arguments": "{}",
                }},
            ]},
            {"role": "tool", "tool_call_id": "screen-call",
             "content": json.dumps({"ok": True, "nodes": [{"text": "Private account number"}]})},
        ]
        run_id = self.memory.create_agent_run(messages)
        self.memory.save_agent_run(
            run_id, messages, status="tool_started",
            current_tool={"id": "email-call", "name": "compose_email_draft",
                          "arguments": email_args},
        )
        state = self.memory.load_agent_run(run_id)
        stored = str(state)
        for private in ("person@example.com", "copy@example.org",
                        "Confidential subject", "private email body",
                        "Private account number"):
            self.assertNotIn(private, stored)
        self.assertIn("[redacted]", stored)
        self.assertTrue(state["current_tool"]["arguments"]["content_not_stored"]
                        if "content_not_stored" in state["current_tool"]["arguments"]
                        else state["current_tool"]["arguments"]["body"] == "[redacted]")

    def test_agent_run_context_has_size_limit(self):
        run_id = self.memory.create_agent_run([{"role": "user", "content": "ok"}])
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            self.memory.save_agent_run(run_id, [{"role": "user", "content": "x" * (1024 * 1024 + 10)}])

    def test_clear_removes_saved_runs(self):
        run_id = self.memory.create_agent_run([{"role": "user", "content": "hello"}])
        self.memory.clear()
        self.assertIsNone(self.memory.load_agent_run(run_id))
        self.assertEqual(self.memory.list_agent_runs(), [])


    def test_browser_fill_and_pending_tool_values_are_redacted(self):
        private_value = "search for private account"
        messages = [{
            "role": "assistant", "content": None, "tool_calls": [
                {"id": "fill-call", "type": "function", "function": {
                    "name": "browser_fill",
                    "arguments": json.dumps({"selector": "#search", "value": private_value}),
                }},
                {"id": "nav-call", "type": "function", "function": {
                    "name": "browser_navigate",
                    "arguments": json.dumps({"url": "https://example.com/path?access_token=secret#fragment"}),
                }},
            ]
        }, {
            "role": "tool", "tool_call_id": "nav-call",
            "content": json.dumps({"ok": True, "result": {
                "ok": True, "url": "https://example.com/path?access_token=secret#fragment"
            }}),
        }]
        run_id = self.memory.create_agent_run([{"role": "user", "content": "Continue."}])
        self.memory.save_agent_run(
            run_id, messages, status="tool_started",
            current_tool={
                "id": "fill-call", "name": "browser_fill",
                "arguments": {"selector": "#search", "value": private_value},
                "remaining_calls": [
                    {"id": "email", "name": "compose_email_draft",
                     "arguments": {"to": ["private@example.com"], "body": "private body"}},
                    {"id": "clipboard", "name": "clipboard",
                     "arguments": {"action": "set", "text": "clipboard secret"}},
                ],
            },
        )
        state = self.memory.load_agent_run(run_id)
        stored = str(state)
        for private in (private_value, "access_token", "secret", "private@example.com",
                        "private body", "clipboard secret", "#fragment", "/path"):
            self.assertNotIn(private, stored)
        self.assertIn("[redacted]", stored)
        nav_args = json.loads(state["messages"][0]["tool_calls"][1]["function"]["arguments"])
        self.assertEqual(nav_args["url"], "[redacted-url]")



    def test_agent_run_last_error_redacts_credentials(self):
        run_id = self.memory.create_agent_run([{"role": "user", "content": "Continue."}])
        secret = "gsk_" + "Q" * 30
        self.memory.save_agent_run(
            run_id, [{"role": "user", "content": "Continue."}],
            status="paused", last_error="provider failed with " + secret,
        )
        state = self.memory.load_agent_run(run_id)
        self.assertNotIn(secret, state["last_error"])
        self.assertIn("[REDACTED]", state["last_error"])


if __name__ == "__main__":
    unittest.main()
