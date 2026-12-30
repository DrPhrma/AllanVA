import unittest

from nexus.tool_selector import select_schemas
from allanva.tools import ToolRegistry


class ToolSelectorIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = ToolRegistry(approval_callback=lambda _: False).definitions
        cls.names = {item["function"]["name"] for item in cls.schemas}

    def test_selects_native_time_tool(self):
        selected = {item["function"]["name"] for item in select_schemas("what time is it", self.schemas)}
        self.assertIn("get_local_time", selected)

    def test_selects_scheduled_diagnostics_tool(self):
        selected = {item["function"]["name"] for item in select_schemas("schedule diagnostics every hour", self.schemas)}
        self.assertIn("manage_diagnostics_schedule", selected)

    def test_selects_voice_input_tool(self):
        selected = {item["function"]["name"] for item in select_schemas("listen to me and transcribe", self.schemas)}
        self.assertIn("listen_speech", selected)

    def test_selects_workspace_tools(self):
        selected = {item["function"]["name"] for item in select_schemas("show my workspace files", self.schemas)}
        self.assertIn("list_workspace", selected)

    def test_selects_security_scan(self):
        selected = {item["function"]["name"] for item in select_schemas("scan repository for leaked keys", self.schemas)}
        self.assertIn("run_security_scan", selected)


if __name__ == "__main__":
    unittest.main()
