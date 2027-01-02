import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from nexus import communications


class EmailDraftComposerTests(unittest.TestCase):
    def test_opens_prefilled_draft_without_sending_or_returning_body(self):
        process = Mock(returncode=0, stdout="", stderr="")
        body = "Please review this draft.\nThanks!"
        with patch.object(communications.shutil, "which", return_value="/usr/bin/termux-open"), patch(
            "nexus.communications.subprocess.run", return_value=process
        ) as run:
            result = communications.compose_email_draft({
                "to": ["person@example.com"], "cc": "copy@example.org",
                "subject": "Project update", "body": body,
            })
        self.assertTrue(result["ok"])
        self.assertIn("press send yourself", result["note"].lower())
        self.assertNotIn(body, str(result))
        command = run.call_args.args[0]
        parsed = urlparse(command[1])
        self.assertEqual(parsed.scheme, "mailto")
        self.assertEqual(parsed.path, "person@example.com")
        params = parse_qs(parsed.query)
        self.assertEqual(params["cc"], ["copy@example.org"])
        self.assertEqual(params["subject"], ["Project update"])
        self.assertEqual(params["body"], [body])
        self.assertFalse(run.call_args.kwargs.get("shell", True))

    def test_rejects_header_injection_and_invalid_recipients(self):
        self.assertFalse(communications.compose_email_draft({
            "to": "person@example.com", "subject": "Hi\r\nBcc: hidden@example.com"
        })["ok"])
        self.assertFalse(communications.compose_email_draft({
            "to": "not-an-email", "subject": "Hi"
        })["ok"])

    def test_falls_back_to_android_am_without_termux_open(self):
        process = Mock(returncode=0, stdout="", stderr="")
        with patch.object(communications.shutil, "which", side_effect=lambda name: {
            "termux-open": None, "am": "/system/bin/am"
        }.get(name)), patch("nexus.communications.subprocess.run", return_value=process) as run:
            result = communications.compose_email_draft({"to": "person@example.com"})
        self.assertTrue(result["ok"])
        self.assertEqual(run.call_args.args[0][:4],
                         ["/system/bin/am", "start", "-a", "android.intent.action.SENDTO"])


if __name__ == "__main__":
    unittest.main()
