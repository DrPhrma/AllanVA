"""Multi-provider AI router, fallback handler, streamer, and usage tracker."""
import argparse
import ipaddress
import json
import os
import time
from urllib.parse import urlparse
import urllib.request
import urllib.error
from nexus import memory, config

HOME = os.path.expanduser("~")
ENV_FILE = os.path.join(HOME, ".nexus", ".env")
ACTIVE_FILE = os.path.join(HOME, ".nexus", "active_provider.json")

DEFAULT_PROVIDERS = {
    "groq": {"kind": "openai_compat", "base_url": "https://api.groq.com/openai/v1", "env_key": "GROQ_API_KEY", "model": "llama-3.3-70b-versatile", "requires_key": True},
    "gemini": {"kind": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta", "env_key": "GEMINI_API_KEY", "model": "gemini-2.5-flash", "requires_key": True},
    "openai": {"kind": "openai_compat", "base_url": "https://api.openai.com/v1", "env_key": "OPENAI_API_KEY", "model": "gpt-4o-mini", "requires_key": True},
    "claude": {"kind": "anthropic", "base_url": "https://api.anthropic.com/v1", "env_key": "ANTHROPIC_API_KEY", "model": "claude-3-5-haiku-latest", "requires_key": True},
    "local": {"kind": "openai_compat", "base_url": "http://127.0.0.1:11434/v1", "env_key": "LOCAL_AI_API_KEY", "model": "llama3.2:3b", "requires_key": False},
}


class RouterError(Exception):
    pass


def _load_env() -> dict[str, str]:
    env = dict(os.environ)
    if os.path.isfile(ENV_FILE):
        try:
            with open(ENV_FILE, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        except OSError:
            pass
    return env


def _is_local_endpoint(base_url: str) -> bool:
    parsed = urlparse(str(base_url or ""))
    host = (parsed.hostname or "").lower()
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def provider_configs() -> dict[str, dict]:
    # All credentials come from AllanVA's decrypted encrypted-vault profiles.
    # No legacy plaintext environment or .env provider keys are read.
    profiles = config.get_byok_profiles()
    return {
        name: {
            "kind": profile.get("kind", "openai_compat"),
            "base_url": profile["base_url"],
            "env_key": "ALLANVA_ENCRYPTED_VAULT",
            "model": profile["model"],
            "requires_key": not _is_local_endpoint(profile["base_url"]),
            "has_key": bool(profile["api_key"]) or _is_local_endpoint(profile["base_url"]),
            "api_key": profile["api_key"],
            "configured": bool(profile["model"]) and (
                bool(profile["api_key"]) or _is_local_endpoint(profile["base_url"])
            ),
            "daily_token_limit": int(profile.get("daily_token_limit", 0)),
        }
        for name, profile in profiles.items()
    }


def get_active_provider() -> tuple[str, list[str]]:
    cfgs = provider_configs()
    if not cfgs:
        return "byok", []
    active = config.get_active_byok_name()
    if active in cfgs:
        # Never silently send prompts to another provider.
        return active, []
    return next(iter(cfgs)), []


def set_active_provider(provider_name: str, model: str | None = None,
                        fallback_order: list[str] | None = None) -> dict:
    name = (provider_name or "").strip().lower()
    cfgs = provider_configs()
    if name not in cfgs:
        raise RouterError(
            f"Provider '{name}' is not configured in AllanVA's encrypted BYOK vault. "
            "Add it with /setup."
        )
    if model and model.strip() != cfgs[name]["model"]:
        raise RouterError("Model changes are managed by AllanVA. Use /setup.")
    config.set_active_byok(name)
    return {"active_provider": name, "model": cfgs[name]["model"],
            "fallback_chain": []}

def daily_usage(provider: str) -> dict:
    """Return today's local-time token usage for one saved profile."""
    now = time.time()
    local = time.localtime(now)
    midnight = time.mktime((local.tm_year, local.tm_mon, local.tm_mday,
                            0, 0, 0, local.tm_wday, local.tm_yday, local.tm_isdst))
    conn = memory.connect()
    try:
        _ensure_usage(conn)
        row = conn.execute(
            "SELECT COALESCE(SUM(total_tokens),0), COUNT(*) FROM api_usage "
            "WHERE provider=? AND created_at>=? AND success=1",
            (provider, midnight),
        ).fetchone()
        return {"provider": provider, "tokens_today": int(row[0]),
                "successful_calls_today": int(row[1])}
    finally:
        conn.close()


def usage_limit_status(provider: str) -> dict:
    cfg = provider_configs().get(provider)
    if not cfg:
        return {"allowed": False, "error": "Provider profile is not configured."}
    limit = int(cfg.get("daily_token_limit", 0))
    usage = daily_usage(provider)
    remaining = max(0, limit - usage["tokens_today"]) if limit else None
    return {"allowed": not limit or usage["tokens_today"] < limit,
            "daily_token_limit": limit, **usage, "remaining_tokens": remaining}


def assert_usage_allowed(provider: str | None = None) -> None:
    active = provider or get_active_provider()[0]
    if active not in provider_configs():
        return
    status = usage_limit_status(active)
    if not status.get("allowed"):
        raise RouterError(
            f"Daily token limit reached for profile '{active}' "
            f"({status['tokens_today']}/{status['daily_token_limit']}). "
            "Change the profile limit or wait for the next local day."
        )


def _ensure_usage(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS api_usage (id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, model TEXT NOT NULL, prompt_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0, total_tokens INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0, success INTEGER NOT NULL DEFAULT 1, error TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);")
    conn.commit()


def record_usage(provider: str, model: str, prompt_tokens: int = 0, completion_tokens: int = 0, total_tokens: int | None = None, latency_ms: int = 0, success: bool = True, error: str = "") -> None:
    pt, ct = max(0, int(prompt_tokens or 0)), max(0, int(completion_tokens or 0))
    tt = max(0, int(total_tokens if total_tokens is not None else pt + ct))
    try:
        conn = memory.connect()
        _ensure_usage(conn)
        conn.execute("INSERT INTO api_usage(provider, model, prompt_tokens, completion_tokens, total_tokens, latency_ms, success, error, created_at) VALUES(?,?,?,?,?,?,?,?,?)", (provider, model, pt, ct, tt, int(latency_ms), 1 if success else 0, (error or "")[:240], time.time()))
        conn.commit()
        conn.close()
    except Exception:
        pass


def usage_summary(limit_recent: int = 10) -> dict:
    conn = memory.connect()
    _ensure_usage(conn)
    by_pm = [dict(r) for r in conn.execute("SELECT provider, model, COUNT(*) AS calls, SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) AS ok_calls, SUM(prompt_tokens) AS prompt_tokens, SUM(completion_tokens) AS completion_tokens, SUM(total_tokens) AS total_tokens, ROUND(AVG(latency_ms), 1) AS avg_latency_ms FROM api_usage GROUP BY provider, model ORDER BY total_tokens DESC, calls DESC").fetchall()]
    recent = [{**dict(r), "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["created_at"]))} for r in conn.execute("SELECT provider, model, prompt_tokens, completion_tokens, total_tokens, latency_ms, success, error, created_at FROM api_usage ORDER BY id DESC LIMIT ?", (max(1, min(int(limit_recent or 10), 50)),)).fetchall()]
    conn.close()
    return {"by_provider_model": by_pm, "recent_calls": recent}


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 45) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "NEXUS-Router/1.0", **headers},
        method="POST",
    )

    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))

        except urllib.error.HTTPError as e:
            retry_after = None

            if e.code == 429 and attempt == 0:
                try:
                    value = float((e.headers or {}).get("Retry-After", ""))
                    if 0 <= value <= 15:
                        retry_after = value
                except (ValueError, TypeError):
                    pass

            if retry_after is not None:
                e.close()
                time.sleep(retry_after)
                continue

            raw = e.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(raw)
                if isinstance(detail, dict):
                    detail = detail.get("error", detail)
                    if isinstance(detail, dict):
                        detail = detail.get("message", detail)
                detail = str(detail)
            except (ValueError, TypeError):
                detail = raw

            hint = " (no safe Retry-After value; not retrying)" if e.code == 429 else ""
            raise RouterError(f"HTTP {e.code}: {detail[:700]}{hint}") from e

    raise RouterError("HTTP 429: retry attempts exhausted")


