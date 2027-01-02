import json
import unittest
from unittest.mock import patch

from nexus import router
from allanva.provider import NativeBYOK


class NativeProviderStreamingTests(unittest.TestCase):
    def _run(self, provider_name, kind, events, messages=None, tools=None):
        cfg = {
            "kind": kind,
            "base_url": "https://provider.example.test/v1",
            "api_key": "test-secret",
            "model": "test-model",
            "requires_key": True,
            "has_key": True,
        }
        deltas = []
        with patch("nexus.router.provider_configs", return_value={provider_name: cfg}), \
             patch("nexus.router.get_active_provider", return_value=(provider_name, [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router._stream_json_events", return_value=iter(events)) as stream, \
             patch("nexus.router.record_usage") as usage:
            message = router.stream_chat(
                messages or [{"role": "user", "content": "hello"}],
                provider=provider_name, tools=tools, on_delta=deltas.append,
            )
        self.assertEqual(usage.call_args.args[0:2], (provider_name, "test-model"))
        self.assertTrue(usage.call_args.args[6])
        return message, deltas, stream

    def test_anthropic_stream_preserves_text_and_tool_use(self):
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 12}}},
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "Checking "}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "now."}},
            {"type": "content_block_start", "index": 1,
             "content_block": {"type": "tool_use", "id": "tool_1",
                               "name": "search_web", "input": {}}},
            {"type": "content_block_delta", "index": 1,
             "delta": {"type": "input_json_delta",
                       "partial_json": "{\"query\":\"weather\"}"}},
            {"type": "message_delta", "usage": {"output_tokens": 7}},
            {"type": "message_stop"},
        ]
        messages = [
            {"role": "system", "content": "Be accurate."},
            {"role": "user", "content": "Check weather."},
        ]
        tools = [{"type": "function", "function": {
            "name": "search_web", "parameters": {"type": "object"},
        }}]
        message, deltas, _ = self._run(
            "claude", "anthropic", events, messages=messages, tools=tools,
        )
        self.assertEqual(message["content"], "Checking now.")
        self.assertEqual(deltas, ["Checking ", "now."])
        call = message["tool_calls"][0]
        self.assertEqual(call["id"], "tool_1")
        self.assertEqual(call["function"]["name"], "search_web")
        self.assertEqual(json.loads(call["function"]["arguments"]), {"query": "weather"})

    def test_gemini_stream_preserves_text_and_function_call(self):
        events = [
            {"candidates": [{"content": {"parts": [{"text": "I found "} ]}}]},
            {"candidates": [{"content": {"parts": [
                {"text": "a result"},
                {"functionCall": {"name": "search_web",
                                  "args": {"query": "latest"} }},
            ]}, "finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 8}},
        ]
        message, deltas, _ = self._run("gemini", "gemini", events)
        self.assertEqual(message["content"], "I found a result")
        self.assertEqual(deltas, ["I found ", "a result"])
        call = message["tool_calls"][0]
        self.assertEqual(call["function"]["name"], "search_web")
        self.assertEqual(json.loads(call["function"]["arguments"]), {"query": "latest"})

    def test_native_stream_estimates_usage_when_metadata_is_missing(self):
        cfg = {
            "kind": "anthropic", "base_url": "https://provider.example.test/v1",
            "api_key": "test-secret", "model": "test-model",
            "requires_key": True, "has_key": True,
        }
        events = [
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": "A native streamed response."}},
            {"type": "message_stop"},
        ]
        with patch("nexus.router.provider_configs", return_value={"claude": cfg}), \
             patch("nexus.router.get_active_provider", return_value=("claude", [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router._stream_json_events", return_value=iter(events)), \
             patch("nexus.router.record_usage") as usage:
            message = router.stream_chat(
                [{"role": "user", "content": "Explain streaming."}],
                provider="claude", on_delta=lambda chunk: None,
            )
        self.assertEqual(message["content"], "A native streamed response.")
        self.assertGreater(usage.call_args.args[2], 0)
        self.assertGreater(usage.call_args.args[3], 0)
        self.assertEqual(
            usage.call_args.args[4],
            usage.call_args.args[2] + usage.call_args.args[3],
        )

    def test_anthropic_stream_without_message_stop_is_rejected(self):
        cfg = {
            "kind": "anthropic", "base_url": "https://provider.example.test/v1",
            "api_key": "test-secret", "model": "test-model",
            "requires_key": True, "has_key": True,
        }
        with patch("nexus.router.provider_configs", return_value={"claude": cfg}), \
             patch("nexus.router.get_active_provider", return_value=("claude", [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router._stream_json_events", return_value=iter([
                 {"type": "content_block_delta", "index": 0,
                  "delta": {"type": "text_delta", "text": "partial"}},
             ])), \
             patch("nexus.router.record_usage") as usage:
            with self.assertRaisesRegex(router.RouterError, "completion marker"):
                router.stream_chat(
                    [{"role": "user", "content": "hi"}],
                    provider="claude", on_delta=lambda chunk: None,
                )
        self.assertFalse(usage.call_args.args[6])
        self.assertNotIn("test-secret", usage.call_args.args[7])

    def test_anthropic_incomplete_tool_json_is_rejected(self):
        events = [
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "tool_use", "id": "tool_1",
                               "name": "search_web", "input": {}}},
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "input_json_delta", "partial_json": "{\"query\":"}},
            {"type": "message_stop"},
        ]
        cfg = {
            "kind": "anthropic", "base_url": "https://provider.example.test/v1",
            "api_key": "test-secret", "model": "test-model",
            "requires_key": True, "has_key": True,
        }
        with patch("nexus.router.provider_configs", return_value={"claude": cfg}), \
             patch("nexus.router.get_active_provider", return_value=("claude", [])), \
             patch("nexus.router.assert_usage_allowed"), \
             patch("nexus.router._stream_json_events", return_value=iter(events)), \
             patch("nexus.router.record_usage"):
            with self.assertRaisesRegex(router.RouterError, "incomplete tool-call arguments"):
                router.stream_chat(
                    [{"role": "user", "content": "search"}],
                    provider="claude", tools=[{"type": "function", "function": {
                        "name": "search_web", "parameters": {"type": "object"},
                    }}],
                    on_delta=lambda chunk: None,
                )

    def test_native_byok_uses_streaming_router_when_callback_supplied(self):
        client = NativeBYOK({
            "kind": "anthropic", "model": "claude-test",
            "api_key": "test-secret",
        })
        expected = {"role": "assistant", "content": "streamed"}
        callback = lambda chunk: None
        with patch("nexus.config.get_active_byok_name", return_value="claude"), \
             patch("nexus.router.stream_chat", return_value=expected) as stream:
            result = client.complete_message(
                [{"role": "user", "content": "hi"}],
                tools=[], on_delta=callback,
            )
        self.assertEqual(result, expected)
        self.assertEqual(stream.call_args.kwargs["provider"], "claude")
        self.assertIs(stream.call_args.kwargs["on_delta"], callback)


if __name__ == "__main__":
    unittest.main()
