import subprocess
import unittest
from unittest.mock import patch

from nexus import communications


class EmailDraftComposerTests(unittest.TestCase):
    def test_valid_request_opens_prefilled_draft_without_sending(self):
        process = subprocess.CompletedProcess(["termux-open"], 0, "", "")
        with patch.object(communications.shutil, "which", return_value="/usr/bin/termux-open"), patch.object(
            communications.subprocess, "run", return_value=process
        ) as run:
            result = communications.compose_email_draft({
                "to": ["person@example.com"],
                "cc": "copy@example.org",
                "subject": "Project update",
                "body": "First line\nSecond line\twith tab",
            })
        self.assertTrue(result["ok"])
        self.assertTrue(result["opened"])
        self.assertEqual(result["recipient_count"], 1)
        self.assertEqual(result["cc_count"], 1)
        command = run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/termux-open")
        self.assertIn("mailto:person@example.com", command[1])
        self.assertIn("cc=copy%40example.org", command[1])
        self.assertIn("subject=Project%20update", command[1])
        self.assertIn("body=First%20line%0ASecond%20line%09with%20tab", command[1])
        self.assertFalse(any("send" in part.lower() for part in command))
        self.assertIn("press Send yourself", result["note"])

    def test_subject_rejects_newlines_and_control_characters(self):
        for subject in ("line one\nline two", "bad\x01subject", "bad\x7fsubject"):
            with self.subTest(subject=repr(subject)):
                with patch.object(communications.shutil, "which") as which:
                    result = communications.compose_email_draft({
                        "to": "person@example.com", "subject": subject
                    })
                self.assertFalse(result["ok"])
                which.assert_not_called()

    def test_body_allows_line_breaks_but_rejects_other_controls(self):
        process = subprocess.CompletedProcess(["termux-open"], 0, "", "")
        with patch.object(communications.shutil, "which", return_value="/usr/bin/termux-open"), patch.object(
            communications.subprocess, "run", return_value=process
        ):
            good = communications.compose_email_draft({
                "to": "person@example.com", "body": "line one\nline two\tend\r"
            })
        self.assertTrue(good["ok"])
        with patch.object(communications.shutil, "which") as which:
            bad = communications.compose_email_draft({
                "to": "person@example.com", "body": "bad\x02body"
            })
        self.assertFalse(bad["ok"])
        which.assert_not_called()

    def test_invalid_and_excessive_recipient_lists_are_rejected(self):
        for recipients in ("not-an-address", "person@example.com;other@example.com",
                           ["person@example.com"] * 6):
            with self.subTest(recipients=recipients):
                result = communications.compose_email_draft({"to": recipients})
                self.assertFalse(result["ok"])

    def test_missing_android_mail_opener_is_reported(self):
        with patch.object(communications.shutil, "which", return_value=None):
            result = communications.compose_email_draft({"to": "person@example.com"})
        self.assertFalse(result["ok"])
        self.assertIn("unavailable", result["error"])

    def test_tool_schema_and_handler_are_registered(self):
        self.assertIn("compose_email_draft", communications.TOOLS)
        self.assertTrue(any(
            item["function"]["name"] == "compose_email_draft"
            for item in communications.SCHEMAS
        ))


if __name__ == "__main__":
    unittest.main()