def _text_only(messages: list[dict]) -> tuple[str, list[dict]]:
    sys_p, conv = [], []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
        txt = str(c or "")
        if m.get("role") == "system":
            sys_p.append(txt)
        elif m.get("role") == "assistant":
            conv.append({"role": "assistant", "content": txt})
        else:
            conv.append({"role": "user", "content": txt})
    return "\n\n".join(sys_p), conv or [{"role": "user", "content": ""}]


def _call_openai_compat(cfg: dict, messages: list[dict], model: str, tools: list[dict] | None, temperature: float) -> tuple[dict, dict]:
    headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}
    body = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        body["tools"], body["tool_choice"] = tools, "auto"
    res = _post_json(cfg["base_url"] + "/chat/completions", body, headers)
    msg = ((res.get("choices") or [{}])[0]).get("message") or {}
    out = {"role": msg.get("role") or "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        out["tool_calls"] = msg["tool_calls"]
    u = res.get("usage") or {}
    return out, {"prompt_tokens": u.get("prompt_tokens", 0), "completion_tokens": u.get("completion_tokens", 0), "total_tokens": u.get("total_tokens", 0)}



def _content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(x.get("text", ""))
            for x in content
            if isinstance(x, dict) and x.get("type") == "text"
        )
    return str(content or "")


