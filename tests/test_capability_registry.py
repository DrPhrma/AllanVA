import unittest

from allanva.tools import ToolRegistry
from nexus import tools as nexus_tools


class CapabilityRegistryTests(unittest.TestCase):
    def test_every_registered_schema_has_a_handler(self):
        names = [item.get("function", {}).get("name") for item in nexus_tools.SCHEMAS]
        self.assertTrue(names)
        missing = sorted({name for name in names if name not in nexus_tools.TOOLS})
        self.assertEqual(missing, [])

    def test_tool_names_are_unique(self):
        names = [item.get("function", {}).get("name") for item in nexus_tools.SCHEMAS]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        self.assertEqual(duplicates, [])

    def test_required_termux_capability_families_are_registered(self):
        registry = ToolRegistry(approval_callback=lambda _action: False)
        names = {item.get("function", {}).get("name") for item in registry.definitions}
        expected = {
            "search_files", "read_pdf", "download_apk", "run_shell",
            "run_python", "launch_app", "android_action", "manage_git",
            "listen_speech", "speak_aloud", "manage_routine",
            "manage_diagnostics_schedule", "run_security_scan",
            "inspect_project", "search_project", "shizuku_setup_guide", "verify_shizuku_access",
              "control_device", "search_music", "create_music_playlist", "search_chat_export",
        }
        self.assertTrue(expected.issubset(names), sorted(expected - names))

    def test_nexus_tool_registry_is_available(self):
        registry = ToolRegistry(approval_callback=lambda _action: False)
        self.assertIsNone(registry._nexus_load_error)
        self.assertGreater(len(registry._nexus_definitions), 0)


if __name__ == "__main__":
    unittest.main()
