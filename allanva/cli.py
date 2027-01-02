"""Termux command-line interface for AllanVA."""
from __future__ import annotations
import getpass
import ipaddress
import json
import re
import shlex
import httpx
from urllib.parse import urlparse
from .security import load_vault, save_vault
from .memory import Memory
from .agent import Agent
from .research import search_web
from nexus import config as nexus_config

def valid_base_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    return (
        bool(parsed.netloc) and not parsed.username and not parsed.password
        and (parsed.scheme == "https" or (parsed.scheme == "http" and loopback))
    )

def provider_slug(label: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", (label or "").strip().lower()).strip("_")
    if not slug:
        raise ValueError("Provider label must contain letters or numbers.")
    return slug[:60]


def provider_profiles(vault: dict) -> dict:
    profiles = vault.get("providers")
    if isinstance(profiles, dict) and profiles:
        return {str(name).lower(): value for name, value in profiles.items()
                if isinstance(value, dict)}
    legacy = vault.get("provider")
    if isinstance(legacy, dict) and legacy:
        return {provider_slug(legacy.get("label") or "byok"): legacy}
    return {}


def active_provider_name(vault: dict, profiles: dict | None = None) -> str:
    available = profiles if profiles is not None else provider_profiles(vault)
    requested = str(vault.get("active_provider") or "").strip().lower()
    return requested if requested in available else next(iter(available), "")

PROVIDER_CHOICES = [
    ("OpenAI", "https://api.openai.com/v1", "openai_compat"),
    ("Groq", "https://api.groq.com/openai/v1", "openai_compat"),
    ("OpenRouter", "https://openrouter.ai/api/v1", "openai_compat"),
    ("Gemini (OpenAI-compatible)", "https://generativelanguage.googleapis.com/v1beta/openai", "openai_compat"),
    ("Gemini (native API)", "https://generativelanguage.googleapis.com/v1beta", "gemini"),
    ("Anthropic Claude (native API)", "https://api.anthropic.com/v1", "anthropic"),
    ("Local Ollama (localhost)", "http://127.0.0.1:11434/v1", "openai_compat"),
    ("DeepSeek", "https://api.deepseek.com/v1", "openai_compat"),
    ("Together AI", "https://api.together.xyz/v1", "openai_compat"),
    ("Cerebras", "https://api.cerebras.ai/v1", "openai_compat"),
    ("Custom OpenAI-compatible provider", None, "openai_compat"),
]


class ProviderSetupError(RuntimeError):
    pass


def discover_models(base_url: str, api_key: str) -> list[str]:
    """Ask the provider for its available model IDs without exposing its key."""
    try:
        response = httpx.get(
            base_url.rstrip("/") + "/models",
            headers={"Authorization": "Bearer " + api_key},
            timeout=httpx.Timeout(15.0, connect=8.0),
            follow_redirects=False,
        )
        if response.status_code in (401, 403):
            raise ProviderSetupError("The provider rejected this API key. Check that you copied the full key from the correct account.")
        if response.status_code != 200:
            return []
        data = response.json()
        rows = data.get("data", []) if isinstance(data, dict) else []
        models = sorted({
            str(row.get("id", "")).strip()
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("id"), str)
            and row.get("id", "").strip()
        })
        return models[:500]
    except ProviderSetupError:
        raise
    except (httpx.HTTPError, ValueError, TypeError):
        return []


