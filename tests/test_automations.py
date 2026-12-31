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


if __name__ == "__main__":
    unittest.main()
