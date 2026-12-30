"""Conversation, planning and tool orchestration."""
from .provider import OpenAICompatible

SYSTEM = """You are AllanVA, a capable, honest personal AI assistant running locally in Termux.
You are BYOK: use only the provider credentials configured by the user. Never claim a tool ran
unless it actually ran. Be clear about uncertainty and Android/Termux limitations.
Think through complex tasks, make a concise plan when useful, and execute only tools explicitly
available in this runtime. Ask before destructive actions, external side effects, or commands
that change the device. Never expose credentials. Keep user data local unless the user asks
for an external service such as the configured AI provider or Tavily search."""

class Agent:
    def __init__(self, provider_config: dict, memory):
        self.client = OpenAICompatible(provider_config)
        self.memory = memory

    def ask(self, text: str) -> str:
        self.memory.add("user", text)
        messages = [{"role":"system","content":SYSTEM}] + self.memory.recent(16)
        answer = self.client.complete(messages)
        self.memory.add("assistant", answer)
        return answer

    def plan(self, task: str) -> str:
        prompt = ("Break this task into a practical, ordered plan. Identify permissions, risks, "
                  "dependencies and verification. Do not claim execution. Task:\n" + task)
        return self.client.complete([{"role":"system","content":SYSTEM},
                                      {"role":"user","content":prompt}], temperature=0.2)
