import tempfile
import unittest

from allanva.tools import ToolRegistry


class ToolPermissionClassificationTests(unittest.TestCase):
    def test_every_high_risk_tool_has_an_explicit_approval_classification(self):
        required = {
            "run_shell", "run_python", "launch_app", "android_action",
            "install_apk", "download_apk", "download_file", "find_pdfs",
            "pdf_to_text", "open_file", "open_pdf", "send_notification",
            "speak_text", "speak_aloud", "listen_speech", "manage_routine",
            "clipboard", "manage_git", "manage_diagnostics_schedule",
            "control_device", "create_music_playlist", "add_music_to_playlist",
            "open_connectivity_settings", "browser_navigate", "browser_snapshot",
            "browser_click", "browser_fill", "browser_press", "inspect_screen", "tap_text", "type_text", "press_key", "manage_app_allowlist", "manage_reminders", "compose_email_draft", "compose_email_draft",
        }
        with tempfile.TemporaryDirectory() as workspace:
            registry = ToolRegistry(workspace=workspace, approval_callback=lambda _: False)
        descriptions = {item["name"]: item for item in registry.descriptions}
        missing = sorted(required - set(descriptions))
        self.assertEqual(missing, [])
        acceptable = {
            "required_each_time", "NEXUS_on_screen_confirmation",
            "required_for_schedule_or_cancel",
            "required_for_save_run_disable_delete",
            "required_for_add_delete", "required_for_add_delete_export",
        }
        for name in required:
            with self.subTest(tool=name):
                self.assertIn(descriptions[name]["approval"], acceptable)

    def test_read_only_browser_status_does_not_require_approval(self):
        with tempfile.TemporaryDirectory() as workspace:
            registry = ToolRegistry(workspace=workspace, approval_callback=lambda _: False)
        descriptions = {item["name"]: item for item in registry.descriptions}
        self.assertEqual(descriptions["browser_status"]["approval"], "not_required")
        self.assertEqual(descriptions["run_security_scan"]["approval"], "not_required")


if __name__ == "__main__":
    unittest.main()
