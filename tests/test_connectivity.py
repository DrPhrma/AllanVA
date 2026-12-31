import subprocess
import unittest
from unittest.mock import patch

from nexus import connectivity
from allanva.tools import ToolRegistry


class ConnectivityTests(unittest.TestCase):
    @patch("nexus.connectivity._rish")
    def test_status_parses_wifi_and_bluetooth(self, rish):
        rish.side_effect = [
            ("Wi-Fi is enabled\nmWifiEnabled=true", None),
            ("enabled: false", None),
        ]
        result = connectivity.connectivity_status({})
        self.assertTrue(result["ok"])
        self.assertEqual(result["wifi"]["state"], "on")
        self.assertEqual(result["bluetooth"]["state"], "off")

    @patch("nexus.connectivity._rish")
    def test_status_reports_unknown_for_unrecognised_android_output(self, rish):
        rish.side_effect = [("service dump changed", None), ("not recognised", None)]
        result = connectivity.connectivity_status({})
        self.assertEqual(result["wifi"]["state"], "unknown")
        self.assertEqual(result["bluetooth"]["state"], "unknown")

    @patch("nexus.connectivity._rish")
    def test_status_reports_shizuku_failure(self, rish):
        rish.side_effect = [(None, "not authorised"), (None, "not authorised")]
        result = connectivity.connectivity_status({})
        self.assertFalse(result["ok"])
        self.assertIn("not authorised", result["error"])

    @patch("nexus.connectivity._rish")
    def test_settings_uses_only_fixed_android_action(self, rish):
        rish.return_value = ("Starting: Intent", None)
        result = connectivity.open_connectivity_settings({"target": "bluetooth"})
        self.assertTrue(result["ok"])
        self.assertEqual(rish.call_args.args[0],
                         "am start -a android.settings.BLUETOOTH_SETTINGS")

    @patch("nexus.connectivity._rish")
    def test_settings_rejects_arbitrary_target(self, rish):
        result = connectivity.open_connectivity_settings({"target": "wifi; rm -rf /"})
        self.assertFalse(result["ok"])
        rish.assert_not_called()

    @patch("nexus.connectivity._rish", side_effect=[("Wi-Fi is enabled", None), ("enabled: true", None)])
    def test_connectivity_status_is_read_only_in_registry(self, rish):
        registry = ToolRegistry()
        result = registry.execute("connectivity_status", "{}")
        self.assertTrue(result["ok"])
        rish.assert_called()

    @patch("nexus.connectivity._rish")
    def test_settings_does_not_claim_success_when_shizuku_fails(self, rish):
        rish.return_value = (None, "permission denied")
        result = connectivity.open_connectivity_settings({"target": "wifi"})
        self.assertFalse(result["ok"])
        self.assertIn("permission denied", result["error"])


if __name__ == "__main__":
    unittest.main()
