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

    def complete(self, messages: list[dict], temperature: float = 0.4) -> str:
        url = self.base_url + "/chat/completions"
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={"model": self.model, "messages": messages, "temperature": temperature},
                timeout=httpx.Timeout(90.0, connect=15.0),
                follow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
            return payload["choices"][0]["message"]["content"]
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            detail = exc.response.text[:500]
            raise ProviderError(f"Provider returned HTTP {status}: {detail}") from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            raise ProviderError(f"Provider request failed: {exc}") from exc
