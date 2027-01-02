import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from nexus import reminders


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.dir_patch = patch.object(reminders, "DATA_DIR", root / ".nexus")
        self.db_patch = patch.object(reminders, "DB_PATH", root / ".nexus" / "reminders.sqlite3")
        self.runner_patch = patch.object(reminders, "RUNNER", root / ".nexus" / "dispatch_reminders.sh")
        self.dir_patch.start()
        self.db_patch.start()
        self.runner_patch.start()

    def tearDown(self):
        self.runner_patch.stop()
        self.db_patch.stop()
        self.dir_patch.stop()
        self.temp.cleanup()

    def future(self):
        return (datetime.now(timezone(timedelta(hours=5, minutes=30))) +
                timedelta(hours=2)).isoformat()

    def test_add_and_list_timezone_aware_reminder(self):
        created = reminders.add_reminder("Revise maths", self.future())
        self.assertTrue(created["ok"])
        rows = reminders.list_reminders()["reminders"]
        self.assertEqual(rows[0]["id"], created["id"])
        self.assertEqual(rows[0]["title"], "Revise maths")

    def test_rejects_timezone_naive_past_and_secret_titles(self):
        with self.assertRaisesRegex(reminders.ReminderError, "timezone offset"):
            reminders.add_reminder("Study", "2027-01-01T09:00:00")
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with self.assertRaisesRegex(reminders.ReminderError, "future"):
            reminders.add_reminder("Study", past)
        with self.assertRaisesRegex(reminders.ReminderError, "credential"):
            reminders.add_reminder("api_key=supersecret", self.future())

    def test_delete_only_removes_pending_reminders(self):
        created = reminders.add_reminder("Read chapter", self.future())
        self.assertTrue(reminders.delete_reminder(created["id"])["ok"])
        self.assertEqual(reminders.list_reminders()["count"], 0)
        self.assertFalse(reminders.delete_reminder(created["id"])["ok"])

    def test_dispatch_marks_success_and_keeps_failed_items_pending(self):
        conn = reminders._connect()
        now = datetime.now(timezone.utc)
        conn.execute("INSERT INTO reminders(title,due_at,created_at) VALUES(?,?,?)",
                     ("Due success", (now - timedelta(minutes=2)).isoformat(), now.isoformat()))
        conn.execute("INSERT INTO reminders(title,due_at,created_at) VALUES(?,?,?)",
                     ("Due failure", (now - timedelta(minutes=1)).isoformat(), now.isoformat()))
        conn.commit()
        conn.close()
        def notify(args):
            return {"ok": True} if "Due success" in args else {"error": "permission denied"}
        result = reminders.dispatch_due(now=now, notifier=notify)
        self.assertEqual(len(result["sent_ids"]), 1)
        self.assertEqual(len(result["failed"]), 1)
        all_rows = reminders.list_reminders(include_sent=True)["reminders"]
        statuses = {row["title"]: row["status"] for row in all_rows}
        self.assertEqual(statuses["Due success"], "sent")
        self.assertEqual(statuses["Due failure"], "pending")

    def test_scheduler_is_fixed_and_periodic(self):
        with patch("nexus.reminders.shutil.which", return_value="/fake/termux-job-scheduler"), \
             patch("nexus.reminders.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "scheduled"
            run.return_value.stderr = ""
            result = reminders.schedule_reminders()
        self.assertTrue(result["scheduled"])
        args = run.call_args.args[0]
        self.assertIn("--period-ms", args)
        self.assertIn(str(15 * 60 * 1000), args)
        self.assertIn("--script", args)
        self.assertTrue(reminders.RUNNER.exists())

    def test_tool_listing_is_read_only_and_add_requires_approval(self):
        import json
        from allanva.tools import ToolRegistry
        with tempfile.TemporaryDirectory() as workspace:
            registry = ToolRegistry(workspace=workspace, approval_callback=lambda _: False)
            listing = registry.execute("manage_reminders", json.dumps({"action": "list"}))
            self.assertIn("reminders", listing)
            denied = registry.execute("manage_reminders", json.dumps({
                "action": "add", "title": "Study", "due_at": self.future()
            }))
        self.assertTrue(denied["cancelled"])
        self.assertEqual(reminders.list_reminders()["count"], 0)


if __name__ == "__main__":
    unittest.main()
