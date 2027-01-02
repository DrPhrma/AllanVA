import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from nexus import reminders


class ReminderCalendarExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.shared = self.root / "shared"
        self.data = self.root / "nexus"
        self.shared.mkdir()
        self.patches = [
            patch.object(reminders.phone, "SHARED", str(self.shared)),
            patch.object(reminders, "DATA_DIR", self.data),
            patch.object(reminders, "DB_PATH", self.data / "reminders.sqlite3"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_export_creates_importable_ics_with_escaped_title(self):
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        reminders.add_reminder("Review, plan; café", due)
        target = self.shared / "Download" / "AllanVA" / "calendar.ics"
        result = reminders.export_reminders_ics(str(target))
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"], 1)
        content = target.read_bytes()
        text = content.decode("utf-8")
        self.assertIn("BEGIN:VCALENDAR\r\n", text)
        self.assertIn("BEGIN:VEVENT\r\n", text)
        self.assertIn(r"SUMMARY:Review\, plan\; café", text)
        self.assertIn("END:VCALENDAR\r\n", text)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_ics_escaping_and_unicode_line_folding(self):
        self.assertEqual(reminders._ics_escape("a\\b;c,d\ne"),
                         r"a\\b\;c\,d\ne")
        line = "SUMMARY:" + ("é" * 80)
        folded = reminders._fold_ics_line(line)
        self.assertTrue(all(len(part.encode("utf-8")) <= 75
                            for part in folded.split("\r\n")))
        self.assertEqual("".join(part.lstrip(" ") for part in folded.split("\r\n")),
                         line)

    def test_export_refuses_overwrite_and_paths_outside_allowed_roots(self):
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        reminders.add_reminder("Test reminder", due)
        target = self.shared / "calendar.ics"
        reminders.export_reminders_ics(str(target))
        with self.assertRaises(reminders.ReminderError):
            reminders.export_reminders_ics(str(target))
        with self.assertRaises(reminders.ReminderError):
            reminders.export_reminders_ics(str(self.root / "outside.ics"))


    def test_export_rejects_symlinked_parent_directory(self):
        outside = self.root / "outside"
        outside.mkdir()
        link = self.shared / "linked"
        link.symlink_to(outside, target_is_directory=True)
        target = link / "calendar.ics"
        with self.assertRaisesRegex(reminders.ReminderError, "symbolic links"):
            reminders.export_reminders_ics(str(target))
        self.assertFalse((outside / "calendar.ics").exists())

    def test_export_does_not_overwrite_destination_created_after_validation(self):
        target = self.shared / "raced.ics"
        def create_race(_path):
            target.write_text("pre-existing", encoding="utf-8")
            return target
        with patch.object(reminders, "_ics_target", side_effect=create_race):
            with self.assertRaisesRegex(reminders.ReminderError, "already exists"):
                reminders.export_reminders_ics(str(target))
        self.assertEqual(target.read_text(encoding="utf-8"), "pre-existing")


    def test_export_includes_more_than_100_reminders_up_to_the_500_limit(self):
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        for index in range(125):
            reminders.add_reminder("Reminder %03d" % index, due)
        target = self.shared / "bulk.ics"
        result = reminders.export_reminders_ics(str(target))
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"], 125)
        self.assertEqual(target.read_text(encoding="utf-8").count("BEGIN:VEVENT"), 125)


if __name__ == "__main__":
    unittest.main()
