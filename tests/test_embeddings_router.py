import unittest
from unittest.mock import patch

from nexus import router


class RouterEmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "openai": {
                "kind": "openai_compat", "base_url": "https://api.example.test/v1",
                "api_key": "test-key", "has_key": True, "requires_key": True,
            },
            "gemini": {
                "kind": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
                "api_key": "test-key", "has_key": True, "requires_key": True,
            },
            "claude": {
                "kind": "anthropic", "base_url": "https://api.anthropic.com/v1",
                "api_key": "test-key", "has_key": True, "requires_key": True,
            },
        }

    def test_openai_compatible_embeddings_are_sorted_and_usage_recorded(self):
        response = {"data": [
            {"index": 1, "embedding": [0.0, 1.0] * 4},
            {"index": 0, "embedding": [1.0, 0.0] * 4},
        ], "usage": {"total_tokens": 19}}
        with patch.object(router, "provider_configs", return_value=self.cfg), \
             patch.object(router, "get_active_provider", return_value=("openai", [])), \
             patch.object(router, "assert_usage_allowed") as allowed, \
             patch.object(router, "_post_json", return_value=response) as post, \
             patch.object(router, "record_usage") as record:
            result = router.embed_texts(["first", "second"], "text-embedding-test")
        self.assertEqual(result["vectors"][0], [1.0, 0.0] * 4)
        self.assertEqual(result["vectors"][1], [0.0, 1.0] * 4)
        self.assertEqual(post.call_args.args[0], "https://api.example.test/v1/embeddings")
        self.assertEqual(post.call_args.args[1]["input"], ["first", "second"])
        allowed.assert_called_once_with("openai")
        self.assertEqual(record.call_args.args[:5], ("openai", "text-embedding-test", 19, 0, 19))

    def test_gemini_uses_header_auth_and_batch_embedding_endpoint(self):
        response = {"embeddings": [{"values": [0.1] * 8}]}
        with patch.object(router, "provider_configs", return_value=self.cfg), \
             patch.object(router, "get_active_provider", return_value=("gemini", [])), \
             patch.object(router, "assert_usage_allowed"), \
             patch.object(router, "_post_json", return_value=response) as post, \
             patch.object(router, "record_usage"):
            result = router.embed_texts(["hello"], "gemini-embedding-001", task_type="RETRIEVAL_QUERY")
        self.assertEqual(result["dimensions"], 8)
        self.assertEqual(post.call_args.args[0],
                         "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents")
        self.assertEqual(post.call_args.args[2], {"x-goog-api-key": "test-key"})
        self.assertEqual(post.call_args.args[1]["requests"][0]["taskType"], "RETRIEVAL_QUERY")

    def test_anthropic_embedding_is_rejected_without_network_call(self):
        with patch.object(router, "provider_configs", return_value=self.cfg), \
             patch.object(router, "get_active_provider", return_value=("claude", [])), \
             patch.object(router, "_post_json") as post:
            with self.assertRaisesRegex(router.RouterError, "does not provide"):
                router.embed_texts(["hello"], "embedding-model")
        post.assert_not_called()

    def test_malformed_embedding_response_is_rejected(self):
        response = {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
        with patch.object(router, "provider_configs", return_value=self.cfg), \
             patch.object(router, "get_active_provider", return_value=("openai", [])), \
             patch.object(router, "assert_usage_allowed"), \
             patch.object(router, "_post_json", return_value=response), \
             patch.object(router, "record_usage"):
            with self.assertRaisesRegex(router.RouterError, "invalid vector"):
                router.embed_texts(["hello"], "embedding-model")


if __name__ == "__main__":
    unittest.main()
