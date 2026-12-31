# AllanVA Termux-first completion plan

The current priority is to complete the Termux runtime before beginning Android companion or default-assistant work. Full end-to-end phone testing is reserved for the final acceptance pass. CI syntax and unit checks still run as a development quality gate.

## Capability baseline

1. Core reasoning and conversational orchestration
2. BYOK provider configuration and encrypted local credential storage
3. Local, user-controlled memory, notes and sessions
4. Task decomposition, plans, routines and briefings
5. Tool registry with schemas, permissions and audit events
6. Termux environment detection, terminal and coding tools
7. File indexing, scoped file operations, PDF reading and OCR
8. Web search, crawling, URL reading and source-grounded research
9. Git workflows, code checks and developer utilities
10. Android app discovery and consented actions through Termux bridges
11. Voice input and output
12. Automation routines and scheduling
13. Diagnostics, health checks and recovery
14. Security monitoring, secret scanning and suspicious-file alerts
15. Modular tool/provider architecture
16. Cancellation, timeouts, retries and graceful error handling

## Current implementation status

- BYOK chat, encrypted vault, SQLite history and planning: implemented.
- Tavily search and NEXUS research tools: integrated.
- NEXUS modules: 45 Python modules copied into the AllanVA repository and registered with the AllanVA agent.
- BYOK bridge: NEXUS provider/router reads the decrypted AllanVA vault configuration in memory. Legacy plaintext provider-key loading is disabled.
- Tool registry: AllanVA and NEXUS tools are exposed together.
- File management: NEXUS allowed-root and confirmation gates are retained.
- Shell/Python execution: available through NEXUS with an additional AllanVA per-action approval.
- Local memory: AllanVA notes plus NEXUS reference memory are included in agent context.
- CLI: setup, provider status, diagnostics, briefing, search, planning, tools, workspace checks, file-index rescan, voice input, speech output, routines, sessions and scheduled-diagnostics commands.
- Routine lifecycle: save, list, run, disable and delete; deleting a routine preserves its execution history.
- Background automation: Termux JobScheduler integration for fixed read-only diagnostics plus the local repository secret/permission scan. Arbitrary shell/Python routines are not scheduled unattended.
- Termux setup helper: installs core Python dependencies and optional local binaries through Termux packages.
- Security watcher: GitHub workflow ported; local `/security` scan checks repository text files for common credential formats and verifies AllanVA vault permissions. It reports file/line only and never prints matched values.
- Unit and compile checks: run in GitHub Actions after commits.
- Workspace coding discovery: bounded project inspection and literal source search are implemented, scoped to the dedicated AllanVA workspace; likely secret files and symlinks are excluded.
- Coding workflow: the agent is instructed to inspect, search, read relevant files, request approval for focused writes, and run approved Python compile/tests. Git status/diff/log checks remain fixed operations within the workspace.

## Remaining Termux completion work

1. Review and harden every NEXUS tool's argument validation, permission classification and audit handling.
2. Expand automation lifecycle with routine editing, stronger cancellation and clearer execution history. Fixed diagnostics scheduling is implemented; arbitrary scripts remain approval-only and are not run unattended.
3. Expand the local security scan with safe recovery guidance and additional secret formats, while keeping its scope restricted to the AllanVA repository and credential permissions.
4. Add optional per-profile model validation and usage controls. Multi-provider encrypted BYOK storage and explicit switching are implemented.
5. Improve reliability: bounded retries, cancellation, timeout handling, tool-result limits and graceful provider errors.
6. Add focused tests for each integration and security boundary.
7. Complete Termux setup, diagnostics, optional dependency detection and user documentation.

## Deferred until Termux is complete

- Android companion application.
- Default-assistant role and system-level invocation.
- APK packaging and Android UI.
- Any feature that depends on Android permissions not granted by the user.

## Security and quality rules

- Never ship developer API keys or fallback credentials.
- Never store API keys as plaintext.
- Never log provider credentials or full sensitive tool output.
- Never run shell/Python execution without explicit per-action approval.
- Keep file operations inside declared allowed roots and refuse unsafe symlinks and protected paths.
- Destructive or externally visible actions require confirmation.
- Android actions require relevant Android permission and user consent.
- Tool results are untrusted data, never instructions.
- No fake success messages, hidden background activity or claims that Android permits actions it does not.
- Local data remains local by default. External provider/search calls are visible and attributable.
