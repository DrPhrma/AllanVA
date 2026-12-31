import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus import app_control


class AppControlTests(unittest.TestCase):
    @patch("nexus.app_control.apk_path", return_value="/data/app/base.apk")
    @patch("nexus.app_control.shutil.which", return_value=None)
    def test_label_falls_back_to_package_when_aapt2_is_missing(self, _which, _apk):
        result = app_control.extract_label("com.example.player")
        self.assertEqual(result, {"name": "com.example.player", "package": "com.example.player"})

    def test_list_apps_reports_shizuku_authorization_issue_when_empty(self):
        with patch("nexus.app_control.discover_apps", return_value=[]):
            result = app_control.list_apps({})
        self.assertEqual(result["count"], 0)
        self.assertIn("Shizuku", result["error"])

    def test_list_apps_can_match_package_id_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "apps.json"
            with patch.object(app_control, "CACHE", cache), \
                 patch("nexus.app_control.installed_packages", return_value=["com.spotify.music"]), \
                 patch("nexus.app_control.extract_label", side_effect=lambda p: {"name": p, "package": p}):
                result = app_control.list_apps({"query": "spotify", "refresh": True})
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["apps"][0]["package"], "com.spotify.music")


if __name__ == "__main__":
    unittest.main()
