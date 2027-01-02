import json
import unittest
from unittest.mock import patch

import httpx

from allanva.provider import OpenAICompatible, ProviderError


class FakeStreamingResponse:
    def __init__(self, events, status_code=200, headers=None, failure=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.events = events
        self.failure = failure

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://api.example.test/v1/chat/completions")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("request failed", request=request, response=response)

    def iter_lines(self):
        for event in self.events:
            yield "data: " + json.dumps(event)
        if self.failure:
            raise self.failure
        yield "data: [DONE]"


def client():
    return OpenAICompatible({
        "base_url": "https://api.example.test/v1",
        "model": "test-model",
        "api_key": "not-a-real-key",
    })


class StreamingProviderTests(unittest.TestCase):
    def test_streams_text_deltas_and_returns_complete_message(self):
        response = FakeStreamingResponse([
            {"choices": [{"delta": {"role": "assistant", "content": "Hello "}}]},
            {"choices": [{"delta": {"content": "world"}}],
             "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
        ])
        received = []
        instance = client()
        with patch("allanva.provider.httpx.stream", return_value=response) as stream, \
             patch.object(instance, "_record_usage") as usage:
            message = instance.complete_message(
                [{"role": "user", "content": "hi"}],
                on_delta=received.append,
            )
        self.assertEqual(received, ["Hello ", "world"])
        self.assertEqual(message["content"], "Hello world")
        self.assertEqual(message["role"], "assistant")
        self.assertEqual(usage.call_count, 1)
        self.assertTrue(stream.call_args.kwargs["follow_redirects"] is False)
        self.assertEqual(stream.call_args.kwargs["json"]["stream"], True)

    def test_streams_and_reassembles_fragmented_tool_calls(self):
        response = FakeStreamingResponse([
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "call_1", "type": "function",
                "function": {"name": "run_", "arguments": "{\"path\":"},
            }]}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0, "function": {"name": "workspace_check",
                                         "arguments": "\"src\"}"},
            }]}}]},
        ])
        received = []
        instance = client()
        with patch("allanva.provider.httpx.stream", return_value=response), \
             patch.object(instance, "_record_usage"):
            message = instance.complete_message(
                [{"role": "user", "content": "check"}],
                tools=[{"type": "function", "function": {"name": "run_workspace_check"}}],
                on_delta=received.append,
            )
        self.assertEqual(received, [])
        self.assertEqual(message["tool_calls"][0]["id"], "call_1")
        self.assertEqual(message["tool_calls"][0]["function"]["name"], "run_workspace_check")
        self.assertEqual(
            json.loads(message["tool_calls"][0]["function"]["arguments"]),
            {"path": "src"},
        )

    def test_partial_stream_failure_is_not_retried_or_duplicated(self):
        response = FakeStreamingResponse(
            [{"choices": [{"delta": {"content": "partial"}}]}],
            failure=httpx.ReadError("connection dropped"),
        )
        received = []
        instance = client()
        with patch("allanva.provider.httpx.stream", return_value=response) as stream, \
             patch.object(instance, "_record_usage"):
            with self.assertRaisesRegex(ProviderError, "partial output"):
                instance.complete_message(
                    [{"role": "user", "content": "hi"}],
                    on_delta=received.append,
                )
        self.assertEqual(received, ["partial"])
        self.assertEqual(stream.call_count, 1)

    def test_stream_estimates_token_usage_when_provider_omits_metadata(self):
        response = FakeStreamingResponse([
            {"choices": [{"delta": {"content": "A streamed answer."}}]},
        ])
        instance = client()
        with patch("allanva.provider.httpx.stream", return_value=response), \
             patch.object(instance, "_record_usage") as usage:
            message = instance.complete_message(
                [{"role": "user", "content": "Explain the test."}],
                on_delta=lambda chunk: None,
            )
        self.assertEqual(message["content"], "A streamed answer.")
        recorded = usage.call_args.args[0]
        self.assertGreater(recorded["prompt_tokens"], 0)
        self.assertGreater(recorded["completion_tokens"], 0)
        self.assertEqual(
            recorded["total_tokens"],
            recorded["prompt_tokens"] + recorded["completion_tokens"],
        )

    def test_empty_stream_is_reported(self):
        response = FakeStreamingResponse([])
        instance = client()
        with patch("allanva.provider.httpx.stream", return_value=response), \
             patch.object(instance, "_record_usage"):
            with self.assertRaisesRegex(ProviderError, "without text or tool calls"):
                instance.complete_message(
                    [{"role": "user", "content": "hi"}],
                    on_delta=lambda chunk: None,
                )


if __name__ == "__main__":
    unittest.main()
