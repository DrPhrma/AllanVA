"""Termux command-line interface for AllanVA."""
from __future__ import annotations
import getpass
import json
from urllib.parse import urlparse
from .security import load_vault, save_vault
from .memory import Memory
from .agent import Agent
from .research import search_web
from nexus import config as nexus_config

def valid_base_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc) and not parsed.username and not parsed.password

def setup(vault: dict, passphrase: str):
    print("\nBYOK setup. No AllanVA developer keys or fallback credentials are used.")
    provider = input("Provider label (e.g. Groq, OpenAI, compatible endpoint): ").strip()
    base = input("API base URL (HTTPS, e.g. https://api.groq.com/openai/v1): ").strip()
    if not valid_base_url(base):
        print("Rejected: use a valid HTTPS API base URL.")
        return
    model = input("Model ID: ").strip()
    key = getpass.getpass("Provider API key (hidden): ").strip()
    if not provider or not model or not key:
        print("Setup cancelled: provider, model and key are required.")
        return
    tavily = getpass.getpass("Tavily API key (hidden, Enter to skip): ").strip()
    vault["provider"] = {"label":provider, "base_url":base, "model":model, "api_key":key}
    if tavily:
        vault["tavily_api_key"] = tavily
    save_vault(vault, passphrase)
    print("Encrypted local configuration saved.")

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
    if not vault.get("provider"):
        print("No AI provider configured yet.")
        p = getpass.getpass("Vault passphrase to save setup: ")
        setup(vault, p)
    if not vault.get("provider"):
        print("Run allanva again after completing setup.")
        return 1
    try:
        nexus_config.configure_byok(vault["provider"])
    except Exception as exc:
        print(f"BYOK bridge error: {exc}")
        return 1
    memory = Memory()
    agent = Agent(vault["provider"], memory, approval_callback=approve_action)
    print("\nAllanVA 0.6.0 | NEXUS capability port | Termux runtime | BYOK")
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
                print("/setup  change BYOK provider or keys\n/provider  show configured BYOK provider without key\n/status  show runtime and registered capability status\n/doctor  run local diagnostics\n/brief  show device and project briefing\n/search QUERY  search the web with Tavily\n/plan TASK  generate a task plan\n/tools  list available AI tools and permission levels\n/check OPERATION  run a fixed workspace check (python_version, git_status, git_diff_stat, git_log, python_compile, python_tests)\n/audit  show recent tool execution events\n/workspace  show scoped workspace\n/memory  list saved notes\n/remember TEXT  save a memory note\n/forget ID  delete a memory note\n/clear  clear local conversation history\n/exit  quit")
                continue
            if line == "/tools":
                if agent.tools._nexus_load_error:
                    print("NEXUS tools unavailable: " + agent.tools._nexus_load_error)
                for item in agent.tools.descriptions:
                    print(f"{item['name']} | risk={item['risk']} | approval={item['approval']}")
                continue
            if line == "/provider":
                p = vault.get("provider", {})
                print(f"Provider: {p.get('label', 'configured')} | Model: {p.get('model', 'unknown')} | Endpoint: {p.get('base_url', 'unknown')} | API key: configured in encrypted vault (hidden)")
                continue
            if line == "/status":
                try:
                    from nexus import tools as nexus_tools
                    import os
                    print(f"AllanVA 0.6.0 | BYOK active | NEXUS tools: {len(nexus_tools.TOOLS)} | AllanVA tools: {len(agent.tools._handlers)}")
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
                setup(vault, p)
                if vault.get("provider"):
                    nexus_config.configure_byok(vault["provider"])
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
