"""OpenAI-compatible BYOK provider client with bounded transient retries."""
from __future__ import annotations

import time
import httpx


class ProviderError(RuntimeError):
    pass


class OpenAICompatible:
    RETRYABLE_STATUS = {429, 500, 502, 503, 504}
    MAX_ATTEMPTS = 3
    MAX_RETRY_WAIT = 5.0

    def __init__(self, config: dict):
        self.base_url = str(config["base_url"]).rstrip("/")
        self.model = str(config["model"])
        self.api_key = str(config["api_key"])
        if not self.base_url.startswith("https://"):
            raise ProviderError("Provider endpoint must use HTTPS.")
        if not self.model or not self.api_key:
            raise ProviderError("Provider model and API key are required.")

    @classmethod
    def _retry_delay(cls, response, attempt: int) -> float:
        raw = response.headers.get("Retry-After", "")
        try:
            return max(0.0, min(float(raw), cls.MAX_RETRY_WAIT))
        except (TypeError, ValueError):
            return min(float(2 ** attempt), cls.MAX_RETRY_WAIT)

    def complete_message(self, messages: list[dict], temperature: float = 0.4,
                         tools: list[dict] | None = None) -> dict:
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        for attempt in range(self.MAX_ATTEMPTS):
            try:
                response = httpx.post(
                    self.base_url + "/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=httpx.Timeout(90.0, connect=15.0),
                    follow_redirects=False,
                )
                if response.status_code in self.RETRYABLE_STATUS and attempt < self.MAX_ATTEMPTS - 1:
                    time.sleep(self._retry_delay(response, attempt))
                    continue
                response.raise_for_status()
                message = response.json()["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise ValueError("Invalid assistant message")
                return message
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (401, 403):
                    raise ProviderError(
                        f"Provider rejected authentication (HTTP {status}). Check the key and account access."
                    ) from exc
                if status == 429:
                    raise ProviderError(
                        "Provider rate limit remained active after bounded retries. Wait before trying again."
                    ) from exc
                raise ProviderError(
                    f"Provider returned HTTP {status}. Check provider settings, model access and quota."
                ) from exc
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt < self.MAX_ATTEMPTS - 1:
                    time.sleep(min(float(2 ** attempt), self.MAX_RETRY_WAIT))
                    continue
                raise ProviderError(
                    f"Provider network request failed after {self.MAX_ATTEMPTS} attempts: {type(exc).__name__}."
                ) from exc
            except httpx.HTTPError as exc:
                raise ProviderError(f"Provider request failed: {type(exc).__name__}.") from exc
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise ProviderError("Provider returned an unsupported or malformed response.") from exc

        raise ProviderError("Provider request stopped without a response.")

    def complete(self, messages: list[dict], temperature: float = 0.4) -> str:
        content = self.complete_message(messages, temperature=temperature).get("content")
        if not isinstance(content, str):
            raise ProviderError("Provider response did not contain text.")
        return content