def _image_data_url(block: dict) -> tuple[str, str]:
    image = block.get("image_url")
    url = image.get("url") if isinstance(image, dict) else image
    if not isinstance(url, str) or not url.startswith("data:"):
        raise RouterError("Native vision accepts only locally supplied base64 image data.")
    header, separator, payload = url[5:].partition(",")
    mime, marker, encoding = header.partition(";")
    if not separator or not marker or encoding != "base64" or mime not in {
        "image/jpeg", "image/png", "image/gif", "image/webp"
    }:
        raise RouterError("Image data must use a supported base64 JPEG, PNG, GIF or WebP data URL.")
    if not payload or len(payload) > 12_000_000 or any(
        char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
        for char in payload
    ):
        raise RouterError("Image data is empty, too large or malformed.")
    return mime, payload


def _anthropic_user_content(content) -> list[dict]:
    if not isinstance(content, list):
        text = _content_text(content)
        return [{"type": "text", "text": text}] if text else []
    blocks = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text" and isinstance(item.get("text"), str):
            blocks.append({"type": "text", "text": item["text"]})
        elif item.get("type") == "image_url":
            mime, data = _image_data_url(item)
            blocks.append({
                "type": "image",
                "source": {"type": "base64", "media_type": mime, "data": data},
            })
    return blocks


def _gemini_user_content(content) -> list[dict]:
    if not isinstance(content, list):
        text = _content_text(content)
        return [{"text": text}] if text else []
    parts = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text" and isinstance(item.get("text"), str):
            parts.append({"text": item["text"]})
        elif item.get("type") == "image_url":
            mime, data = _image_data_url(item)
            parts.append({"inline_data": {"mime_type": mime, "data": data}})
    return parts


def _parse_json_value(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return {"result": value}
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    if value is None:
        return {}
    return {"result": value}


def _append_role_message(messages, role, content):
    if not content:
        return
    if messages and messages[-1]["role"] == role:
        messages[-1]["content"].extend(content)
    else:
        messages.append({"role": role, "content": list(content)})


def _anthropic_tools(tools):
    converted = []
    for item in tools or []:
        fn = item.get("function", {})
        if not fn.get("name"):
            continue
        params = fn.get("parameters") or {"type": "object", "properties": {}}
        converted.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "input_schema": params,
        })
    return converted


def _anthropic_messages(messages):
    system_parts = []
    converted = []
    pending_results = []

    def flush_results():
        nonlocal pending_results
        if pending_results:
            _append_role_message(converted, "user", pending_results)
            pending_results = []

    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")

        if role == "system":
            text = _content_text(content)
            if text:
                system_parts.append(text)
            continue

        if role == "tool":
            pending_results.append({
                "type": "tool_result",
                "tool_use_id": msg.get("tool_call_id", ""),
                "content": _content_text(content),
            })
            continue

        flush_results()

        if role == "assistant":
            blocks = []
            text = _content_text(content)
            if text:
                blocks.append({"type": "text", "text": text})

            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                if fn.get("name"):
                    blocks.append({
                        "type": "tool_use",
                        "id": call.get("id") or "nexus_tool_call",
                        "name": fn["name"],
                        "input": _parse_json_value(fn.get("arguments") or "{}"),
                    })

            _append_role_message(converted, "assistant", blocks)
        else:
            blocks = _anthropic_user_content(content)
            _append_role_message(converted, "user", blocks)

    flush_results()

    if not converted:
        converted = [{"role": "user", "content": [{"type": "text", "text": ""}]}]

    return "\n\n".join(system_parts), converted


def _call_anthropic(cfg, messages, model, tools, temperature):
    if not cfg.get("api_key"):
        raise RouterError("ANTHROPIC_API_KEY is missing.")

    sys_txt, conv = _anthropic_messages(messages)
    body = {
        "model": model,
        "max_tokens": 2048,
        "temperature": temperature,
        "messages": conv,
    }
    if sys_txt:
        body["system"] = sys_txt

    declarations = _anthropic_tools(tools)
    if declarations:
        body["tools"] = declarations

    res = _post_json(
        cfg["base_url"] + "/messages",
        body,
        {"x-api-key": cfg["api_key"], "anthropic-version": "2023-06-01"},
    )

    text_parts = []
    calls = []
    for block in res.get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text_parts.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            calls.append({
                "id": block.get("id") or f"claude_call_{len(calls)}",
                "type": "function",
                "function": {
                    "name": block.get("name", ""),
                    "arguments": json.dumps(block.get("input") or {}),
                },
            })

    out = {"role": "assistant", "content": "".join(text_parts)}
    if calls:
        out["tool_calls"] = calls

    usage = res.get("usage") or {}
    pt = usage.get("input_tokens", 0)
    ct = usage.get("output_tokens", 0)
    return out, {
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": pt + ct,
    }


