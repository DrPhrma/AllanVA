import json
import unittest
from unittest.mock import patch

from nexus import termux_api
from allanva.tools import ToolRegistry


class DeviceControlTests(unittest.TestCase):
    @patch("nexus.termux_api._run_api")
    def test_volume_up_reads_current_and_sets_increment(self, run_api):
        run_api.side_effect = [
            {"ok": True, "data": [{"stream": "music", "volume": 4, "max_volume": 15}]},
            {"ok": True, "data": {}},
        ]
        result = termux_api.control_device("volume_up", stream="music")
        self.assertTrue(result["ok"])
        self.assertEqual(result["volume"], 5)
        self.assertEqual(run_api.call_args.args[0], ["termux-volume", "music", "5"])

    @patch("nexus.termux_api._run_api")
    def test_volume_up_clamps_to_maximum(self, run_api):
        run_api.side_effect = [
            {"ok": True, "data": [{"stream": "music", "volume": 15, "max_volume": 15}]},
            {"ok": True, "data": {}},
        ]
        result = termux_api.control_device("volume_up", stream="music")
        self.assertEqual(result["volume"], 15)

    @patch("nexus.termux_api._run_api")
    def test_brightness_range_is_validated(self, run_api):
        result = termux_api.control_device("brightness_set", value=300)
        self.assertFalse(result["ok"])
        run_api.assert_not_called()

    @patch("nexus.termux_api._run_api")
    def test_flashlight_uses_termux_api(self, run_api):
        run_api.return_value = {"ok": True, "text": ""}
        result = termux_api.control_device("flashlight_on")
        self.assertTrue(result["ok"])
        run_api.assert_called_once_with(["termux-torch", "on"])

    def test_device_control_requires_approval(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        result = registry.execute("control_device", json.dumps({"action": "volume_up"}))
        self.assertTrue(result["cancelled"])
        self.assertEqual(len(seen), 1)
        self.assertIn("control_device", seen[0])


if __name__ == "__main__":
    unittest.main()
