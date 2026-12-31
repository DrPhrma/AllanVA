import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from nexus import android_actions


class AndroidForegroundUITests(unittest.TestCase):
    def test_app_allowlist_persists_add_and_remove(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".nexus" / "android_allowed_packages.json"
            with patch.object(android_actions, "ALLOWLIST_FILE", path), patch.object(android_actions, "ALLOWED_PACKAGES", set(android_actions.DEFAULT_ALLOWED_PACKAGES)):
                added = android_actions.manage_app_allowlist("add", "com.example.demo")
                self.assertTrue(added["ok"])
                self.assertIn("com.example.demo", json.loads(path.read_text()))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                removed = android_actions.manage_app_allowlist("remove", "com.example.demo")
                self.assertTrue(removed["ok"])
                self.assertNotIn("com.example.demo", json.loads(path.read_text()))

    def test_bounds_parser_validates_and_returns_center(self):
        self.assertEqual(android_actions._bounds_center("[0,0][100,200]"), (50, 100))
        self.assertIsNone(android_actions._bounds_center("[100,0][0,200]"))
        self.assertIsNone(android_actions._bounds_center("[0,0][20000,20000]"))
        self.assertIsNone(android_actions._bounds_center("invalid"))

    def test_screen_dump_omits_password_values_and_cleans_up_file(self):
        xml = ('<hierarchy>'
               '<node text="Settings" content-desc="" class="android.widget.Button" '
               'clickable="true" enabled="true" bounds="[0,0][100,100]" />'
               '<node text="hidden-secret" password="true" class="android.widget.EditText" '
               'focused="true" bounds="[0,100][100,200]" />'
               '</hierarchy>')
        with patch.object(android_actions, "_rish_fixed", side_effect=[
            {"ok": True}, {"ok": True, "stdout": xml}, {"ok": True}
        ]) as run:
            nodes, error = android_actions._screen_nodes()
        self.assertIsNone(error)
        self.assertEqual(nodes[0]["text"], "Settings")
        self.assertEqual(nodes[1]["text"], "")
        self.assertTrue(nodes[1]["password"])
        self.assertNotIn("hidden-secret", str(nodes))
        self.assertIn("rm -f /data/local/tmp/AllanVA-uiautomator.xml", run.call_args_list[-1].args[0])

    def test_ambiguous_tap_requires_match_index(self):
        nodes = [
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,0][100,100]"},
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,100][100,200]"},
        ]
        with patch.object(android_actions, "_screen_nodes", return_value=(nodes, None)), patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.tap_text({"text": "Continue"})
        self.assertTrue(result["ambiguous"])
        run.assert_not_called()

    def test_tap_text_uses_selected_bounds(self):
        nodes = [
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,100][100,200]"}
        ]
        with patch.object(android_actions, "_screen_nodes", return_value=(nodes, None)), patch.object(android_actions, "_rish_fixed", return_value={"ok": True}) as run:
            result = android_actions.tap_text({"text": "Continue"})
        self.assertTrue(result["ok"])
        self.assertEqual(run.call_args.args[0], "input tap 50 150")

    def test_type_text_blocks_password_fields(self):
        node = {"focused": True, "password": True, "class": "android.widget.EditText"}
        with patch.object(android_actions, "_screen_nodes", return_value=([node], None)), patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.type_text({"text": "secret"})
        self.assertFalse(result["ok"])
        self.assertIn("password", result["error"])
        run.assert_not_called()

    def test_type_text_shell_quotes_input_and_does_not_return_content(self):
        node = {"focused": True, "password": False, "class": "android.widget.EditText"}
        value = "hello; rm -rf /"
        with patch.object(android_actions, "_screen_nodes", return_value=([node], None)), patch.object(android_actions, "_rish_fixed", return_value={"ok": True}) as run:
            result = android_actions.type_text({"text": value})
        self.assertTrue(result["ok"])
        self.assertEqual(result["characters"], len(value))
        self.assertNotIn(value, str(result))
        self.assertEqual(run.call_args.args[0], "input text 'hello;%srm%s-rf%s/'")

    def test_shizuku_command_terminates_process_group_on_ctrl_c(self):
        from unittest.mock import Mock
        import signal
        import subprocess
        process = Mock()
        process.pid = 4321
        process.communicate.side_effect = [KeyboardInterrupt(), ("", "")]
        with patch("nexus.android_actions.shutil.which", return_value="rish"), patch(
            "nexus.android_actions.subprocess.Popen", return_value=process
        ), patch("nexus.android_actions.os.killpg") as killpg:
            with self.assertRaises(KeyboardInterrupt):
                android_actions._rish_fixed("uiautomator dump /data/local/tmp/test.xml")
        killpg.assert_called_once_with(4321, signal.SIGTERM)

    def test_unsupported_key_is_rejected(self):
        with patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.press_key({"key": "delete_all"})
        self.assertFalse(result["ok"])
        run.assert_not_called()


    def test_shizuku_timeout_terminates_process_group(self):
        from unittest.mock import Mock
        import subprocess
        proc = Mock()
        proc.pid = 4321
        proc.communicate.side_effect = [
            subprocess.TimeoutExpired("rish", 1),
            ("", "terminated"),
        ]
        proc.returncode = -15
        with patch.object(android_actions.shutil, "which", return_value="/fake/rish"), \
             patch.object(android_actions.subprocess, "Popen", return_value=proc) as popen, \
             patch.object(android_actions.os, "killpg") as killpg:
            result = android_actions._rish_fixed("input keyevent 4", timeout=1)
        self.assertFalse(result["ok"])
        self.assertIn("timed out", result["error"])
        popen.assert_called_once()
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        killpg.assert_called_once()

    def test_inspect_screen_reports_only_visible_nodes(self):
        nodes = [{"text": "Settings", "password": False}]
        with patch.object(android_actions, "_screen_nodes", return_value=(nodes, None)):
            result = android_actions.inspect_screen()
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 1)
        self.assertNotIn("secret", str(result))


    def test_failed_screen_dump_removes_stale_hierarchy(self):
        with patch.object(android_actions.shutil, "which", return_value="/fake/rish"), \
             patch.object(android_actions, "_rish_fixed", side_effect=[
                 {"ok": False, "error": "uiautomator unavailable"},
                 {"ok": True},
             ]) as run:
            nodes, error = android_actions._screen_nodes()
        self.assertEqual(nodes, [])
        self.assertIn("unavailable", error)
        self.assertEqual(run.call_args_list[-1].args[0],
                         "rm -f /data/local/tmp/AllanVA-uiautomator.xml")


if __name__ == "__main__":
    unittest.main()
