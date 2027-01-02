import unittest
from unittest.mock import patch

import httpx

from allanva.provider import NativeBYOK, OpenAICompatible, ProviderError


def provider():
    return OpenAICompatible({
        "base_url": "https://api.example.test/v1",
        "model": "test-model",
        "api_key": "not-a-real-key",
    })


class ProviderRetryTests(unittest.TestCase):
    def test_retries_rate_limit_then_returns_message(self):
        url = "https://api.example.test/v1/chat/completions"
        responses = [
            httpx.Response(429, headers={"Retry-After": "0"},
                           request=httpx.Request("POST", url)),
            httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
                           request=httpx.Request("POST", url)),
        ]
        with patch("allanva.provider.httpx.post", side_effect=responses) as post, \
             patch("allanva.provider.time.sleep") as sleep:
            result = provider().complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "ok")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.0)

    def test_native_provider_client_uses_selected_nexus_profile(self):
        client = NativeBYOK({
            "kind": "anthropic", "model": "claude-test",
            "api_key": "not-a-real-key",
        })
        with patch("nexus.config.get_active_byok_name", return_value="claude"), \
             patch("nexus.router.route_chat", return_value={
                 "ok": True, "message": {"role": "assistant", "content": "native"}
             }) as route:
            result = client.complete_message([{"role": "user", "content": "hi"}], tools=[])
        self.assertEqual(result["content"], "native")
        self.assertEqual(route.call_args.kwargs["provider"], "claude")
        self.assertFalse(route.call_args.kwargs["allow_fallback"])

    def test_daily_token_cap_blocks_compatible_request_before_network_call(self):
        from nexus.router import RouterError
        client = provider()
        with patch("nexus.config.get_active_byok_name", return_value="groq"), \
             patch("nexus.router.assert_usage_allowed",
                   side_effect=RouterError("Daily token limit reached for profile 'groq'")), \
             patch("allanva.provider.httpx.post") as post:
            with self.assertRaisesRegex(ProviderError, "Daily token limit reached"):
                client.complete_message([{"role": "user", "content": "hi"}])
        post.assert_not_called()

    def test_records_token_usage_after_successful_compatible_call(self):
        url = "https://api.example.test/v1/chat/completions"
        response = httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", return_value=response):
            with patch("nexus.router.record_usage") as record:
                provider().complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(record.call_args.args[:5], ("byok", "test-model", 12, 8, 20))
        self.assertTrue(record.call_args.args[6])

    def test_auth_failure_is_not_retried(self):
        url = "https://api.example.test/v1/chat/completions"
        response = httpx.Response(401, request=httpx.Request("POST", url))
        with patch("allanva.provider.httpx.post", return_value=response) as post:
            with self.assertRaisesRegex(ProviderError, "rejected authentication"):
                provider().complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(post.call_count, 1)

    def test_retries_without_temperature_for_reasoning_model(self):
        url = "https://api.example.test/v1/chat/completions"
        rejected = httpx.Response(
            400, json={"error": {"message": "Unsupported parameter: temperature"}},
            request=httpx.Request("POST", url),
        )
        accepted = httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "reasoned"}}]},
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", side_effect=[rejected, accepted]) as post:
            result = provider().complete_message([{"role": "user", "content": "solve"}])
        self.assertEqual(result["content"], "reasoned")
        self.assertIn("temperature", post.call_args_list[0].kwargs["json"])
        self.assertNotIn("temperature", post.call_args_list[1].kwargs["json"])

    def test_retries_without_strict_schema_when_gateway_rejects_it(self):
        url = "https://api.example.test/v1/chat/completions"
        rejected = httpx.Response(
            400, json={"error": {"message": "Strict JSON schema is not supported"}},
            request=httpx.Request("POST", url),
        )
        accepted = httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
            request=httpx.Request("POST", url),
        )
        tools = [{"type": "function", "function": {
            "name": "example", "strict": True,
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        }}]
        with patch("allanva.provider.httpx.post", side_effect=[rejected, accepted]) as post:
            result = provider().complete_message([{"role": "user", "content": "run"}], tools=tools)
        self.assertEqual(result["content"], "ok")
        self.assertIn("strict", post.call_args_list[0].kwargs["json"]["tools"][0]["function"])
        self.assertNotIn("strict", post.call_args_list[1].kwargs["json"]["tools"][0]["function"])

    def test_unsupported_tool_calling_is_reported_not_silently_downgraded(self):
        url = "https://api.example.test/v1/chat/completions"
        rejected = httpx.Response(
            400, json={"error": {"message": "Tools are not supported"}},
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", return_value=rejected) as post:
            with self.assertRaisesRegex(ProviderError, "Tools are not supported"):
                provider().complete_message([{"role": "user", "content": "run"}],
                    tools=[{"type": "function", "function": {"name": "x"}}])
        self.assertEqual(post.call_count, 1)

    def test_http_413_returns_specific_payload_limit_error_without_retry(self):
        url = "https://api.example.test/v1/chat/completions"
        response = httpx.Response(
            413, json={"error": {"message": "Request body too large"}},
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", return_value=response) as post:
            with self.assertRaisesRegex(ProviderError, "payload is too large.*HTTP 413"):
                provider().complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(post.call_count, 1)
    def test_remote_http_endpoint_is_rejected(self):
        with self.assertRaisesRegex(ProviderError, "HTTPS"):
            OpenAICompatible({
                "base_url": "http://api.example.test/v1",
                "model": "remote",
                "api_key": "test",
            })

    def test_local_loopback_provider_can_omit_api_key(self):
        client = OpenAICompatible({
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "llama3.2:3b",
            "api_key": "",
        })
        self.assertTrue(client.loopback)
        url = "http://127.0.0.1:11434/v1/chat/completions"
        response = httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "local"}}]},
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", return_value=response) as post:
            result = client.complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "local")
        self.assertNotIn("Authorization", post.call_args.kwargs["headers"])


    def test_estimates_usage_when_non_streaming_provider_omits_metadata(self):
        url = "https://api.example.test/v1/chat/completions"
        response = httpx.Response(
            200,
            json={"choices": [{"message": {
                "role": "assistant",
                "content": "A useful response with enough text to estimate.",
            }}]},
            request=httpx.Request("POST", url),
        )
        with patch("allanva.provider.httpx.post", return_value=response):
            with patch("nexus.router.record_usage") as record:
                provider().complete_message([
                    {"role": "user", "content": "Please explain how this works."}
                ])
        self.assertGreater(record.call_args.args[2], 0)
        self.assertGreater(record.call_args.args[3], 0)
        self.assertEqual(
            record.call_args.args[4],
            record.call_args.args[2] + record.call_args.args[3],
        )

if __name__ == "__main__":
    unittest.main()