def _gemini_tools(tools):
    declarations = []
    for item in tools or []:
        fn = item.get("function", {})
        if not fn.get("name"):
            continue
        declarations.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters") or {
                "type": "object", "properties": {}
            },
        })
    return [{"functionDeclarations": declarations}] if declarations else []


def _gemini_messages(messages):
    system_parts = []
    converted = []
    call_names = {}

    for msg in messages:
        if msg.get("role") == "assistant":
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                if call.get("id") and fn.get("name"):
                    call_names[call["id"]] = fn["name"]

    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")

        if role == "system":
            text = _content_text(content)
            if text:
                system_parts.append(text)
            continue

        if role == "assistant":
            parts = []
            text = _content_text(content)
            if text:
                parts.append({"text": text})

            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                if fn.get("name"):
                    parts.append({
                        "functionCall": {
                            "name": fn["name"],
                            "args": _parse_json_value(fn.get("arguments") or "{}"),
                        }
                    })

            if parts:
                if converted and converted[-1]["role"] == "model":
                    converted[-1]["parts"].extend(parts)
                else:
                    converted.append({"role": "model", "parts": parts})

        elif role == "tool":
            call_id = msg.get("tool_call_id", "")
            name = call_names.get(call_id)
            if not name:
                raise RouterError(
                    f"Gemini could not match tool result to call ID '{call_id}'."
                )
            result = _parse_json_value(_content_text(content))
            part = {
                "functionResponse": {
                    "name": name,
                    "response": {"result": result},
                }
            }
            if converted and converted[-1]["role"] == "user":
                converted[-1]["parts"].append(part)
            else:
                converted.append({"role": "user", "parts": [part]})

        else:
            parts = _gemini_user_content(content)
            if not parts:
                continue
            if converted and converted[-1]["role"] == "user":
                converted[-1]["parts"].extend(parts)
            else:
                converted.append({"role": "user", "parts": parts})

    if not converted:
        converted = [{"role": "user", "parts": [{"text": ""}]}]

    return "\n\n".join(system_parts), converted


