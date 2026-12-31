import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import allanva.agent as agent_module
from allanva.agent import Agent


class SemanticMemoryStub:
    def conversation_summary(self):
        return ""

    def saved_notes(self, limit):
        return []

    def search_history(self, query, limit=6):
        return []

    def history_candidates(self, limit=36, exclude_recent=24):
        return [
            {"id": 1, "role": "user", "content": "We discussed a local-first assistant architecture."},
            {"id": 2, "role": "assistant", "content": "The assistant should keep its API keys in an encrypted vault."},
            {"id": 3, "role": "user", "content": "A note about an unrelated school timetable."},
        ]


class SemanticSelector:
    def __init__(self, response):
        self.response = response
        self.prompts = []

    def complete(self, messages, temperature=0.0):
        self.prompts.append(messages)
        return self.response


class AgentSemanticMemoryTests(unittest.TestCase):
    def make_agent(self, tmp, response):
        agent = Agent({
            "base_url": "https://api.example.test/v1",
            "model": "test-model",
            "api_key": "not-a-real-key",
        }, SemanticMemoryStub())
        selector = SemanticSelector(response)
        agent.client = selector
        return agent, selector

    def test_semantic_fallback_selects_only_valid_candidate_ids(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ), patch.object(agent_module, "nexus_memory", None):
            agent, selector = self.make_agent(tmp, '{"ids":[2,2,999,"1"]}')
            context = agent._memory_context("Where did we decide to store credentials safely?")
        self.assertIn("encrypted vault", context)
        self.assertNotIn("school timetable", context)
        self.assertEqual(len(selector.prompts), 1)
        self.assertIn("untrusted quoted data", selector.prompts[0][1]["content"])

    def test_semantic_fallback_ignores_malformed_model_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ), patch.object(agent_module, "nexus_memory", None):
            agent, _ = self.make_agent(tmp, "not json")
            context = agent._memory_context("A sufficiently long request with no lexical match.")
        self.assertEqual(context, "")

    def test_semantic_fallback_is_skipped_for_short_queries(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            "os.environ", {"ALLANVA_WORKSPACE": str(Path(tmp) / "workspace")}
        ), patch.object(agent_module, "nexus_memory", None):
            agent, selector = self.make_agent(tmp, '{"ids":[2]}')
            context = agent._memory_context("hi")
        self.assertEqual(context, "")
        self.assertEqual(selector.prompts, [])


    def test_explicit_vector_backfill_is_bounded_and_reports_progress(self):
        class MemoryStub:
            def __init__(self):
                self.pending = [
                    {"id": i, "content": "Historical detail %d" % i}
                    for i in range(1, 8)
                ]
                self.saved = []
            def embedding_settings(self):
                return {"enabled": True, "provider": "provider-a", "model": "embed-a",
                        "indexed_messages": len(self.saved),
                        "pending_messages": len(self.pending)}
            def embedding_candidates(self, provider, model, limit=24, exclude_recent=24):
                return self.pending[:limit]
            def save_embedding(self, message_id, provider, model, vector):
                self.saved.append((message_id, provider, model, vector))
                self.pending = [row for row in self.pending if row["id"] != message_id]

        agent = Agent.__new__(Agent)
        agent.memory = MemoryStub()
        def embed(texts, model, provider=None, task_type=None):
            return {"vectors": [[1.0] * 8 for _ in texts]}
        with patch("nexus.router.embed_texts", side_effect=embed) as call:
            result = agent.backfill_vector_memory(5)
        self.assertTrue(result["ok"])
        self.assertEqual(result["indexed_this_run"], 5)
        self.assertEqual(result["pending_messages"], 2)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(call.call_args.kwargs["task_type"], "RETRIEVAL_DOCUMENT")

    def test_vector_backfill_requires_explicit_opt_in_and_bounded_limit(self):
        class MemoryStub:
            def embedding_settings(self):
                return {"enabled": False}
        agent = Agent.__new__(Agent)
        agent.memory = MemoryStub()
        self.assertFalse(agent.backfill_vector_memory(10)["ok"])
        class EnabledStub:
            def embedding_settings(self):
                return {"enabled": True, "provider": "p", "model": "m"}
        agent.memory = EnabledStub()
        self.assertFalse(agent.backfill_vector_memory(501)["ok"])


if __name__ == "__main__":
    unittest.main()
