"""OpenAI-compatible BYOK provider client with bounded transient retries."""
from __future__ import annotations

import copy
import ipaddress
import json
import time
from urllib.parse import urlparse
import httpx


class ProviderError(RuntimeError):
    pass


class OpenAICompatible:
    supports_streaming = True
    RETRYABLE_STATUS = {429, 500, 502, 503, 504}
    MAX_ATTEMPTS = 3
    MAX_RETRY_WAIT = 5.0

    def __init__(self, config: dict):
        self.base_url = str(config["base_url"]).rstrip("/")
        self.model = str(config["model"])
        self.api_key = str(config["api_key"])
        parsed = urlparse(self.base_url)
        host = (parsed.hostname or "").lower()
        try:
            loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if parsed.username or parsed.password or not (
            parsed.scheme == "https" or (parsed.scheme == "http" and loopback)
        ):
            raise ProviderError("Provider endpoint must use HTTPS; HTTP is allowed only for localhost/loopback providers.")
        if not self.model:
            raise ProviderError("Provider model is required.")
        if not self.api_key and not loopback:
            raise ProviderError("A provider API key is required for remote endpoints.")
        self.loopback = loopback

    @classmethod
    def _retry_delay(cls, response, attempt: int) -> float:
        raw = response.headers.get("Retry-After", "")
        try:
            return max(0.0, min(float(raw), cls.MAX_RETRY_WAIT))
        except (TypeError, ValueError):
            return min(float(2 ** attempt), cls.MAX_RETRY_WAIT)

    @staticmethod
    def _error_detail(response) -> str:
        try:
            data = response.json()
            error = data.get("error", data) if isinstance(data, dict) else data
            if isinstance(error, dict):
                return str(error.get("message") or error.get("detail") or error)[:1000]
            return str(error)[:1000]
        except Exception:
            return response.text[:1000]

    @staticmethod
    def _remove_strict_schema(payload: dict) -> None:
        for tool in payload.get("tools", []):
            function = tool.get("function")
            if isinstance(function, dict):
                function.pop("strict", None)

    def _apply_compatibility_fallback(self, payload: dict, detail: str) -> str | None:
        """Drop only optional OpenAI-compat parameters explicitly rejected by the endpoint."""
        message = detail.lower()
        if "temperature" in payload and (
            "temperature" in message and any(word in message for word in
                ("unsupported", "not support", "unknown", "not allowed", "does not accept"))
        ):
            payload.pop("temperature", None)
            return "temperature"
        if "tool_choice" in payload and (
            "tool_choice" in message and any(word in message for word in
                ("unsupported", "not support", "unknown", "not allowed", "does not accept"))
        ):
            payload.pop("tool_choice", None)
            return "tool_choice"
        if any(word in message for word in ("strict", "json schema", "json_schema")) and (
            "unsupported" in message or "not support" in message or "unknown" in message
        ):
            had_strict = any(
                isinstance(item.get("function"), dict) and "strict" in item["function"]
                for item in payload.get("tools", [])
            )
            if had_strict:
                self._remove_strict_schema(payload)
                return "strict tool schema"
        return None

    def _record_usage(self, usage: dict, latency_ms: int) -> None:
        try:
            from nexus import config as nexus_config, router
            router.record_usage(
                nexus_config.get_active_byok_name() or "byok", self.model,
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
                usage.get("total_tokens", 0),
                latency_ms, True,
            )
        except Exception:
            # Usage telemetry must never break a successful chat response.
            pass

    def _stream_message(self, payload: dict, on_delta) -> dict:
        """Stream an OpenAI-compatible response while preserving tool-call semantics."""
        started = time.monotonic()
        transient_attempts = 0
        compatibility_attempts = 0
        url = self.base_url + "/chat/completions"
        headers = {
            **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
            "Content-Type": "application/json",
        }
        while transient_attempts < self.MAX_ATTEMPTS:
            message = {"role": "assistant", "content": ""}
            tool_calls = {}
            usage = {}
            emitted_any = False
            saw_terminal = False
            try:
                with httpx.stream(
                    "POST", url, headers=headers, json=copy.deepcopy(payload),
                    timeout=httpx.Timeout(90.0, connect=15.0),
                    follow_redirects=False,
                ) as response:
                    if response.status_code == 413:
                        response.read()
                        detail = self._error_detail(response)
                        raise ProviderError(
                            "Provider rejected the request because its payload is too large (HTTP 413). "
                            + (detail[:500] if detail else "")
                        )
                    if response.status_code == 400:
                        response.read()
                        detail = self._error_detail(response)
                        fallback = self._apply_compatibility_fallback(payload, detail)
                        if fallback and compatibility_attempts < 3:
                            compatibility_attempts += 1
                            continue
                        raise ProviderError(
                            "Provider rejected the streaming request (HTTP 400). "
                            + (detail or "Check model and endpoint compatibility.")
                        )
                    if response.status_code in self.RETRYABLE_STATUS:
                        if transient_attempts < self.MAX_ATTEMPTS - 1:
                            delay = self._retry_delay(response, transient_attempts)
                            time.sleep(delay)
                            transient_attempts += 1
                            continue
                    try:
                        response.raise_for_status()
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
                        raise ProviderError(f"Provider returned HTTP {status}.") from exc

                    for raw_line in response.iter_lines():
                        line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else str(raw_line)
                        line = line.strip()
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            saw_terminal = True
                            break
                        try:
                            event = json.loads(data)
                        except (ValueError, TypeError):
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("error"):
                            raise ProviderError("Provider stream error: " + str(event["error"])[:500])
                        if isinstance(event.get("usage"), dict):
                            usage.update(event["usage"])
                        for choice in event.get("choices") or []:
                            if choice.get("finish_reason") is not None:
                                saw_terminal = True
                            delta = choice.get("delta") or {}
                            if delta.get("role"):
                                message["role"] = delta["role"]
                            text = delta.get("content")
                            if isinstance(text, str) and text:
                                message["content"] += text
                                emitted_any = True
                                on_delta(text)
                            for item in delta.get("tool_calls") or []:
                                index = item.get("index")
                                if not isinstance(index, int):
                                    continue
                                target = tool_calls.setdefault(index, {
                                    "id": "", "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                })
                                if item.get("id"):
                                    target["id"] = item["id"]
                                if item.get("type"):
                                    target["type"] = item["type"]
                                function = item.get("function") or {}
                                if isinstance(function.get("name"), str):
                                    target["function"]["name"] += function["name"]
                                if isinstance(function.get("arguments"), str):
                                    target["function"]["arguments"] += function["arguments"]
                                    emitted_any = True

                if not saw_terminal:
                    raise ProviderError("Provider stream ended before its completion marker.")
                if not message["content"] and not tool_calls:
                    raise ProviderError("Provider stream ended without text or tool calls.")
                if tool_calls:
                    assembled = [tool_calls[index] for index in sorted(tool_calls)]
                    for call in assembled:
                        arguments = call["function"].get("arguments") or "{}"
                        try:
                            parsed = json.loads(arguments)
                        except (ValueError, TypeError) as exc:
                            raise ProviderError(
                                "Provider returned incomplete tool-call arguments. No tool was executed."
                            ) from exc
                        if not isinstance(parsed, dict):
                            raise ProviderError(
                                "Provider returned non-object tool-call arguments. No tool was executed."
                            )
                    message["tool_calls"] = assembled
                prompt_blob = json.dumps({
                    "messages": payload.get("messages", []),
                    "tools": payload.get("tools", []),
                }, ensure_ascii=False)
                completion_blob = message.get("content") or ""
                completion_blob += "".join(
                    call["function"].get("arguments", "")
                    for call in message.get("tool_calls", [])
                )
                prompt_estimate = max(1, (len(prompt_blob) + 3) // 4)
                completion_estimate = max(1, (len(completion_blob) + 3) // 4)
                prompt_count = int(usage.get("prompt_tokens") or prompt_estimate)
                completion_count = int(usage.get("completion_tokens") or completion_estimate)
                total_count = int(usage.get("total_tokens") or
                                  prompt_count + completion_count)
                self._record_usage({
                    "prompt_tokens": prompt_count,
                    "completion_tokens": completion_count,
                    "total_tokens": total_count,
                }, int((time.monotonic() - started) * 1000))
                return message
            except ProviderError:
                raise
            except httpx.HTTPStatusError as exc:
                raise ProviderError(f"Provider returned HTTP {exc.response.status_code}.") from exc
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if emitted_any:
                    raise ProviderError(
                        "Provider stream was interrupted after partial output. "
                        "The response was not automatically retried to avoid duplicated text or tool arguments."
                    ) from exc
                if transient_attempts < self.MAX_ATTEMPTS - 1:
                    time.sleep(min(float(2 ** transient_attempts), self.MAX_RETRY_WAIT))
                    transient_attempts += 1
                    continue
                raise ProviderError(
                    f"Provider streaming request failed after {self.MAX_ATTEMPTS} attempts: {type(exc).__name__}."
                ) from exc
            except httpx.HTTPError as exc:
                raise ProviderError(f"Provider streaming request failed: {type(exc).__name__}.") from exc
        raise ProviderError("Provider streaming request stopped without a response.")

    def complete_message(self, messages: list[dict], temperature: float = 0.4,
                         tools: list[dict] | None = None, on_delta=None) -> dict:
        started = time.monotonic()
        try:
            from nexus import config as nexus_config, router
            active = nexus_config.get_active_byok_name()
            if active:
                router.assert_usage_allowed(active)
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            if "Daily token limit reached" in str(exc):
                raise ProviderError(str(exc)) from exc
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if on_delta is not None:
            payload["stream"] = True
            return self._stream_message(payload, on_delta)

        transient_attempts = 0
        compatibility_attempts = 0
        while transient_attempts < self.MAX_ATTEMPTS:
            try:
                response = httpx.post(
                    self.base_url + "/chat/completions",
                    headers={
                        **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
                        "Content-Type": "application/json",
                    },
                    json=copy.deepcopy(payload),
                    timeout=httpx.Timeout(90.0, connect=15.0),
                    follow_redirects=False,
                )
                if response.status_code == 413:
                    detail = self._error_detail(response)
                    raise ProviderError(
                        "Provider rejected the request because its payload is too large (HTTP 413). "
                        "AllanVA has already bounded conversation history; the provider may have "
                        "a strict limit on tool definitions or request size. " + (detail[:500] if detail else "")
                    )
                if response.status_code == 400:
                    detail = self._error_detail(response)
                    fallback = self._apply_compatibility_fallback(payload, detail)
                    if fallback and compatibility_attempts < 3:
                        compatibility_attempts += 1
                        continue
                    raise ProviderError(
                        "Provider rejected the request (HTTP 400). "
                        + (detail if detail else "Check model and endpoint compatibility.")
                    )
                if response.status_code in self.RETRYABLE_STATUS:
                    if transient_attempts < self.MAX_ATTEMPTS - 1:
                        time.sleep(self._retry_delay(response, transient_attempts))
                        transient_attempts += 1
                        continue
                response.raise_for_status()
                data = response.json()
                message = data["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise ValueError("Invalid assistant message")
                usage = data.get("usage") or {}
                # Some OpenAI-compatible gateways omit usage metadata entirely.
                # Estimate conservatively so configured daily token caps still apply.
                prompt_blob = json.dumps({
                    "messages": payload.get("messages", []),
                    "tools": payload.get("tools", []),
                }, ensure_ascii=False)
                completion_blob = message.get("content") or ""
                completion_blob += "".join(
                    str((call.get("function") or {}).get("arguments") or "")
                    for call in (message.get("tool_calls") or [])
                    if isinstance(call, dict)
                )
                prompt_estimate = max(1, (len(prompt_blob) + 3) // 4)
                completion_estimate = max(1, (len(completion_blob) + 3) // 4)
                prompt_count = int(usage.get("prompt_tokens") or prompt_estimate)
                completion_count = int(usage.get("completion_tokens") or completion_estimate)
                total_count = int(usage.get("total_tokens") or
                                  prompt_count + completion_count)
                self._record_usage({
                    "prompt_tokens": prompt_count,
                    "completion_tokens": completion_count,
                    "total_tokens": total_count,
                }, int((time.monotonic() - started) * 1000))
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
            except ProviderError:
                raise
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if transient_attempts < self.MAX_ATTEMPTS - 1:
                    time.sleep(min(float(2 ** transient_attempts), self.MAX_RETRY_WAIT))
                    transient_attempts += 1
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


class NativeBYOK:
    """Use the native Gemini/Anthropic adapter already provided by NEXUS."""

    supports_streaming = True

    def __init__(self, config: dict):
        self.kind = str(config.get("kind") or "").strip().lower()
        if self.kind not in {"anthropic", "gemini"}:
            raise ProviderError("Native provider type is unsupported.")
        if not config.get("api_key") or not config.get("model"):
            raise ProviderError("Provider model and API key are required.")

    def complete_message(self, messages: list[dict], temperature: float = 0.4,
                         tools: list[dict] | None = None, on_delta=None) -> dict:
        try:
            from nexus import config as nexus_config, router
            active = nexus_config.get_active_byok_name()
            if on_delta is not None:
                return router.stream_chat(
                    messages, provider=active, tools=tools,
                    temperature=temperature, on_delta=on_delta,
                )
            result = router.route_chat(
                messages, provider=active, tools=tools,
                allow_fallback=False, temperature=temperature,
            )
        except Exception as exc:
            raise ProviderError(
                f"Native provider request failed: {type(exc).__name__}."
            ) from exc
        if not result.get("ok"):
            attempts = result.get("attempts") or []
            detail = "; ".join(str(item) for item in attempts[:2])
            raise ProviderError(detail or result.get("error") or "Native provider request failed.")
        message = result.get("message")
        if not isinstance(message, dict):
            raise ProviderError("Native provider returned an invalid assistant message.")
        return message

    def complete(self, messages: list[dict], temperature: float = 0.4) -> str:
        content = self.complete_message(messages, temperature=temperature).get("content")
        if not isinstance(content, str):
            raise ProviderError("Provider response did not contain text.")
        return content