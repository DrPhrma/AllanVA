import json
import unittest
from unittest.mock import patch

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

    def test_native_profile_kinds_survive_encrypted_vault_bridge(self):
        profiles = {
            "claude": {"label": "Claude", "base_url": "https://api.anthropic.com/v1",
                       "model": "claude-test", "api_key": "claude-test-key",
                       "kind": "anthropic"},
            "gemini": {"label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
                       "model": "gemini-test", "api_key": "gemini-test-key",
                       "kind": "gemini"},
        }
        config.configure_byok(profiles["claude"], profiles, "claude")
        cfgs = router.provider_configs()
        self.assertEqual(cfgs["claude"]["kind"], "anthropic")
        self.assertEqual(cfgs["gemini"]["kind"], "gemini")
        self.assertEqual(config.get_byok_config()["kind"], "anthropic")
        config.set_active_byok("gemini")
        self.assertEqual(config.get_byok_config()["kind"], "gemini")

    def test_router_dispatches_native_profiles_without_fallback(self):
        profiles = {
            "claude": {"label": "Claude", "base_url": "https://api.anthropic.com/v1",
                       "model": "claude-test", "api_key": "claude-test-key",
                       "kind": "anthropic"},
            "gemini": {"label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
                       "model": "gemini-test", "api_key": "gemini-test-key",
                       "kind": "gemini"},
        }
        config.configure_byok(profiles["claude"], profiles, "claude")
        with patch("nexus.router._call_anthropic", return_value=(
            {"role": "assistant", "content": "claude-native"}, {}
        )) as anthropic, patch("nexus.router.record_usage"):
            result = router.route_chat([{"role": "user", "content": "hello"}],
                                       allow_fallback=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"]["content"], "claude-native")
        anthropic.assert_called_once()
        config.set_active_byok("gemini")
        with patch("nexus.router._call_gemini", return_value=(
            {"role": "assistant", "content": "gemini-native"}, {}
        )) as gemini, patch("nexus.router.record_usage"):
            result = router.route_chat([{"role": "user", "content": "hello"}],
                                       allow_fallback=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"]["content"], "gemini-native")
        gemini.assert_called_once()

    def test_local_loopback_profile_can_run_without_api_key(self):
        local = {
            "label": "Local Ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "llama3.2:3b",
            "api_key": "",
            "kind": "openai_compat",
        }
        config.configure_byok(local)
        cfg = router.provider_configs()["byok"]
        self.assertFalse(cfg["requires_key"])
        self.assertTrue(cfg["has_key"])
        self.assertTrue(cfg["configured"])

    def test_non_loopback_http_profile_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            config.configure_byok({
                "label": "Unsafe remote",
                "base_url": "http://example.com/v1",
                "model": "model",
                "api_key": "test-key",
                "kind": "openai_compat",
            })

    def test_profile_daily_token_limit_is_preserved_and_enforced(self):
        profile = {
            "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
            "model": "groq-model", "api_key": "groq-test-key",
            "kind": "openai_compat", "daily_token_limit": 5000,
        }
        config.configure_byok(profile)
        self.assertEqual(router.provider_configs()["byok"]["daily_token_limit"], 5000)
        with patch("nexus.router.usage_limit_status", return_value={
            "allowed": False, "tokens_today": 5000, "daily_token_limit": 5000
        }), patch("nexus.router._call_openai_compat") as call:
            result = router.route_chat([{"role": "user", "content": "hello"}],
                                       allow_fallback=False)
        self.assertFalse(result["ok"])
        self.assertIn("Daily token limit reached", result["attempts"][0])
        call.assert_not_called()

    def test_invalid_daily_token_limit_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "between 0 and 10000000"):
            config.configure_byok({
                "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
                "model": "model", "api_key": "test", "daily_token_limit": -1,
            })

    def test_gemini_native_adapter_keeps_key_out_of_url(self):
        config.configure_byok({
            "label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": "gemini-test", "api_key": "secret-gemini-key", "kind": "gemini",
        })
        response = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
        with patch("nexus.router._post_json", return_value=response) as post:
            message, usage = router._call_gemini(
                router.provider_configs()["byok"],
                [{"role": "user", "content": "hello"}],
                "gemini-test", None, 0.2,
            )
        self.assertEqual(message["content"], "ok")
        self.assertNotIn("secret-gemini-key", post.call_args.args[0])
        self.assertEqual(post.call_args.args[2]["x-goog-api-key"], "secret-gemini-key")

    def test_anthropic_native_adapter_uses_native_auth_header(self):
        config.configure_byok({
            "label": "Claude", "base_url": "https://api.anthropic.com/v1",
            "model": "claude-test", "api_key": "secret-claude-key", "kind": "anthropic",
        })
        response = {"content": [{"type": "text", "text": "hello"}]}
        with patch("nexus.router._post_json", return_value=response) as post:
            message, usage = router._call_anthropic(
                router.provider_configs()["byok"],
                [{"role": "user", "content": "hello"}],
                "claude-test", None, 0.2,
            )
        self.assertEqual(message["content"], "hello")
        self.assertEqual(post.call_args.args[2]["x-api-key"], "secret-claude-key")
        self.assertEqual(post.call_args.args[0], "https://api.anthropic.com/v1/messages")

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