def _call_gemini(cfg, messages, model, tools, temperature):
    if not cfg.get("api_key"):
        raise RouterError("GEMINI_API_KEY is missing.")

    sys_txt, contents = _gemini_messages(messages)
    body = {
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    if sys_txt:
        body["systemInstruction"] = {"parts": [{"text": sys_txt}]}

    declarations = _gemini_tools(tools)
    if declarations:
        body["tools"] = declarations

    url = f"{cfg['base_url']}/models/{model}:generateContent"
    # Keep credentials out of URLs, which may be captured by proxy/server logs.
    res = _post_json(url, body, {"x-goog-api-key": cfg["api_key"]})

    parts = (
        (((res.get("candidates") or [{}])[0]).get("content") or {}).get("parts")
        or []
    )
    text_parts = []
    calls = []

    for part in parts:
        if not isinstance(part, dict):
            continue
        if "text" in part:
            text_parts.append(part["text"])
        if isinstance(part.get("functionCall"), dict):
            fn = part["functionCall"]
            if fn.get("name"):
                calls.append({
                    "id": fn.get("id") or f"gemini_call_{len(calls)}",
                    "type": "function",
                    "function": {
                        "name": fn["name"],
                        "arguments": json.dumps(fn.get("args") or {}),
                    },
                })

    out = {"role": "assistant", "content": "".join(text_parts)}
    if calls:
        out["tool_calls"] = calls

    usage = res.get("usageMetadata") or {}
    pt = usage.get("promptTokenCount", 0)
    ct = usage.get("candidatesTokenCount", 0)
    return out, {
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": usage.get("totalTokenCount", pt + ct),
    }



def embed_texts(texts: list[str], model: str, provider: str | None = None,
                task_type: str = "RETRIEVAL_DOCUMENT") -> dict:
    """Create BYOK embeddings for an explicit, opt-in local memory index.

    Supports OpenAI-compatible /embeddings endpoints and native Gemini batch
    embeddings. Anthropic does not provide a native embeddings endpoint.
    """
    if not isinstance(texts, list) or not texts or len(texts) > 48:
        raise RouterError("Embedding input must contain 1 to 48 texts.")
    clean = []
    for item in texts:
        if not isinstance(item, str) or not item.strip() or len(item) > 1800:
            raise RouterError("Each embedding text must contain 1 to 1800 characters.")
        clean.append(item)
    active, _ = get_active_provider()
    pname = (provider or active).strip().lower()
    cfg = provider_configs().get(pname)
    if not cfg:
        raise RouterError("Embedding provider is not configured.")
    if not cfg.get("has_key") and cfg.get("requires_key"):
        raise RouterError("Embedding provider credentials are unavailable.")
    kind = cfg.get("kind")
    if kind == "anthropic":
        raise RouterError("Anthropic does not provide a native embeddings API. Choose an OpenAI-compatible or Gemini embedding provider.")
    assert_usage_allowed(pname)
    started = time.monotonic()
    if kind == "openai_compat":
        headers = {"Authorization": "Bearer " + cfg["api_key"]} if cfg.get("api_key") else {}
        response = _post_json(
            cfg["base_url"].rstrip("/") + "/embeddings",
            {"model": model, "input": clean},
            headers,
        )
        rows = response.get("data") or []
        rows = sorted(rows, key=lambda item: int(item.get("index", 0)))
        vectors = [row.get("embedding") for row in rows if isinstance(row, dict)]
        usage = response.get("usage") or {}
        token_count = int(usage.get("total_tokens") or 0)
        estimated = not bool(token_count)
    elif kind == "gemini":
        requests = [{
            "model": "models/" + model.removeprefix("models/"),
            "content": {"parts": [{"text": item}]},
            "taskType": task_type,
        } for item in clean]
        response = _post_json(
            cfg["base_url"].rstrip("/") + "/models/" +
            model.removeprefix("models/") + ":batchEmbedContents",
            {"requests": requests},
            {"x-goog-api-key": cfg["api_key"]},
        )
        vectors = [row.get("values") for row in response.get("embeddings", [])
                   if isinstance(row, dict)]
        usage = response.get("usageMetadata") or {}
        token_count = int(usage.get("promptTokenCount") or 0)
        estimated = not bool(token_count)
    else:
        raise RouterError("This provider type does not support embeddings.")
    if len(vectors) != len(clean) or any(
        not isinstance(vector, list) or not 8 <= len(vector) <= 4096
        for vector in vectors
    ):
        raise RouterError("Embedding provider returned an invalid vector response.")
    dimensions = {len(vector) for vector in vectors}
    if len(dimensions) != 1:
        raise RouterError("Embedding provider returned inconsistent vector dimensions.")
    if not token_count:
        token_count = sum(max(1, len(item.split())) for item in clean)
    record_usage(pname, model, token_count, 0, token_count,
                 int((time.monotonic() - started) * 1000), True)
    return {"provider": pname, "model": model, "vectors": vectors,
            "dimensions": next(iter(dimensions)), "texts": len(clean),
            "usage_tokens_estimated": estimated}


def route_chat(messages: list[dict], provider: str | None = None, model: str | None = None, tools: list[dict] | None = None, allow_fallback: bool = True, temperature: float = 0.2) -> dict:
    cfgs = provider_configs()
    active, chain = get_active_provider()
    start_p = (provider or active).strip().lower()
    if start_p not in cfgs:
        return {"error": f"Unknown provider '{start_p}'."}
    candidates = [start_p] + ([p for p in chain if p != start_p] if allow_fallback else [])
    errors = []
    for idx, pname in enumerate(candidates):
        cfg = cfgs[pname]
        try:
            assert_usage_allowed(pname)
        except RouterError as exc:
            errors.append(str(exc))
            continue
        use_model = model if (idx == 0 and model) else cfg["model"]
        if cfg["requires_key"] and not cfg["has_key"]:
            err = f"{pname}: missing {cfg['env_key']}"
            errors.append(err)
            record_usage(pname, use_model, success=False, error=err)
            continue
        t0 = time.monotonic()
        try:
            if cfg["kind"] == "openai_compat":
                msg, u = _call_openai_compat(cfg, messages, use_model, tools, temperature)
            elif cfg["kind"] == "anthropic":
                msg, u = _call_anthropic(cfg, messages, use_model, tools, temperature)
            elif cfg["kind"] == "gemini":
                msg, u = _call_gemini(cfg, messages, use_model, tools, temperature)
            else:
                raise RouterError(f"Unsupported kind '{cfg['kind']}'.")
            dt = int((time.monotonic() - t0) * 1000)
            record_usage(pname, use_model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0), u.get("total_tokens", 0), dt, True)
            return {"ok": True, "provider": pname, "model": use_model, "fallback_used": pname != start_p, "errors_before_success": errors, "latency_ms": dt, "usage": u, "message": msg}
        except Exception as e:
            dt = int((time.monotonic() - t0) * 1000)
            err = str(e)[:200] or type(e).__name__
            errors.append(f"{pname} ({use_model}): {err}")
            record_usage(pname, use_model, latency_ms=dt, success=False, error=err)
    return {"ok": False, "error": "All candidate providers failed.", "attempts": errors}


def _stream_json_events(request, timeout: int = 60):
    """Yield JSON data frames from a server-sent-events response."""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    yield {"__stream_done__": True}
                    break
                try:
                    event = json.loads(data)
                except (ValueError, TypeError):
                    continue
                if isinstance(event, dict):
                    yield event
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RouterError(f"Streaming HTTP {exc.code}: {detail}") from exc
    except (TimeoutError, OSError) as exc:
        raise RouterError(f"Streaming connection failed: {type(exc).__name__}") from exc


