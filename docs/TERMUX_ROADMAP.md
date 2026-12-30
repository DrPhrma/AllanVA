# AllanVA Termux-first build plan

This is the full capability baseline adapted from the earlier NEXUS specification. AllanVA is a separate implementation, not a code copy.

## Capability specification

1. Core reasoning and conversational orchestration
2. Provider adapters and BYOK configuration
3. Local, user-controlled memory
4. Task decomposition, plans and checkpoints
5. Tool registry with schemas, permissions and audit events
6. Termux environment detection and safe terminal integration
7. Workspace-scoped file and folder operations
8. Web search and source-grounded research through Tavily
9. Coding workspace support, tests and Git workflows
10. Android app discovery and control through consented bridges
11. Voice input/output
12. Automation and scheduled tasks
13. Diagnostics, health checks and recovery
14. Security monitoring, secret scanning and suspicious-file alerts
15. Modular provider/tool/plugin architecture
16. Cancellation, timeouts, retries and graceful error handling

## Delivery order and status

- Phase 1: BYOK, chat, encrypted local vault, SQLite history, planning, Tavily search. Implemented.
- Phase 2: model function calling, allow-listed tool registry, read-only tools and tool audit log. Implemented.
- Phase 3 foundation: dedicated workspace, scoped listing/reading, approval-gated text writes and path/symlink boundary checks. Implemented.
- User-controlled memory notes with list/add/delete commands and reference-only prompt injection. Implemented.
- Phase 3 coding foundation: fixed workspace checks for Python version, Git status/diff/log, compile and unit tests. Compilation and tests require per-run approval. No arbitrary shell or user-supplied command arguments.
- Phase 4: voice in Termux, optional Android bridge, consented app/device actions.
- Phase 5: automation, background worker, security watcher, reliability and expanded tests.
- Phase 6: only after Termux is stable, Android companion and default-assistant integration.

## Safety and quality rules

- Never ship developer API keys or a fallback key.
- Never store API keys as plaintext.
- Never run arbitrary shell commands. Any future command runner must use a command allow-list and explicit per-action approval.
- File tools are confined to the dedicated workspace. No arbitrary home-directory access.
- Writes require an interactive approval for every action.
- Destructive or externally visible actions require confirmation.
- Android actions require relevant Android permission and user consent.
- Every capability must have tests and a clear status: implemented, experimental or planned.
- No fake success messages, hidden background activity or claims that Android permits actions it does not.
- Local data remains local by default. External provider/search calls are visible and attributable.
