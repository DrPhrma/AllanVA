import json
import unittest
from unittest.mock import patch

from nexus import router


class FakeSSEResponse:
    def __init__(self, events):
        self.lines = []
        for event in events:
            self.lines.append(("data: " + json.dumps(event) + "\n\n").encode("utf-8"))
        self.lines.append(b"data: [DONE]\n\n")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        return iter(self.lines)


class ProviderStreamingTests(unittest.TestCase):
    def _stream(self, kind, events, provider="test-provider"):
        cfg = {
            "kind": kind,
            "base_url": "https://provider.example.test/v1",
            "api_key": "test-secret",
            "model": "test-model",
            "requires_key": True,
            "has_key": True,
        }
        with patch("nexus.router.provider_configs", return_value={provider: cfg}), \
             patch("nexus.router.get_active_provider", return_value=(provider, [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router.record_usage") as usage, \
             patch("nexus.router.urllib.request.urlopen",
                   return_value=FakeSSEResponse(events)) as open_url:
            chunks = list(router.stream_text("hello streaming world"))
        request = open_url.call_args.args[0]
        self.assertTrue(usage.call_args.args[6])
        self.assertEqual(usage.call_args.args[0:2], (provider, "test-model"))
        return "".join(chunks), request

    def test_openai_compatible_stream_yields_live_deltas(self):
        text, request = self._stream("openai_compat", [
            {"choices": [{"delta": {"content": "Hello "}}]},
            {"choices": [{"delta": {"content": "world"}}]},
        ])
        self.assertEqual(text, "Hello world")
        self.assertTrue(json.loads(request.data)["stream"])
        self.assertTrue(request.full_url.endswith("/chat/completions"))

    def test_anthropic_stream_yields_text_delta_events(self):
        text, request = self._stream("anthropic", [
            {"type": "message_start", "message": {"usage": {"input_tokens": 7}}},
            {"type": "content_block_delta",
             "delta": {"type": "text_delta", "text": "Claude "}},
            {"type": "content_block_delta",
             "delta": {"type": "text_delta", "text": "stream"}},
            {"type": "message_delta", "usage": {"output_tokens": 4}},
        ], provider="claude")
        self.assertEqual(text, "Claude stream")
        self.assertTrue(json.loads(request.data)["stream"])
        self.assertTrue(request.full_url.endswith("/messages"))

    def test_gemini_stream_yields_candidate_text(self):
        text, request = self._stream("gemini", [
            {"candidates": [{"content": {"parts": [{"text": "Gemini "}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "stream"}]}}],
             "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 2}},
        ], provider="gemini")
        self.assertEqual(text, "Gemini stream")
        self.assertIn(":streamGenerateContent?alt=sse", request.full_url)
        self.assertNotIn("test-secret", request.full_url)

    def test_streaming_rejects_empty_prompt_before_network_call(self):
        cfg = {"kind": "openai_compat", "base_url": "https://provider.example.test/v1",
               "api_key": "test-secret", "model": "test-model",
               "requires_key": True, "has_key": True}
        with patch("nexus.router.provider_configs", return_value={"p": cfg}), \
             patch("nexus.router.get_active_provider", return_value=("p", [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router.urllib.request.urlopen") as open_url:
            with self.assertRaisesRegex(router.RouterError, "cannot be empty"):
                list(router.stream_text("  "))
        open_url.assert_not_called()

    def test_streaming_does_not_silently_switch_unsupported_provider(self):
        cfg = {"kind": "unsupported", "base_url": "https://provider.example.test/v1",
               "api_key": "test-secret", "model": "test-model",
               "requires_key": True, "has_key": True}
        with patch("nexus.router.provider_configs", return_value={"p": cfg}), \
             patch("nexus.router.get_active_provider", return_value=("p", [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router.urllib.request.urlopen") as open_url:
            with self.assertRaisesRegex(router.RouterError, "not supported"):
                list(router.stream_text("hello"))
        open_url.assert_not_called()


if __name__ == "__main__":
    unittest.main()
