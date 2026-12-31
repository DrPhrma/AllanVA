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


if __name__ == "__main__":
    unittest.main()