def _estimate_stream_tokens(text: str) -> int:
    return len(str(text or "").split())


def _safe_stream_error(exc: Exception, cfg: dict) -> str:
    detail = str(exc)
    secret = str(cfg.get("api_key") or "")
    if secret:
        detail = detail.replace(secret, "[redacted]")
    return type(exc).__name__ + ": " + detail[:180]


def stream_text(prompt: str, provider: str | None = None, model: str | None = None,
                chunk_chars: int = 48):
    """Yield live provider text deltas from the selected BYOK profile.

    The legacy chunk_chars argument remains accepted for API compatibility.
    Streaming is pinned to the selected profile and never silently switches
    providers mid-response.
    """
    del chunk_chars
    cfgs = provider_configs()
    active, _ = get_active_provider()
    pname = (provider or active).strip().lower()
    cfg = cfgs.get(pname)
    if not cfg:
        raise RouterError(f"Provider '{pname}' is not configured.")
    if cfg.get("requires_key") and not cfg.get("has_key"):
        raise RouterError(f"{pname}: provider credentials are unavailable.")
    assert_usage_allowed(pname)
    use_model = model or cfg["model"]
    base = cfg["base_url"].rstrip("/")
    prompt_text = str(prompt or "")
    if not prompt_text.strip():
        raise RouterError("Streaming prompt cannot be empty.")

    started = time.monotonic()
    chunks = []
    prompt_tokens = max(1, _estimate_stream_tokens(prompt_text))
    completion_tokens = 0
    try:
        if cfg["kind"] == "openai_compat":
            body = {
                "model": use_model,
                "messages": [{"role": "user", "content": prompt_text}],
                "stream": True,
            }
            headers = {"Content-Type": "application/json",
                       "User-Agent": "NEXUS-Router/1.0"}
            if cfg.get("api_key"):
                headers["Authorization"] = "Bearer " + cfg["api_key"]
            request = urllib.request.Request(
                base + "/chat/completions",
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            for event in _stream_json_events(request):
                if event.get("error"):
                    raise RouterError("Provider stream error: " + str(event["error"])[:300])
                usage = event.get("usage") or {}
                if usage:
                    prompt_tokens = int(usage.get("prompt_tokens") or prompt_tokens)
                    completion_tokens = int(usage.get("completion_tokens") or completion_tokens)
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                value = delta.get("content")
                if isinstance(value, str) and value:
                    chunks.append(value)
                    yield value

        elif cfg["kind"] == "anthropic":
            body = {
                "model": use_model,
                "max_tokens": 2048,
                "stream": True,
                "messages": [{"role": "user", "content": prompt_text}],
            }
            request = urllib.request.Request(
                base + "/messages",
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "NEXUS-Router/1.0",
                    "x-api-key": cfg["api_key"],
                    "anthropic-version": "2023-06-01",
                },
                method="POST",
            )
            for event in _stream_json_events(request):
                if event.get("__stream_done__"):
                    continue
                event_type = event.get("type")
                if event_type == "error" or event.get("error"):
                    raise RouterError("Anthropic stream error: " +
                                      str(event.get("error") or event)[:300])
                usage = event.get("usage") or {}
                if event_type == "message_start":
                    message_usage = (event.get("message") or {}).get("usage") or {}
                    prompt_tokens = int(message_usage.get("input_tokens") or prompt_tokens)
                elif event_type == "message_delta":
                    completion_tokens = int(usage.get("output_tokens") or completion_tokens)
                delta = event.get("delta") or {}
                value = delta.get("text") if event_type == "content_block_delta" else None
                if isinstance(value, str) and value:
                    chunks.append(value)
                    yield value

        elif cfg["kind"] == "gemini":
            body = {"contents": [{"role": "user",
                                  "parts": [{"text": prompt_text}]}]}
            url = (base + "/models/" + use_model +
                   ":streamGenerateContent?alt=sse")
            request = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "NEXUS-Router/1.0",
                    "x-goog-api-key": cfg["api_key"],
                },
                method="POST",
            )
            for event in _stream_json_events(request):
                if event.get("error"):
                    raise RouterError("Gemini stream error: " + str(event["error"])[:300])
                usage = event.get("usageMetadata") or {}
                prompt_tokens = int(usage.get("promptTokenCount") or prompt_tokens)
                completion_tokens = int(
                    usage.get("candidatesTokenCount") or completion_tokens
                )
                candidates = event.get("candidates") or []
                if not candidates:
                    continue
                parts = ((candidates[0].get("content") or {}).get("parts") or [])
                for part in parts:
                    value = part.get("text") if isinstance(part, dict) else None
                    if isinstance(value, str) and value:
                        chunks.append(value)
                        yield value
        else:
            raise RouterError(
                f"Streaming is not supported for provider kind '{cfg['kind']}'."
            )

        if not chunks:
            raise RouterError("Provider stream ended without text content.")
    except Exception as exc:
        record_usage(
            pname, use_model, prompt_tokens, completion_tokens,
            prompt_tokens + completion_tokens,
            int((time.monotonic() - started) * 1000), False,
            _safe_stream_error(exc, cfg),
        )
        raise
    else:
        if not completion_tokens:
            completion_tokens = _estimate_stream_tokens("".join(chunks))
        record_usage(
            pname, use_model, prompt_tokens, completion_tokens,
            prompt_tokens + completion_tokens,
            int((time.monotonic() - started) * 1000), True,
        )


