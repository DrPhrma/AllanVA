"""Termux command-line interface for AllanVA."""
from __future__ import annotations
import getpass
import json
import re
from urllib.parse import urlparse
from .security import load_vault, save_vault
from .memory import Memory
from .agent import Agent
from .research import search_web
from nexus import config as nexus_config

def valid_base_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc) and not parsed.username and not parsed.password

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

def setup(vault: dict, passphrase: str) -> bool:
    print("\nBYOK setup. No AllanVA developer keys or fallback credentials are used.")
    provider = input("Provider label (e.g. Groq, OpenAI, compatible endpoint): ").strip()
    base = input("API base URL (HTTPS, e.g. https://api.groq.com/openai/v1): ").strip()
    if not valid_base_url(base):
        print("Rejected: use a valid HTTPS API URL.")
        return False
    model = input("Model ID: ").strip()
    key = getpass.getpass("Provider API key (hidden): ").strip()
    if not provider or not model or not key:
        print("Setup cancelled: provider, model and key are required.")
        return False
    tavily = getpass.getpass("Tavily API key (hidden, Enter to keep current): ").strip()
    candidate = dict(vault)
    profile = {"label": provider, "base_url": base, "model": model, "api_key": key}
    profiles = provider_profiles(candidate)
    slug = provider_slug(provider)
    profiles[slug] = profile
    candidate["providers"] = profiles
    candidate["active_provider"] = slug
    candidate["provider"] = profile
    if tavily:
        candidate["tavily_api_key"] = tavily
    try:
        save_vault(candidate, passphrase)
    except Exception as exc:
        print(f"Vault update failed. Existing credentials were not changed: {exc}")
        return False
    vault.clear()
    vault.update(candidate)
    print(f"Encrypted BYOK profile '{slug}' saved and activated.")
    return True


def approve_action(action: str) -> bool:
    print("\nALLANVA ACTION APPROVAL REQUIRED")
    print(action)
    print("Review the exact operation above. Declining means it will not run.")
    return input("Type YES to approve this exact action: ").strip() == "YES"

def main():
    try:
        vault = load_vault()
    except Exception as exc:
        print(f"Vault error: {exc}")
        return 2
    profiles = provider_profiles(vault)
    active = active_provider_name(vault, profiles)
    if not profiles:
        print("No AI provider configured yet.")
        p = getpass.getpass("Vault passphrase to save setup: ")
        if not setup(vault, p):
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
    print("\nAllanVA 0.8.0 | NEXUS capability port | Termux runtime | BYOK")
    print("Commands: /help /setup /search QUERY /plan TASK /tools /audit /workspace /check OPERATION /memory /remember TEXT /forget ID /clear /exit")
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
                print("/setup  change BYOK provider or keys\n/provider  list saved BYOK profiles\n/provider switch LABEL  switch active encrypted profile\n/status  show runtime and registered capability status\n/doctor  run local diagnostics\n/security  scan AllanVA source and vault permissions for security issues\n/brief  show device and project briefing\n/search QUERY  search the web with Tavily\n/plan TASK  generate a task plan\n/tools  list available AI tools and permission levels\n/project  ask AllanVA to inspect the current workspace project\n/check OPERATION  run a fixed workspace check (python_version, git_status, git_diff_stat, git_log, python_compile, python_tests)\n/audit  show recent tool execution events\n/workspace  show scoped workspace\n/memory  list saved notes\n/remember TEXT  save a memory note\n/forget ID  delete a memory note\n/clear  clear local conversation history\n/exit  quit")
                continue
            if line == "/project":
                try:
                    print("\\nAllanVA > " + agent.ask(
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
            if line == "/provider":
                current = vault.get("provider", {})
                active = active_provider_name(vault)
                available = ", ".join(sorted(provider_profiles(vault)))
                print(f"Active: {active or 'none'} | Model: {current.get('model', 'unknown')} | Endpoint: {current.get('base_url', 'unknown')}")
                print("Saved BYOK profiles: " + (available or "none"))
                print("API keys remain encrypted and hidden. Add another profile with /setup.")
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
                        save_vault(candidate)
                        vault.clear()
                        vault.update(candidate)
                        nexus_config.configure_byok(vault["provider"], profiles, target)
                        agent = Agent(vault["provider"], memory, approval_callback=approve_action)
                        print("Active BYOK provider switched to " + target + ".")
                except Exception as exc:
                    print(f"Provider switch failed: {exc}")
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
                p = getpass.getpass("Vault passphrase to save setup: ")
                if setup(vault, p):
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
                print("\nAllanVA > " + agent.ask(line))
            except Exception as exc:
                print(f"AI error: {exc}")
    finally:
        memory.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
