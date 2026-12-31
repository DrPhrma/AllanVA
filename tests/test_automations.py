import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from nexus import automations


class AutomationLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = self.temp.name + "/routines.db"

    def tearDown(self):
        self.temp.cleanup()

    def connect(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        return conn

    def test_save_disable_delete_preserves_run_history(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            saved = automations.save_routine("Morning Check", "shell", "echo check")
            self.assertTrue(saved["saved"])
            disabled = automations.disable_routine("morning_check")
            self.assertTrue(disabled["disabled"])
            current = automations.list_routines()
            self.assertFalse(current["routines"][0]["enabled"])
            deleted = automations.delete_routine("morning_check")
            self.assertTrue(deleted["deleted"])
            self.assertTrue(deleted["history_preserved"])
            self.assertEqual(automations.list_routines()["routines"], [])

    def test_disable_unknown_routine_reports_error(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            result = automations.disable_routine("missing")
            self.assertFalse(result["disabled"])
            self.assertIn("not found", result["error"])

    def test_edit_changes_only_supplied_fields_and_reenables(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            automations.save_routine("daily check", "shell", "echo old", "old description")
            automations.disable_routine("daily_check")
            result = automations.edit_routine(
                "daily check", payload="echo new", description="updated"
            )
            self.assertTrue(result["edited"])
            self.assertEqual(result["updated_fields"], ["description", "action_payload"])
            row = automations.list_routines()["routines"][0]
            self.assertTrue(row["enabled"])
            self.assertEqual(row["description"], "updated")
            conn = self.connect()
            try:
                payload = conn.execute(
                    "SELECT action_payload FROM routines WHERE name='daily_check'"
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(payload, "echo new")

    def test_edit_missing_fields_and_unknown_routine_are_reported(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            self.assertIn("at least one", automations.edit_routine("missing")["error"])
            result = automations.edit_routine("missing", description="x")
            self.assertFalse(result["edited"])
            self.assertIn("not found", result["error"])

    def test_invalid_routine_input_is_rejected_without_truncation(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            self.assertIn("name is required", automations.save_routine("!!!", "shell", "echo x")["error"])
            self.assertIn("4000 bytes", automations.save_routine("valid", "shell", "x" * 4001)["error"])
            self.assertIn("200 characters", automations.save_routine("valid", "shell", "echo x", "d" * 201)["error"])
            self.assertEqual(automations.list_routines()["routines"], [])

    def test_run_timeout_is_bounded_and_timed_out_status_is_recorded(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            automations.save_routine("timed task", "shell", "echo test")
            with patch("nexus.automations.shell.run_shell", return_value={
                "success": False, "timed_out": True, "stdout": "", "stderr": ""
            }) as runner:
                result = automations.run_routine("timed_task", timeout=15)
            runner.assert_called_once_with(command="echo test", timeout=15)
            self.assertEqual(result["status"], "timed_out")
            self.assertEqual(automations.routine_history("timed_task")["runs"][0]["status"], "timed_out")
            self.assertEqual(automations.list_routines()["routines"][0]["last_status"], "timed_out")

    def test_invalid_timeout_is_rejected_before_execution(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            automations.save_routine("bounded", "shell", "echo test")
            with patch("nexus.automations.shell.run_shell") as runner:
                result = automations.run_routine("bounded", timeout=999)
            self.assertIn("between 5 and 180", result["error"])
            runner.assert_not_called()

    def test_tool_rejects_unknown_actions_and_supports_history(self):
        with patch("nexus.automations.memory.connect", side_effect=self.connect):
            self.assertIn("action must be", automations._tool_routine({"action": "execute"})["error"])
            self.assertEqual(automations._tool_routine({"action": "history"})["runs"], [])


if __name__ == "__main__":
    unittest.main()