def _schema(name: str, desc: str, props: dict, req: tuple = ()) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": list(req)}}}


SCHEMAS = [
    _schema("switch_provider", "Switch active AI provider (groq, gemini, openai, claude, local) and optional model.", {"provider": {"type": "string", "type": "string"}, "model": {"type": "string"}, "fallback_order": {"type": "array", "items": {"type": "string"}}}, ("provider",)),
    _schema("provider_status", "Show configured AI providers (no API keys), fallback chain, and SQLite usage stats.", {"limit_recent": {"type": "integer"}}),
]
TOOLS = {
    "switch_provider": lambda a: set_active_provider(a.get("provider") or "", a.get("model"), a.get("fallback_order")),
    "provider_status": lambda a: {"active_provider": get_active_provider()[0], "fallback_chain": get_active_provider()[1], "providers": {k: {"kind": v["kind"], "model": v["model"], "base_url": v["base_url"], "configured": v["configured"], "has_key": v["has_key"], "daily_token_limit": v.get("daily_token_limit", 0)} for k, v in provider_configs().items()}, "usage": usage_summary(int(a.get("limit_recent") or 8))},
}


def main() -> None:
    p = argparse.ArgumentParser(prog="nexus.router")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sw = sub.add_parser("use"); sw.add_argument("provider", choices=list(DEFAULT_PROVIDERS.keys())); sw.add_argument("--model", default=None)
    u = sub.add_parser("usage"); u.add_argument("--limit", type=int, default=10)
    ak = sub.add_parser("ask"); ak.add_argument("prompt"); ak.add_argument("--provider", default=None); ak.add_argument("--model", default=None)
    a = p.parse_args()
    if a.cmd == "status":
        print(json.dumps(TOOLS["provider_status"]({}), indent=2))
    elif a.cmd == "use":
        print(json.dumps(set_active_provider(a.provider, a.model), indent=2))
    elif a.cmd == "usage":
        print(json.dumps(usage_summary(a.limit), indent=2))
    elif a.cmd == "ask":
        print(json.dumps(route_chat([{"role": "user", "content": a.prompt}], provider=a.provider, model=a.model), indent=2))


if __name__ == "__main__":
    main()

