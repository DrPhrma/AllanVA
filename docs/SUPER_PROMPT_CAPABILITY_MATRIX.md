# AllanVA super-prompt capability matrix

This matrix tracks the original NEXUS/AllanVA super-prompt, not just the Termux roadmap. A capability is only "implemented" when the repository has a working path and automated tests for the supported behavior. Device-specific behavior still needs real Android acceptance testing.

| # | Super-prompt capability | Status | Current implementation and remaining gap |
|---|---|---|---|
| 1 | General AI reasoning, context and planning | Partial | BYOK chat, multi-step tool calling, task planning, current-time context and rolling conversation summaries are present. Quality remains model-dependent. |
| 2 | Multiple AI providers, switching, tools and usage | Partial | OpenAI-compatible providers, native Claude/Gemini routing, local loopback models, encrypted profiles, model validation and daily token caps are implemented. Other native vendor APIs, true streaming and broader model capability negotiation remain. |
| 3 | Autonomous agents and multi-step execution | Partial | The foreground agent plans and calls tools for up to eight rounds. Local run checkpoints, safe resume, persisted repair limits and non-replay of interrupted tool actions are implemented. Durable background agents that continue independently of the CLI remain unimplemented. |
| 4 | Termux, Termux:API, ADB and Shizuku integration | Partial | Diagnostics, consented app/package actions, basic device controls, speech, clipboard, notifications and connectivity status/settings are available where bridges and permissions exist. Approval-gated foreground UI inspection, exact-label taps, non-password focused-field typing and limited navigation keys are implemented. Full device-wide automation is not implemented. |
| 5 | App and filesystem management | Partial | App discovery/launch, indexed files, scoped file operations, trash/undo and user-selected chat-export search exist. Generic app-aware workflows and cross-app search remain limited. |
| 6 | Documents, PDFs and conversion | Partial | PDF text extraction, scanned-PDF OCR and searchable text extraction for DOCX, XLSX, PPTX, ODT, ODS and ODP are present with archive size/expansion limits. Legacy binary DOC/XLS/PPT, full office-format editing/conversion and layout preservation remain. |
| 7 | Web research and source-grounded reading | Implemented for supported public sources | Search, page reading, crawling and PDF discovery/download are present. Private/login/paywalled content is not bypassed. |
| 8 | Browser UI automation | Partial | Optional Playwright/CDP integration supports allow-listed HTTPS navigation, page text snapshots, uniquely selected clicks, restricted text-field fills and limited keypresses. It requires a loopback CDP endpoint, optional Playwright installation, manual exact-host allow-list and approval for every action. Real-device acceptance remains. |
| 9 | Downloads and integrity checks | Partial | Safe resumable document downloads support PDF, TXT, Markdown, CSV, DOCX, XLSX, PPTX, ODT, ODS and ODP with redirect validation, ETag/Last-Modified range resume, an 80 MiB cap and SHA-256. Executables, APKs, archives and media are blocked in this generic downloader. Download history and broader safe types remain. |
| 10 | Coding, Git and project builds | Partial | Workspace inspection, source search, approval-gated batch writes, rollback on ordinary write failures, automatic pre-edit checkpoints, conflict-checked restore, Git tools and fixed Python/Gradle checks exist. After failed coding checks, the agent is guided through at most two repair attempts per check; all edits remain approval-gated. |
| 11 | Persistent memory | Partial | SQLite notes, FTS5 history retrieval, secret redaction, rolling BYOK-generated summaries and a BYOK model-assisted paraphrase-retrieval fallback exist. An opt-in persistent vector index now supports OpenAI-compatible and native Gemini embedding endpoints, with local SQLite storage and provider/model isolation. It is disabled by default because embeddings send secret-redacted older turns and queries to the selected provider. Memory deduplication beyond exact matches remains. |
| 12 | Voice input and output | Partial | Termux speech-to-text/TTS support one-shot requests and bounded foreground turn-based voice sessions with a stop phrase and Ctrl+C/process-group cancellation. Continuous streaming and barge-in are not implemented. |
| 13 | Vision and OCR | Partial | Image/PDF OCR and optional vision analysis are registered. Accuracy and availability depend on local binaries, permissions and provider support. |
| 14 | Automation and routines | Partial | Routine save/edit/run/list/history/disable/delete, fixed read-only scheduled diagnostics and a fixed 15-minute local reminder dispatcher exist. Arbitrary unattended scripts remain intentionally disabled. Reminder delivery is best-effort, not an exact alarm. |
| 15 | Personal assistant workflows | Partial | Briefings, notes, sessions, plans, routines and timezone-aware local reminders exist. Calendar, email and external task integrations through official user-authorised APIs remain. |
| 16 | Terminal and Python execution | Implemented with restrictions | Shell/Python tools require an explicit approval for each run and have bounded execution. |
| 17 | Diagnostics and health checks | Implemented for available local integrations | Runtime, module, binary, storage, database and optional network diagnostics exist. Device-specific checks require a real Termux install. |
| 18 | Security and privacy | Partial | Encrypted BYOK vault, permission gates, secret redaction, repository secret scanning, GitHub security workflow and safe public-URL redirect validation exist. This is not a full endpoint-protection or intrusion-detection system. |
| 19 | Reliability, checkpoints and recovery | Partial | Provider retries, timeouts, staged writes, persistent pre-edit checkpoints, conflict-checked restore, rollback on ordinary batch-write failures, a two-attempt repair limit, process-group cancellation for shell/Python, OCR, voice and Shizuku UI actions, resumable agent-run checkpoints with non-replay of uncertain tool actions, Ctrl+C cleanup for crawler partial PDFs, and encrypted local backup/restore exist. Real-device backup/restore and broader end-to-end acceptance remain. |
| 20 | Modular architecture, tests and documentation | Partial | AllanVA/NEXUS modules, capability registry, unit tests, setup helper and roadmap exist. Full integration acceptance on a real Android/Termux device and release packaging remain. |

## Explicit safety and platform boundaries

- No bypass of Android app sandboxes, protected storage, logins, paywalls or user permissions.
- Shell/Python, file changes, device-changing actions and externally visible operations require the documented approval flow.
- No hidden background listening or arbitrary unattended code execution.
- No claim that an Android action, provider request, download or build succeeded unless its result confirms success.
- Android companion APK, default-assistant role and system invocation remain deferred until the Termux runtime is accepted.

## Verification status

GitHub Actions compile and unit-test checks are the repository quality gate. They do not prove Shizuku, Termux:API, OCR binaries, voice, native provider accounts or Android behavior work on every device. Those require an actual device acceptance pass.
