import unittest
from unittest.mock import patch

from nexus import android_actions


class AndroidForegroundUITests(unittest.TestCase):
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
        self.assertIn("rm -f /sdcard/AllanVA-uiautomator.xml", run.call_args_list[-1].args[0])

    def test_ambiguous_tap_requires_match_index(self):
        nodes = [
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,0][100,100]"},
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,100][100,200]"},
        ]
        with patch.object(android_actions, "_screen_nodes", return_value=(nodes, None)), \
             patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.tap_text({"text": "Continue"})
        self.assertTrue(result["ambiguous"])
        run.assert_not_called()

    def test_tap_text_uses_selected_bounds(self):
        nodes = [
            {"text": "Continue", "content_description": "", "enabled": True,
             "bounds": "[0,100][100,200]"}
        ]
        with patch.object(android_actions, "_screen_nodes", return_value=(nodes, None)), \
             patch.object(android_actions, "_rish_fixed", return_value={"ok": True}) as run:
            result = android_actions.tap_text({"text": "Continue"})
        self.assertTrue(result["ok"])
        self.assertEqual(run.call_args.args[0], "input tap 50 150")

    def test_type_text_blocks_password_fields(self):
        node = {"focused": True, "password": True, "class": "android.widget.EditText"}
        with patch.object(android_actions, "_screen_nodes", return_value=([node], None)), \
             patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.type_text({"text": "secret"})
        self.assertFalse(result["ok"])
        self.assertIn("password", result["error"])
        run.assert_not_called()

    def test_type_text_shell_quotes_input_and_does_not_return_content(self):
        node = {"focused": True, "password": False, "class": "android.widget.EditText"}
        value = "hello; rm -rf /"
        with patch.object(android_actions, "_screen_nodes", return_value=([node], None)), \
             patch.object(android_actions, "_rish_fixed", return_value={"ok": True}) as run:
            result = android_actions.type_text({"text": value})
        self.assertTrue(result["ok"])
        self.assertEqual(result["characters"], len(value))
        self.assertNotIn(value, str(result))
        self.assertEqual(run.call_args.args[0], "input text 'hello;%srm -rf /'")

    def test_unsupported_key_is_rejected(self):
        with patch.object(android_actions, "_rish_fixed") as run:
            result = android_actions.press_key({"key": "delete_all"})
        self.assertFalse(result["ok"])
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
