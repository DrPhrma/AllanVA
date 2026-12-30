import json
import unittest

from nexus import config, router, doctor
from allanva.tools import ToolRegistry


class NexusByokTests(unittest.TestCase):
    def setUp(self):
        self.old = config.get_byok_config()

    def tearDown(self):
        config._BYOK = self.old
        if self.old:
            config.configure_byok(self.old)

    def test_router_uses_only_allanva_byok(self):
        config.configure_byok({
            "base_url": "https://api.groq.com/openai/v1",
            "model": "example-model",
            "api_key": "test-key-not-real",
        })
        cfgs = router.provider_configs()
        self.assertEqual(list(cfgs), ["byok"])
        self.assertEqual(cfgs["byok"]["api_key"], "test-key-not-real")
        self.assertEqual(router.get_active_provider(), ("byok", []))

    def test_multiple_encrypted_byok_profiles_are_available_without_fallback(self):
        profiles = {
            "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1",
                     "model": "groq-model", "api_key": "groq-test-key"},
            "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1",
                       "model": "openai-model", "api_key": "openai-test-key"},
        }
        config.configure_byok(profiles["groq"], profiles, "groq")
        self.assertEqual(set(router.provider_configs()), {"groq", "openai"})
        self.assertEqual(router.get_active_provider(), ("groq", []))
        config.set_active_byok("openai")
        self.assertEqual(router.get_active_provider(), ("openai", []))

    def test_tool_registry_loads_nexus_capabilities(self):
        registry = ToolRegistry(approval_callback=lambda _: False)
        names = {item["function"]["name"] for item in registry.definitions}
        self.assertIn("search_files", names)
        self.assertIn("read_pdf", names)
        self.assertIn("run_shell", names)
        self.assertIn("manage_git", names)
        self.assertIn("manage_diagnostics_schedule", names)
        self.assertIn("run_security_scan", names)

    def test_shell_execution_is_blocked_when_declined(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        result = registry.execute("run_shell", json.dumps({"command": "echo not-run"}))
        self.assertTrue(result["cancelled"])
        self.assertEqual(len(seen), 1)

    def test_diagnostics_uses_allanva_encrypted_byok_state(self):
        config.configure_byok({
            "base_url": "https://api.groq.com/openai/v1",
            "model": "example-model",
            "api_key": "test-key-not-real",
        })
        self.assertEqual(doctor._read_env_keys(), {"ALLANVA_ENCRYPTED_BYOK": True})

    def test_voice_and_download_actions_require_approval(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        for name, args in (
            ("listen_speech", {}),
            ("speak_aloud", {"text": "test"}),
            ("find_pdfs", {"query": "test"}),
            ("open_file", {"number": 1}),
        ):
            result = registry.execute(name, json.dumps(args))
            self.assertTrue(result["cancelled"], name)
        self.assertEqual(len(seen), 4)
        self.assertIn("listen_speech", seen[0])

    def test_nexus_tool_arguments_are_type_checked_before_approval(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        with self.assertRaisesRegex(Exception, "must be string"):
            registry.execute("run_shell", json.dumps({"command": 123}))
        self.assertEqual(seen, [])

    def test_background_schedule_requires_approval(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        result = registry.execute("manage_diagnostics_schedule", json.dumps({
            "action": "schedule", "interval_minutes": 60, "persisted": False
        }))
        self.assertTrue(result["cancelled"])
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