def stream_chat(messages: list[dict], provider: str | None = None,
                model: str | None = None, tools: list[dict] | None = None,
                temperature: float = 0.2, on_delta=None) -> dict:
    """Stream a native Claude/Gemini chat turn, preserving history and tool calls."""
    cfgs = provider_configs()
    active, _ = get_active_provider()
    pname = (provider or active).strip().lower()
    cfg = cfgs.get(pname)
    if not cfg:
        raise RouterError(f"Provider '{pname}' is not configured.")
    kind = cfg.get("kind")
    if kind not in {"anthropic", "gemini"}:
        raise RouterError(f"Native streaming does not support provider kind '{kind}'.")
    if cfg.get("requires_key") and not cfg.get("has_key"):
        raise RouterError(f"{pname}: provider credentials are unavailable.")
    assert_usage_allowed(pname)
    use_model = model or cfg["model"]
    started = time.monotonic()
    prompt_tokens = max(1, (len(json.dumps(messages, ensure_ascii=False)) + 3) // 4)
    completion_tokens = 0
    text_parts = []
    calls = {}
    saw_terminal = False
    try:
        if kind == "anthropic":
            if not cfg.get("api_key"):
                raise RouterError("Anthropic API key is missing.")
            system_text, conversation = _anthropic_messages(messages)
            body = {
                "model": use_model, "max_tokens": 2048,
                "temperature": temperature, "stream": True,
                "messages": conversation,
            }
            if system_text:
                body["system"] = system_text
            declarations = _anthropic_tools(tools)
            if declarations:
                body["tools"] = declarations
            request = urllib.request.Request(
                cfg["base_url"].rstrip("/") + "/messages",
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "NEXUS-Router/1.0",
                    "x-api-key": cfg["api_key"],
                    "anthropic-version": "2023-06-01",
                },
                method="POST",
            )
            for event in _stream_json_events(request):
                if event.get("__stream_done__"):
                    saw_terminal = True
                    continue
                event_type = event.get("type")
                if event_type == "message_stop":
                    saw_terminal = True
                if event_type == "error" or event.get("error"):
                    raise RouterError("Anthropic stream error: " +
                                      str(event.get("error") or event)[:400])
                if event_type == "message_start":
                    usage = (event.get("message") or {}).get("usage") or {}
                    prompt_tokens = int(usage.get("input_tokens") or prompt_tokens)
                elif event_type == "message_delta":
                    usage = event.get("usage") or {}
                    completion_tokens = int(usage.get("output_tokens") or completion_tokens)
                elif event_type == "content_block_start":
                    index = event.get("index")
                    block = event.get("content_block") or {}
                    if isinstance(index, int) and block.get("type") == "tool_use":
                        calls[index] = {
                            "id": block.get("id") or f"claude_call_{index}",
                            "type": "function",
                            "function": {
                                "name": str(block.get("name") or ""),
                                "arguments": "",
                            },
                        }
                elif event_type == "content_block_delta":
                    index = event.get("index")
                    delta = event.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        value = delta.get("text")
                        if isinstance(value, str) and value:
                            text_parts.append(value)
                            if on_delta:
                                on_delta(value)
                    elif delta.get("type") == "input_json_delta" and index in calls:
                        calls[index]["function"]["arguments"] += str(
                            delta.get("partial_json") or ""
                        )

        else:
            if not cfg.get("api_key"):
                raise RouterError("Gemini API key is missing.")
            system_text, conversation = _gemini_messages(messages)
            body = {
                "contents": conversation,
                "generationConfig": {"temperature": temperature},
            }
            if system_text:
                body["systemInstruction"] = {"parts": [{"text": system_text}]}
            declarations = _gemini_tools(tools)
            if declarations:
                body["tools"] = declarations
            url = (cfg["base_url"].rstrip("/") + "/models/" + use_model +
                   ":streamGenerateContent?alt=sse")
            request = urllib.request.Request(
                url, data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "NEXUS-Router/1.0",
                    "x-goog-api-key": cfg["api_key"],
                },
                method="POST",
            )
            for event in _stream_json_events(request):
                if event.get("__stream_done__"):
                    saw_terminal = True
                    continue
                if event.get("error"):
                    raise RouterError("Gemini stream error: " + str(event["error"])[:400])
                usage = event.get("usageMetadata") or {}
                prompt_tokens = int(usage.get("promptTokenCount") or prompt_tokens)
                completion_tokens = int(
                    usage.get("candidatesTokenCount") or completion_tokens
                )
                candidates = event.get("candidates") or []
                if not candidates:
                    continue
                if any(candidate.get("finishReason") for candidate in candidates
                       if isinstance(candidate, dict)):
                    saw_terminal = True
                parts = ((candidates[0].get("content") or {}).get("parts") or [])
                for index, part in enumerate(parts):
                    if not isinstance(part, dict):
                        continue
                    value = part.get("text")
                    if isinstance(value, str) and value:
                        text_parts.append(value)
                        if on_delta:
                            on_delta(value)
                    function_call = part.get("functionCall")
                    if isinstance(function_call, dict) and function_call.get("name"):
                        key = (index, str(function_call["name"]))
                        target = calls.setdefault(key, {
                            "id": f"gemini_call_{index}",
                            "type": "function",
                            "function": {
                                "name": str(function_call["name"]),
                                "arguments": "{}",
                            },
                        })
                        args = function_call.get("args")
                        if isinstance(args, dict):
                            target["function"]["arguments"] = json.dumps(args)

        if not saw_terminal:
            raise RouterError("Native provider stream ended before its completion marker.")
        if not text_parts and not calls:
            raise RouterError("Native provider stream ended without text or tool calls.")
        message = {"role": "assistant", "content": "".join(text_parts)}
        if calls:
            ordered = sorted(calls.items(), key=lambda item: str(item[0]))
            assembled = [item[1] for item in ordered]
            for call in assembled:
                try:
                    parsed_args = json.loads(call["function"].get("arguments") or "{}")
                except (ValueError, TypeError) as exc:
                    raise RouterError(
                        "Native provider returned incomplete tool-call arguments. No tool was executed."
                    ) from exc
                if not isinstance(parsed_args, dict):
                    raise RouterError(
                        "Native provider returned non-object tool-call arguments. No tool was executed."
                    )
            message["tool_calls"] = assembled
        if not completion_tokens:
            completion_blob = "".join(text_parts) + "".join(
                call["function"].get("arguments", "") for call in message.get("tool_calls", [])
            )
            completion_tokens = max(1, (len(completion_blob) + 3) // 4)
        record_usage(
            pname, use_model, prompt_tokens, completion_tokens,
            prompt_tokens + completion_tokens,
            int((time.monotonic() - started) * 1000), True,
        )
        return message
    except Exception as exc:
        record_usage(
            pname, use_model, prompt_tokens, completion_tokens,
            prompt_tokens + completion_tokens,
            int((time.monotonic() - started) * 1000), False,
            _safe_stream_error(exc, cfg),
        )
        raise

