import unittest
from unittest.mock import patch
import httpx
from allanva.cli import valid_base_url, discover_models, recommended_model, validate_provider_profile, ProviderSetupError

class URLValidationTests(unittest.TestCase):
    def test_accepts_https_endpoint(self):
        self.assertTrue(valid_base_url("https://api.example.com/v1"))

    def test_rejects_remote_http_but_allows_local_loopback(self):
        self.assertFalse(valid_base_url("http://api.example.com/v1"))
        self.assertTrue(valid_base_url("http://127.0.0.1:11434/v1"))
        self.assertTrue(valid_base_url("http://localhost:11434/v1"))
        self.assertFalse(valid_base_url("http://127.0.0.1.evil.test/v1"))

    def test_rejects_embedded_credentials(self):
        self.assertFalse(valid_base_url("https://user:pass@example.com/v1"))

    def test_rejects_missing_host(self):
        self.assertFalse(valid_base_url("https:///v1"))


    def test_recommends_general_reasoning_model_over_embeddings(self):
        models = ["text-embedding-3-large", "gpt-4.1-mini", "gpt-4.1", "whisper-1"]
        self.assertEqual(recommended_model(models), "gpt-4.1")

    def test_model_discovery_uses_hidden_bearer_key_and_returns_ids(self):
        response = httpx.Response(
            200, json={"data": [{"id": "model-z"}, {"id": "model-a"}, {"name": "ignored"}]},
            request=httpx.Request("GET", "https://api.example.test/v1/models"),
        )
        with patch("allanva.cli.httpx.get", return_value=response) as request:
            self.assertEqual(
                discover_models("https://api.example.test/v1", "secret-test-key"),
                ["model-a", "model-z"],
            )
        self.assertEqual(
            request.call_args.kwargs["headers"]["Authorization"],
            "Bearer secret-test-key",
        )

    def test_model_discovery_handles_provider_not_supporting_model_list(self):
        response = httpx.Response(
            404, request=httpx.Request("GET", "https://api.example.test/v1/models")
        )
        with patch("allanva.cli.httpx.get", return_value=response):
            self.assertEqual(discover_models("https://api.example.test/v1", "key"), [])


    def test_validates_anthropic_native_key_and_selected_model(self):
        response = httpx.Response(
            200, json={"data": [{"id": "claude-test"}]},
            request=httpx.Request("GET", "https://api.anthropic.com/v1/models"),
        )
        profile = {
            "kind": "anthropic", "base_url": "https://api.anthropic.com/v1",
            "model": "claude-test", "api_key": "hidden-test-key",
        }
        with patch("allanva.cli.httpx.get", return_value=response) as request:
            result = validate_provider_profile(profile)
        self.assertTrue(result["ok"])
        self.assertTrue(result["model_verified"])
        self.assertEqual(request.call_args.kwargs["headers"]["x-api-key"], "hidden-test-key")
        self.assertNotIn("hidden-test-key", request.call_args.args[0])

    def test_validates_gemini_native_model_without_key_in_url(self):
        response = httpx.Response(
            200, json={"models": [{"name": "models/gemini-test"}]},
            request=httpx.Request("GET", "https://generativelanguage.googleapis.com/v1beta/models"),
        )
        profile = {
            "kind": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": "gemini-test", "api_key": "hidden-gemini-key",
        }
        with patch("allanva.cli.httpx.get", return_value=response) as request:
            result = validate_provider_profile(profile)
        self.assertTrue(result["ok"])
        self.assertEqual(request.call_args.kwargs["headers"]["x-goog-api-key"], "hidden-gemini-key")
        self.assertNotIn("hidden-gemini-key", request.call_args.args[0])

    def test_provider_validation_reports_unavailable_model(self):
        response = httpx.Response(
            200, json={"data": [{"id": "available-model"}]},
            request=httpx.Request("GET", "https://api.example.test/v1/models"),
        )
        profile = {
            "kind": "openai_compat", "base_url": "https://api.example.test/v1",
            "model": "missing-model", "api_key": "hidden-key",
        }
        with patch("allanva.cli.httpx.get", return_value=response):
            result = validate_provider_profile(profile)
        self.assertFalse(result["ok"])
        self.assertFalse(result["model_verified"])

    def test_model_discovery_rejects_invalid_api_key(self):
        response = httpx.Response(
            401, request=httpx.Request("GET", "https://api.example.test/v1/models")
        )
        with patch("allanva.cli.httpx.get", return_value=response):
            with self.assertRaisesRegex(ProviderSetupError, "rejected this API key"):
                discover_models("https://api.example.test/v1", "bad-key")

if __name__ == "__main__":
    unittest.main()
