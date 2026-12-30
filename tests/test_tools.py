import json
import unittest
from allanva.tools import ToolError, ToolRegistry

class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()

    def test_only_registered_tools_are_exposed(self):
        names = [item["function"]["name"] for item in self.registry.definitions]
        self.assertEqual(names, ["get_local_time", "get_termux_environment"])

    def test_local_time_returns_timezone_aware_value(self):
        result = self.registry.execute("get_local_time", "{}")
        self.assertIn("T", result["local_time"])
        self.assertTrue(result["utc_offset"])

    def test_environment_diagnostics_do_not_return_secrets(self):
        result = self.registry.execute("get_termux_environment", "{}")
        self.assertIn("python", result)
        self.assertNotIn("api_key", json.dumps(result).lower())
        self.assertNotIn("token", json.dumps(result).lower())

    def test_unknown_tool_is_rejected(self):
        with self.assertRaises(ToolError):
            self.registry.execute("run_shell", "{}")

    def test_arguments_are_strict(self):
        with self.assertRaises(ToolError):
            self.registry.execute("get_local_time", '{"command":"id"}')

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(ToolError):
            self.registry.execute("get_local_time", "{broken")

if __name__ == "__main__":
    unittest.main()
