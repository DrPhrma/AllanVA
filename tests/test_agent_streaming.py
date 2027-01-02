import unittest
from unittest.mock import Mock

from allanva.agent import Agent


class StreamingAgentTests(unittest.TestCase):
    def test_agent_passes_stream_callback_to_stream_capable_client(self):
        received = []

        class Client:
            supports_streaming = True

            def complete_message(self, messages, tools=None, on_delta=None):
                self.asserted_messages = messages
                self.asserted_tools = tools
                self.asserted_callback = on_delta
                on_delta("live ")
                on_delta("answer")
                return {"role": "assistant", "content": "live answer"}

        agent = Agent.__new__(Agent)
        agent.client = Client()
        agent.memory = Mock()
        agent.tools = Mock()
        agent.tools.definitions = []
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "hello"},
        ]
        answer = agent._run_messages(
            messages, "stream-test-run", on_delta=received.append,
        )
        self.assertEqual(answer, "live answer")
        self.assertEqual(received, ["live ", "answer"])
        self.assertIs(agent.client.asserted_callback.__self__, received.append.__self__
                      if hasattr(received.append, "__self__") else None)
        agent.memory.add.assert_called_once_with("assistant", "live answer")
        agent.memory.save_agent_run.assert_called()

    def test_non_streaming_client_keeps_complete_message_path(self):
        class Client:
            supports_streaming = False

            def __init__(self):
                self.called_with_callback = False

            def complete_message(self, messages, tools=None, **kwargs):
                self.called_with_callback = "on_delta" in kwargs
                return {"role": "assistant", "content": "complete answer"}

        agent = Agent.__new__(Agent)
        agent.client = Client()
        agent.memory = Mock()
        agent.tools = Mock()
        agent.tools.definitions = []
        answer = agent._run_messages(
            [{"role": "system", "content": "s"},
             {"role": "user", "content": "hi"}],
            "non-stream-test-run", on_delta=lambda chunk: None,
        )
        self.assertEqual(answer, "complete answer")
        self.assertFalse(agent.client.called_with_callback)


if __name__ == "__main__":
    unittest.main()