def validate_provider_profile(profile: dict) -> dict:
    """Validate credentials and selected model through the provider's model-list API."""
    if not isinstance(profile, dict):
        return {"ok": False, "error": "Provider profile is invalid."}
    base = str(profile.get("base_url") or "").rstrip("/")
    key = str(profile.get("api_key") or "")
    model = str(profile.get("model") or "").strip()
    kind = str(profile.get("kind") or "openai_compat").lower()
    if not valid_base_url(base) or not model:
        return {"ok": False, "error": "Provider endpoint or model is invalid."}
    headers = {}
    if kind == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        url = base + "/models"
    elif kind == "gemini":
        headers = {"x-goog-api-key": key}
        url = base + "/models"
    else:
        if key:
            headers["Authorization"] = "Bearer " + key
        url = base + "/models"
    try:
        response = httpx.get(
            url, headers=headers, timeout=httpx.Timeout(15.0, connect=8.0),
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        return {"ok": False, "error": "Provider validation request failed: " + type(exc).__name__}
    if response.status_code in (401, 403):
        return {"ok": False, "authenticated": False,
                "error": "Provider rejected this key or account access."}
    if response.status_code in (404, 405):
        return {"ok": True, "authenticated": None, "model_verified": False,
                "status": "model_listing_unsupported",
                "note": "The provider does not expose a compatible model-list endpoint. The model must be verified by a real request."}
    if response.status_code >= 400:
        return {"ok": False, "error": f"Provider returned HTTP {response.status_code}."}
    try:
        data = response.json()
    except ValueError:
        return {"ok": False, "error": "Provider returned malformed model-list data."}
    rows = data.get("models", []) if kind == "gemini" else data.get("data", [])
    ids = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        identifier = row.get("name") if kind == "gemini" else row.get("id")
        if isinstance(identifier, str) and identifier.strip():
            identifier = identifier.strip()
            if identifier.startswith("models/"):
                identifier = identifier[len("models/"):]
            ids.add(identifier)
    if ids:
        found = model in ids
        return {"ok": found, "authenticated": True, "model_verified": found,
                "model": model, "available_model_count": len(ids),
                "error": None if found else "The selected model was not listed for this account."}
    return {"ok": True, "authenticated": True, "model_verified": False,
            "status": "model_unverified",
            "note": "The key was accepted, but the provider returned no model IDs."}


def recommended_model(models: list[str]) -> str:
    """Choose a sensible general-purpose default, never an embedding/audio model."""
    if not models:
        return ""
    excluded = ("embed", "embedding", "moderation", "whisper", "tts", "speech",
                "rerank", "image", "vision", "audio", "transcribe")
    candidates = [m for m in models if not any(word in m.lower() for word in excluded)]
    if not candidates:
        candidates = list(models)
    def score(model: str) -> tuple[int, int, str]:
        name = model.lower()
        points = 0
        for word, weight in (("reason", 8), ("thinking", 8), ("opus", 7),
                             ("sonnet", 6), ("gpt-4", 6), ("gpt-5", 7),
                             ("70b", 6), ("72b", 6), ("deepseek-r1", 7),
                             ("deepseek-v3", 6), ("qwen", 3), ("llama-3.3", 5),
                             ("pro", 2), ("flash", 1), ("mini", -2), ("nano", -3)):
            if word in name:
                points += weight
        return (points, -len(model), model)
    return max(candidates, key=score)


def setup(vault: dict, passphrase: str) -> bool:
    print("\nLet's connect AllanVA to your AI account.")
    print("Choose where you got your API key. You only need to paste the key.")
    for index, (label, _, _) in enumerate(PROVIDER_CHOICES, 1):
        print(f"  {index}. {label}")
    try:
        choice = input("Choose a provider number: ").strip()
        if not choice.isdigit() or not 1 <= int(choice) <= len(PROVIDER_CHOICES):
            print("Please choose one of the numbers shown.")
            return False
        provider, preset_url, kind = PROVIDER_CHOICES[int(choice) - 1]
        if preset_url:
            base = preset_url
        else:
            provider = input("Provider name: ").strip() or "Custom provider"
            base = input("Provider API address (HTTPS): ").strip()
        if not valid_base_url(base):
            print("That address is not valid. Please use the HTTPS address from your provider.")
            return False
        local_endpoint = urlparse(base).scheme == "http" and valid_base_url(base)
        key = getpass.getpass(
            "Local endpoint API key (press Enter if not required): " if local_endpoint
            else "Paste your API key (it will stay hidden): "
        ).strip()
        if not key and not local_endpoint:
            print("No API key entered. Nothing was changed.")
            return False

        print("\nChecking the key and finding available AI models...")
        try:
            models = discover_models(base, key) if kind == "openai_compat" else []
        except ProviderSetupError as exc:
            print(str(exc))
            return False
        if models:
            suggestion = recommended_model(models)
            shown = models[:12]
            if suggestion not in shown:
                shown[-1] = suggestion
            shown = list(dict.fromkeys(shown))
            print("\nModels available on this account:")
            for index, model_id in enumerate(shown, 1):
                marker = "  (recommended)" if model_id == suggestion else ""
                print(f"  {index}. {model_id}{marker}")
            default_index = shown.index(suggestion) + 1
            selected = input(f"Choose a model number, or press Enter for recommended ({default_index}): ").strip()
            if not selected:
                model = suggestion
            elif selected.isdigit() and 1 <= int(selected) <= len(shown):
                model = shown[int(selected) - 1]
            else:
                print("Please choose a listed number.")
                return False
        else:
            if kind == "anthropic":
                print("Claude native API selected. Enter the exact model ID enabled for your Anthropic account.")
            elif kind == "gemini":
                print("Gemini native API selected. Enter the exact model ID enabled for your Google AI account.")
            else:
                print("AllanVA couldn't list models automatically. This can happen with some providers.")
            model = input("Enter the model name shown in your provider account: ").strip()
            if not model:
                print("No model selected. Nothing was changed.")
                return False

        candidate = dict(vault)
        profile = {"label": provider, "base_url": base, "model": model, "api_key": key, "kind": kind}
        profiles = provider_profiles(candidate)
        slug = provider_slug(provider)
        profiles[slug] = profile
        candidate["providers"] = profiles
        candidate["active_provider"] = slug
        candidate["provider"] = profile
        try:
            save_vault(candidate, passphrase)
        except Exception as exc:
            print(f"Couldn't save the encrypted key. Your previous settings were not changed. {exc}")
            return False
        vault.clear()
        vault.update(candidate)
        print("\nAll set. Your API key is encrypted on this device and hidden.")
        print("You can now chat with AllanVA. Provider usage may cost money under your provider's plan.")
        return True
    except (EOFError, KeyboardInterrupt):
        print("\nSetup cancelled. Your existing settings were not changed.")
        return False


def approve_action(action: str) -> bool:
    print("\nALLANVA ACTION APPROVAL REQUIRED")
    print(action)
    print("Review the exact operation above. Declining means it will not run.")
    return input("Type YES to approve this exact action: ").strip() == "YES"

def main():
    vault_session = {}
    try:
        vault = load_vault(vault_session)
    except Exception as exc:
        print(f"Vault error: {exc}")
        vault_session.clear()
        return 2
    profiles = provider_profiles(vault)
    active = active_provider_name(vault, profiles)
    if not profiles:
        print("Let's connect your AI account first.")
        if not setup(vault, vault_session.get("passphrase", "")):
            return 1
        profiles = provider_profiles(vault)
        active = active_provider_name(vault, profiles)
    if not profiles or active not in profiles:
        print("Run AllanVA again after completing provider setup.")
        return 1
    vault["provider"] = profiles[active]
    try:
        nexus_config.configure_byok(vault["provider"], profiles, active)
    except Exception as exc:
        print(f"BYOK bridge error: {exc}")
        return 1
    memory = Memory()
    agent = Agent(vault["provider"], memory, approval_callback=approve_action)
    print("\nAllanVA is ready. Type a message to begin, or /help for more options.")
    try:
        while True:
            try:
                line = input("\nYou > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nAllanVA session ended.")
                break
            if not line:
                continue
            if line == "/exit":
                break
            if line == "/help":
                print("/setup  change BYOK provider or keys\n/provider  list saved BYOK profiles\n/provider validate  check active key and model access without sending a chat prompt\n/provider switch LABEL  switch active encrypted profile\n/provider limit TOKENS  set daily token cap for active profile (0 = unlimited)\n/vision model [MODEL_ID|reset]  choose a separate vision model for the active BYOK profile\n/usage  show token usage and active daily limit\n/runs  list saved agent runs\n/resume RUN_ID  safely continue a saved run without repeating uncertain actions\n/remind list | add TITLE | ISO8601 | delete ID | dispatch | export [PATH]  manage local reminders and export calendar events\n/browser status | allow DOMAIN | remove DOMAIN  configure explicit browser domain allow-list\n/status  show runtime and registered capability status\n/doctor  run local diagnostics\n/security  scan AllanVA source and vault permissions for security issues\n/brief  show device and project briefing\n/search QUERY  search the web with Tavily\n/plan TASK  generate a task plan\n/tools  list available AI tools and permission levels\n/project  ask AllanVA to inspect the current workspace project\n/check OPERATION  run a fixed workspace check (python_version, git_status, git_diff_stat, git_log, python_compile, python_tests)\n/audit  show recent tool execution events\n/workspace  show scoped workspace\n/memory  list saved notes\n/memory embeddings status | on MODEL_ID | backfill [COUNT] | off  manage optional semantic memory (off by default)\n/remember TEXT  save a memory note\n/forget ID  delete a memory note\n/clear  clear local conversation history\n/exit  quit")
                continue
            if line == "/project":
                try:
                    print("\nAllanVA > " + agent.ask(
                        "Inspect the current project in the dedicated AllanVA workspace. "
                        "Summarize its structure, languages, key manifests and likely entry points. "
                        "Do not modify any files."
                    ))
                except Exception as exc:
                    print(f"Project inspection error: {exc}")
                continue
            if line == "/tools":
                if agent.tools._nexus_load_error:
                    print("NEXUS tools unavailable: " + agent.tools._nexus_load_error)
                for item in agent.tools.descriptions:
                    print(f"{item['name']} | risk={item['risk']} | approval={item['approval']}")
                continue
            if line == "/vision model":
                current = vault.get("provider", {})
                print("Vision model: " + str(current.get("vision_model") or current.get("model") or "not configured"))
                print("The main chat model is used when no separate vision model is set.")
                continue
            if line.startswith("/vision model "):
                requested = line[len("/vision model "):].strip()
                try:
                    profiles = {
                        name: dict(profile)
                        for name, profile in provider_profiles(vault).items()
                    }
                    active_name = active_provider_name(vault, profiles)
                    if not active_name:
                        raise ValueError("No active BYOK profile is configured.")
                    if requested.lower() == "reset":
                        profiles[active_name]["vision_model"] = ""
                        message = "Vision model reset to the main chat model."
                    else:
                        candidate_profile = dict(profiles[active_name])
                        candidate_profile["model"] = requested
                        validation = validate_provider_profile(candidate_profile)
                        if not validation.get("ok"):
                            raise ValueError(validation.get("error") or "Vision model validation failed.")
                        profiles[active_name]["vision_model"] = requested
                        message = "Vision model set to " + requested + "."
                        if not validation.get("model_verified", True):
                            message += " The provider did not verify the model ID; a real vision request will confirm support."
                    candidate = dict(vault)
                    candidate["providers"] = profiles
                    candidate["active_provider"] = active_name
                    candidate["provider"] = profiles[active_name]
                    save_vault(candidate, vault_session.get("passphrase"))
                    vault.clear()
                    vault.update(candidate)
                    nexus_config.configure_byok(vault["provider"], profiles, active_name)
                    print(message)
                except Exception as exc:
                    print("Could not update vision model: " + str(exc))
                continue
            if line == "/provider":
                current = vault.get("provider", {})
                active = active_provider_name(vault)
                available = ", ".join(sorted(provider_profiles(vault)))
                print(f"Active: {active or 'none'} | Model: {current.get('model', 'unknown')} | Endpoint: {current.get('base_url', 'unknown')}")
                print("Saved BYOK profiles: " + (available or "none"))
                print("Daily token limit: " + str(current.get("daily_token_limit", 0) or "unlimited"))
                print("API keys remain encrypted and hidden. Add another profile with /setup.")
                continue
            if line == "/provider validate":
                try:
                    current = vault.get("provider", {})
                    print(json.dumps(validate_provider_profile(current), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print("Provider validation error: " + str(exc))
                continue
            if line.startswith("/provider limit "):
                raw_limit = line[len("/provider limit "):].strip()
                try:
                    if not raw_limit.isdigit():
                        raise ValueError("Use a whole number of tokens. Use 0 for unlimited.")
                    limit = int(raw_limit)
                    if not 0 <= limit <= 10_000_000:
                        raise ValueError("Limit must be between 0 and 10000000 tokens.")
                    profiles = {
                        name: dict(profile)
                        for name, profile in provider_profiles(vault).items()
                    }
                    active = active_provider_name(vault, profiles)
                    if not active:
                        raise ValueError("No active provider profile is configured.")
                    profiles[active]["daily_token_limit"] = limit
                    candidate = dict(vault)
                    candidate["providers"] = profiles
                    candidate["active_provider"] = active
                    candidate["provider"] = profiles[active]
                    save_vault(candidate, vault_session.get("passphrase"))
                    vault.clear()
                    vault.update(candidate)
                    nexus_config.configure_byok(vault["provider"], profiles, active)
                    agent = Agent(vault["provider"], memory, approval_callback=approve_action)
                    print("Daily token limit set to " + (f"{limit:,}" if limit else "unlimited") + ".")
                except Exception as exc:
                    print("Could not update provider limit: " + str(exc))
                continue
            if line == "/usage":
                try:
                    from nexus import router as nexus_router
                    active = active_provider_name(vault)
                    print(json.dumps({
                        "active_profile": active,
                        "today": nexus_router.usage_limit_status(active),
                        "all_time": nexus_router.usage_summary(10),
                    }, indent=2, ensure_ascii=False))
                except Exception as exc:
                    print("Usage report error: " + str(exc))
                continue
            if line.startswith("/provider switch "):
                target_label = line[len("/provider switch "):].strip()
                try:
                    profiles = provider_profiles(vault)
                    target = provider_slug(target_label)
                    if target not in profiles:
                        print("No saved BYOK profile named '" + target + "'. Use /provider to list profiles.")
                    else:
                        candidate = dict(vault)
                        candidate["providers"] = profiles
                        candidate["active_provider"] = target
                        candidate["provider"] = profiles[target]
                        save_vault(candidate, vault_session.get("passphrase"))
                        vault.clear()
                        vault.update(candidate)
                        nexus_config.configure_byok(vault["provider"], profiles, target)
                        agent = Agent(vault["provider"], memory, approval_callback=approve_action)
                        print("Active BYOK provider switched to " + target + ".")
                except Exception as exc:
                    print(f"Provider switch failed: {exc}")
                continue
            if line == "/runs":
                print(json.dumps(memory.list_agent_runs(), indent=2, ensure_ascii=False))
                continue
            if line.startswith("/resume "):
                run_id = line[len("/resume "):].strip()
                if not run_id or len(run_id) > 32:
                    print("Usage: /resume RUN_ID")
                else:
                    try:
                        print("\\nAllanVA > " + agent.resume(run_id))
                    except Exception as exc:
                        print("Resume error: " + str(exc))
                continue
            if line.startswith("/remind export"):
                parts = line.split(maxsplit=2)
                from nexus.reminders import export_reminders_ics
                try:
                    result = export_reminders_ics(parts[2] if len(parts) > 2 else None)
                    print(json.dumps(result, indent=2))
                except Exception as exc:
                    print("Reminder export error: " + str(exc))
                continue
            if line.startswith("/remind"):
                try:
                    from nexus import reminders as reminder_tools
                    if line == "/remind" or line == "/remind list":
                        print(json.dumps(reminder_tools.list_reminders(), indent=2, ensure_ascii=False))
                    elif line.startswith("/remind add "):
                        payload = line[len("/remind add "):]
                        if "|" not in payload:
                            print('Usage: /remind add "Title" | 2027-01-02T09:00:00+05:30')
                        else:
                            raw_title, due_at = payload.split("|", 1)
                            title_parts = shlex.split(raw_title.strip())
                            title = " ".join(title_parts)
                            created = reminder_tools.add_reminder(title, due_at.strip())
                            created["scheduler"] = reminder_tools.schedule_reminders()
                            created["delivery_note"] = "Best-effort Android JobScheduler polling every 15 minutes, not an exact alarm."
                            print(json.dumps(created, indent=2, ensure_ascii=False))
                    elif line.startswith("/remind delete "):
                        reminder_id = int(line[len("/remind delete "):].strip())
                        result = reminder_tools.delete_reminder(reminder_id)
                        if result.get("ok"):
                            result["scheduler"] = (reminder_tools.schedule_reminders()
                                if reminder_tools.list_reminders(1)["count"]
                                else reminder_tools.cancel_reminder_schedule())
                        print(json.dumps(result, indent=2, ensure_ascii=False))
                    elif line == "/remind dispatch":
                        print(json.dumps(reminder_tools.dispatch_due(), indent=2, ensure_ascii=False))
                    else:
                        print('Usage: /remind list | add "Title" | ISO8601 | delete ID | dispatch')
                except Exception as exc:
                    print("Reminder error: " + str(exc))
                continue
            if line.startswith("/browser"):
                parts = line.split()
                try:
                    from nexus import browser as browser_tools
                    if len(parts) == 1 or (len(parts) > 1 and parts[1] == "status"):
                        print(json.dumps(browser_tools.browser_status(), indent=2, ensure_ascii=False))
                    elif len(parts) == 3 and parts[1] == "allow":
                        print(json.dumps(browser_tools.update_allowlist(parts[2], True), indent=2, ensure_ascii=False))
                        print("Only this exact HTTPS hostname is allowed. Subresources on other hosts will be blocked.")
                    elif len(parts) == 3 and parts[1] in {"remove", "deny"}:
                        print(json.dumps(browser_tools.update_allowlist(parts[2], False), indent=2, ensure_ascii=False))
                    else:
                        print("Usage: /browser status | allow DOMAIN | remove DOMAIN")
                except Exception as exc:
                    print("Browser setup error: " + str(exc))
                continue
            if line == "/status":
                try:
                    from nexus import tools as nexus_tools
                    import os
                    print(f"AllanVA 0.8.0 | BYOK active | NEXUS tools: {len(nexus_tools.TOOLS)} | AllanVA tools: {len(agent.tools._handlers)}")
                    print(f"Termux prefix: {os.environ.get('PREFIX', 'not detected')}")
                    print(f"Workspace: {agent.tools.workspace}")
                    print(f"NEXUS registry: {'available' if not agent.tools._nexus_load_error else agent.tools._nexus_load_error}")
                except Exception as exc:
                    print(f"Status error: {exc}")
                continue
            if line == "/doctor":
                try:
                    from nexus.doctor import run_diagnostics
                    print(json.dumps(run_diagnostics(), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Diagnostics error: {exc}")
                continue
            if line == "/security":
                try:
                    from nexus.security_scan import scan_repository
                    print(json.dumps(scan_repository(), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Security scan error: {exc}")
                continue
            if line == "/brief":
                try:
                    from nexus.briefing import get_briefing
                    print(json.dumps(get_briefing(), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Briefing error: {exc}")
                continue
            if line == "/rescan":
                try:
                    from nexus.indexer import scan
                    scan()
                    print("Phone file index rescan completed.")
                except Exception as exc:
                    print(f"Rescan error: {exc}")
                continue
            if line.startswith("/voice session"):
                try:
                    from nexus.voice import run_session
                    parts = line.split()
                    turns = int(parts[2]) if len(parts) > 2 else 10
                    print("Foreground voice session. Each turn opens the Android speech dialog.")
                    print("Say 'stop listening' to end, or press Ctrl+C. No background listening.")
                    from nexus.termux_api import speak
                    result = run_session(
                        max_turns=turns,
                        ask=agent.ask,
                        speak=speak,
                    )
                    print(json.dumps(result, indent=2, ensure_ascii=False))
                except (ValueError, IndexError):
                    print("Usage: /voice session [1-20 turns]")
                except Exception as exc:
                    print("Voice session error: " + str(exc))
                continue
            if line == "/voice":
                try:
                    from nexus.voice import listen_once
                    print("Listening via Termux:API...")
                    result = listen_once()
                    if not result.get("ok"):
                        print(json.dumps(result, indent=2, ensure_ascii=False))
                    else:
                        transcript = result.get("transcript", "")
                        print("Transcript: " + transcript)
                        if transcript:
                            print("\\nAllanVA > " + agent.ask(transcript))
                except Exception as exc:
                    print(f"Voice error: {exc}")
                continue
            if line.startswith("/say "):
                try:
                    from nexus.termux_api import speak
                    print(json.dumps(speak(line[5:].strip()), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Speech error: {exc}")
                continue
            if line == "/routines":
                try:
                    from nexus.automations import list_routines
                    print(json.dumps(list_routines(), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Routine error: {exc}")
                continue
            if line == "/sessions":
                try:
                    from nexus.memory import list_sessions
                    print(json.dumps(list_sessions(limit=15), indent=2, ensure_ascii=False))
                except Exception as exc:
                    print(f"Session error: {exc}")
                continue
            if line == "/schedule" or line.startswith("/schedule "):
                try:
                    from nexus.scheduler import manage_schedule
                    parts = line.split()
                    action = parts[1].lower() if len(parts) > 1 else "status"
                    if action == "diagnostics":
                        if len(parts) != 3:
                            print("Usage: /schedule diagnostics MINUTES (minimum 15)")
                        else:
                            result = manage_schedule({"action": "schedule", "interval_minutes": int(parts[2]), "persisted": False})
                            print(json.dumps(result, indent=2, ensure_ascii=False))
                    elif action in {"status", "logs", "cancel"}:
                        print(json.dumps(manage_schedule({"action": action}), indent=2, ensure_ascii=False))
                    else:
                        print("Usage: /schedule status | logs | cancel | diagnostics MINUTES")
                except Exception as exc:
                    print(f"Schedule error: {exc}")
                continue
            if line.startswith("/memory embeddings"):
                parts = line.split(maxsplit=3)
                action = parts[2].lower() if len(parts) > 2 else "status"
                try:
                    if action == "on":
                        if len(parts) < 4 or not parts[3].strip():
                            print("Usage: /memory embeddings on MODEL_ID")
                            print("This sends older redacted conversation turns and search queries to your configured embedding provider.")
                        else:
                            from nexus import router as nexus_router
                            active_name = active_provider_name(vault)
                            cfg = nexus_router.provider_configs().get(active_name, {})
                            if cfg.get("kind") not in {"openai_compat", "gemini"}:
                                print("The active provider has no supported embeddings endpoint. Switch to an OpenAI-compatible or Gemini provider.")
                            else:
                                state = memory.set_embeddings(True, parts[3].strip(), active_name)
                                print(json.dumps(state, indent=2, ensure_ascii=False))
                                print("Embedding memory enabled. Remote embedding calls may incur provider charges.")
                    elif action == "off":
                        print(json.dumps(memory.set_embeddings(False), indent=2, ensure_ascii=False))
                        print("Embedding memory disabled and stored vectors cleared. Conversation text remains.")
                    elif action == "status":
                        print(json.dumps(memory.embedding_settings(), indent=2, ensure_ascii=False))
                    elif action == "backfill":
                        limit = 120
                        if len(parts) > 3:
                            if not parts[3].isdigit():
                                raise ValueError("Backfill count must be a whole number from 1 to 500.")
                            limit = int(parts[3])
                        print("Backfill sends older conversation turns to your selected embedding provider and may incur charges.")
                        print(json.dumps(agent.backfill_vector_memory(limit), indent=2, ensure_ascii=False))
                    else:
                        print("Usage: /memory embeddings on MODEL_ID | backfill [1-500] | off | status")
                except Exception as exc:
                    print("Embedding memory error: " + str(exc))
                continue
            if line == "/memory":
                notes = memory.saved_notes()
                if not notes:
                    print("No saved memory notes.")
                for note_id, note, created in notes:
                    print(f"{note_id} | {created} | {note}")
                continue
            if line.startswith("/remember "):
                try:
                    note_id = memory.add_note(line[10:])
                    print(f"Saved memory note #{note_id}.")
                except ValueError as exc:
                    print(f"Memory error: {exc}")
                continue
            if line.startswith("/forget "):
                try:
                    note_id = int(line[8:].strip())
                    print("Memory note deleted." if memory.delete_note(note_id) else "No note with that ID.")
                except ValueError:
                    print("Usage: /forget ID")
                continue
            if line == "/workspace":
                print("Workspace: " + str(agent.tools.workspace))
                print("AI file access is confined to this directory. Writes require typing YES.")
                continue
            if line == "/audit":
                events = memory.recent_tool_events()
                if not events:
                    print("No tool events recorded.")
                for name, outcome, created in events:
                    print(f"{created} | {name} | {outcome}")
                continue
            if line == "/setup":
                if setup(vault, vault_session.get("passphrase", "")):
                    profiles = provider_profiles(vault)
                    active = active_provider_name(vault, profiles)
                    nexus_config.configure_byok(vault["provider"], profiles, active)
                    agent = Agent(vault["provider"], memory, approval_callback=approve_action)
                continue
            if line == "/clear":
                confirm = input("Delete local conversation history? Type CLEAR: ")
                if confirm == "CLEAR":
                    memory.clear()
                    print("Conversation history cleared.")
                continue
            if line.startswith("/check "):
                operation = line[7:].strip()
                try:
                    result = agent.tools.execute("run_workspace_check", json.dumps({"operation": operation}))
                    if not result.get("approved", True):
                        print("Workspace check declined.")
                    else:
                        memory.record_tool_event("run_workspace_check", "success" if result.get("returncode") == 0 else "error",
                                                 {"operation": operation, "returncode": result.get("returncode"),
                                                  "timed_out": result.get("timed_out", False)})
                        print()
                        print(f"Operation: {operation}")
                        print(f"Exit code: {result.get('returncode')}")
                        if result.get("stdout"):
                            print(result["stdout"])
                        if result.get("stderr"):
                            print("STDERR:")
                            print(result["stderr"])
                        if result.get("timed_out"):
                            print("Operation timed out after 30 seconds.")
                except Exception as exc:
                    print(f"Check error: {exc}")
                continue
            if line.startswith("/search "):
                try:
                    results = search_web(line[8:].strip(), vault.get("tavily_api_key",""))
                    for i, item in enumerate(results, 1):
                        print(f"\n[{i}] {item['title']}\n{item['url']}\n{item['content'][:1200]}")
                except Exception as exc:
                    print(f"Search error: {exc}")
                continue
            if line.startswith("/plan "):
                try:
                    print("\nAllanVA > " + agent.plan(line[6:].strip()))
                except Exception as exc:
                    print(f"Planning error: {exc}")
                continue
            try:
                print("\nAllanVA > ", end="", flush=True)
                answer = agent.ask(
                    line,
                    on_delta=lambda chunk: print(chunk, end="", flush=True),
                )
                # Streaming callbacks print each text delta as it arrives. Native
                # providers without a streaming adapter return a complete answer.
                if not getattr(agent.client, "supports_streaming", False):
                    print(answer, end="")
                print()
            except Exception as exc:
                print()
                print(f"AI error: {exc}")
    finally:
        memory.close()
        vault_session.clear()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())