import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus import browser


class BrowserAllowlistTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config_dir = root / ".allanva"
        self.config_file = self.config_dir / "browser_allowlist.json"
        self.dir_patch = patch.object(browser, "CONFIG_DIR", self.config_dir)
        self.file_patch = patch.object(browser, "CONFIG_FILE", self.config_file)
        self.dir_patch.start()
        self.file_patch.start()

    def tearDown(self):
        self.file_patch.stop()
        self.dir_patch.stop()
        self.temp.cleanup()

    def test_allowlist_add_remove_and_permissions(self):
        result = browser.update_allowlist("docs.example.com")
        self.assertEqual(result["allowed_hosts"], ["docs.example.com"])
        self.assertEqual(self.config_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(browser.update_allowlist("docs.example.com", False)["allowed_hosts"], [])

    def test_allowlist_rejects_wildcards_and_local_hosts(self):
        for host in ("*.example.com", "localhost", "127.0.0.1", "example.com:443"):
            with self.subTest(host=host):
                with self.assertRaises(browser.BrowserError):
                    browser.update_allowlist(host)

    def test_navigation_requires_exact_allowlisted_https_host(self):
        browser.update_allowlist("docs.example.com")
        self.assertFalse(browser.browser_navigate({"url": "http://docs.example.com"} )["ok"])
        self.assertFalse(browser.browser_navigate({"url": "https://sub.docs.example.com"})["ok"])
        self.assertFalse(browser.browser_navigate({"url": "https://other.example.com"})["ok"])

    def test_cdp_endpoint_rejects_remote_hosts(self):
        with patch.dict(os.environ, {"ALLANVA_BROWSER_CDP": "http://192.0.2.10:9222"}):
            with self.assertRaisesRegex(browser.BrowserError, "loopback"):
                browser._endpoint()

    def test_tool_registry_requires_approval_for_browser_actions(self):
        from allanva.tools import ToolRegistry
        with tempfile.TemporaryDirectory() as tmp:
            registry = ToolRegistry(workspace=tmp, approval_callback=lambda preview: False)
            result = registry.execute("browser_navigate", json.dumps({"url": "https://docs.example.com"}))
        self.assertFalse(result["approved"])
        self.assertTrue(result["cancelled"])


    def test_allowlist_update_rejects_symlinked_temp_and_config(self):
        outside = Path(self.temp.name) / "outside.json"
        outside.write_text('{"allowed_hosts":["evil.example"]}')
        self.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = self.config_file.with_suffix(".tmp")
        temp.symlink_to(outside)
        with self.assertRaisesRegex(browser.BrowserError, "temporary file"):
            browser.update_allowlist("docs.example.com")
        temp.unlink()
        self.config_file.symlink_to(outside)
        with self.assertRaisesRegex(browser.BrowserError, "symlinked browser allow-list"):
            browser.update_allowlist("docs.example.com")
        self.assertIn("evil.example", outside.read_text())

    def test_allowlist_read_fails_closed_for_symlinked_config(self):
        outside = Path(self.temp.name) / "outside.json"
        outside.write_text('{"allowed_hosts":["docs.example.com"]}')
        self.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.config_file.symlink_to(outside)
        self.assertEqual(browser.allowed_hosts(), [])


if __name__ == "__main__":
    unittest.main()
