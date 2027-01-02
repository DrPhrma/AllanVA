import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus import security_scan


class SecurityScanTests(unittest.TestCase):
    def test_detects_secret_without_returning_secret_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            secret = "gsk_" + "Z" * 28
            (root / "config.py").write_text('API_TOKEN = "' + secret + '"\n', encoding="utf-8")
            app_dir = Path(tmp) / ".allanva"
            app_dir.mkdir()
            os.chmod(app_dir, 0o755)
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            with patch.object(security_scan, "PROJECT_ROOT", root), \
                 patch.object(security_scan, "APP_DIR", app_dir), \
                 patch("pathlib.Path.home", return_value=fake_home):
                result = security_scan.scan_repository()
            encoded = json.dumps(result)
            self.assertIn("possible_secret", encoded)
            self.assertIn("permissions_too_open", encoded)
            self.assertNotIn(secret, encoded)
            self.assertIn("config.py", encoded)
            self.assertIn("revoke or rotate", encoded)

    def test_detects_additional_provider_and_service_token_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            tokens = [
                "github_pat_" + "A" * 30,
                "sk_live_" + "B" * 24,
                "npm_" + "C" * 40,
                "SK" + "d" * 32,
            ]
            (root / "secrets.txt").write_text("\n".join(tokens), encoding="utf-8")
            app_dir = Path(tmp) / ".allanva"
            app_dir.mkdir()
            os.chmod(app_dir, 0o700)
            with patch.object(security_scan, "PROJECT_ROOT", root), \
                 patch.object(security_scan, "APP_DIR", app_dir), \
                 patch("pathlib.Path.home", return_value=Path(tmp)):
                result = security_scan.scan_repository()
            encoded = json.dumps(result)
            for token in tokens:
                self.assertNotIn(token, encoded)
            self.assertEqual(result["finding_count"], len(tokens))
            self.assertEqual(
                {item["rule"] for item in result["findings"]},
                {"github_token", "stripe_secret_key", "npm_access_token", "twilio_api_key"},
            )
            self.assertTrue(all(item.get("guidance") for item in result["findings"]))

    def test_clean_repository_reports_no_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "main.py").write_text("print('safe')\n", encoding="utf-8")
            app_dir = Path(tmp) / ".allanva"
            app_dir.mkdir()
            os.chmod(app_dir, 0o700)
            with patch.object(security_scan, "PROJECT_ROOT", root), \
                 patch.object(security_scan, "APP_DIR", app_dir), \
                 patch("pathlib.Path.home", return_value=Path(tmp)):
                result = security_scan.scan_repository()
            self.assertTrue(result["ok"])
            self.assertEqual(result["finding_count"], 0)


if __name__ == "__main__":
    unittest.main()
