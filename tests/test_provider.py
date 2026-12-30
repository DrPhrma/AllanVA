import unittest
from unittest.mock import patch

import httpx

from allanva.provider import OpenAICompatible, ProviderError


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

    def test_auth_failure_is_not_retried(self):
        url = "https://api.example.test/v1/chat/completions"
        response = httpx.Response(401, request=httpx.Request("POST", url))
        with patch("allanva.provider.httpx.post", return_value=response) as post:
            with self.assertRaisesRegex(ProviderError, "rejected authentication"):
                provider().complete_message([{"role": "user", "content": "hi"}])
        self.assertEqual(post.call_count, 1)

    def test_http_endpoint_is_rejected(self):
        with self.assertRaisesRegex(ProviderError, "HTTPS"):
            OpenAICompatible({
                "base_url": "http://localhost:11434/v1",
                "model": "local",
                "api_key": "test",
            })


if __name__ == "__main__":
    unittest.main()
