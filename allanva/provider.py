"""OpenAI-compatible BYOK provider client."""
from __future__ import annotations
import httpx

class ProviderError(RuntimeError):
    pass

class OpenAICompatible:
    def __init__(self, config: dict):
        self.base_url = config["base_url"].rstrip("/")
        self.model = config["model"]
        self.api_key = config["api_key"]

    def complete_message(self, messages: list[dict], temperature: float = 0.4,
                         tools: list[dict] | None = None) -> dict:
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        try:
            response = httpx.post(
                self.base_url + "/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=payload, timeout=httpx.Timeout(90.0, connect=15.0),
                follow_redirects=False,
            )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            if not isinstance(message, dict):
                raise ValueError("Invalid assistant message")
            return message
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Provider returned HTTP {exc.response.status_code}. Check provider settings, model access and quota."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Provider network request failed: {type(exc).__name__}.") from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Provider returned an unsupported or malformed response.") from exc

    def complete(self, messages: list[dict], temperature: float = 0.4) -> str:
        content = self.complete_message(messages, temperature=temperature).get("content")
        if not isinstance(content, str):
            raise ProviderError("Provider response did not contain text.")
        return content
