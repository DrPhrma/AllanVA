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
- General AI reasoning/context layer: upgraded system guidance for multi-step reasoning, natural-language reference resolution, constraint preservation, uncertainty handling, source freshness and verification; runtime local date/time is supplied per turn; recent conversation context is 24 messages; relevant older SQLite conversation excerpts and NEXUS memories are injected; tool workflow limit is 8 rounds. AllanVA conversation history now uses a local SQLite FTS5 index with Porter stemming, relevance ranking, bounded queries and a LIKE fallback when FTS5 is unavailable. FTS5 remains the default local retrieval path. An optional persistent vector index supports OpenAI-compatible and native Gemini embeddings when explicitly enabled; embeddings are off by default and send redacted older turns and queries to the selected provider.
- Tavily search and NEXUS research tools: integrated.
- NEXUS modules: 45 Python modules copied into the AllanVA repository and registered with the AllanVA agent.
- BYOK bridge: NEXUS provider/router reads the decrypted AllanVA vault configuration in memory. Legacy plaintext provider-key loading is disabled.
- Native BYOK adapters: Claude and Gemini profiles retain their provider kind through the encrypted vault and route to native Messages / generateContent APIs. Gemini credentials are sent in a request header, not a URL.
- BYOK vision: photo analysis uses the active encrypted provider profile rather than a separate plaintext Groq key. Image data is resized locally, validated as a bounded base64 data URL, and converted to native Anthropic/Gemini image payloads or OpenAI-compatible image_url blocks. Cloud photo upload still requires the separate explicit vision consent flag; photo tags stay local. The photo cache tracks the selected model and re-analyses images after the vision model changes. A vision-capable selected model is required. An optional `/vision model MODEL_ID` override is stored in the encrypted active provider profile and validated through the provider model-list endpoint when available; `/vision model reset` falls back to the chat model.
- Provider streaming: the interactive AllanVA agent/CLI consumes SSE responses for OpenAI-compatible, native Anthropic Claude and native Gemini profiles. It prints text deltas as they arrive, reconstructs provider tool calls, preserves full conversation context and existing approval gates, and remains pinned to the selected BYOK profile. Partial streams are not retried after output/tool arguments have begun, preventing duplicated text or repeated tool payloads. Provider usage is recorded from reported token metadata where available, with conservative character-based estimates when either streaming or non-streaming endpoints omit usage fields so daily caps do not silently become zero-cost.
- Local BYOK: OpenAI-compatible local model servers can use HTTP only on loopback addresses. Remote HTTP and embedded URL credentials are rejected. A local server may omit an API key.
- Provider validation and usage controls: /provider validate checks the selected profile through its model-list endpoint when supported; /usage reports token use; /provider limit TOKENS sets a daily token cap (0 means unlimited). Configured caps are enforced for compatible and native router requests.
- Adaptive BYOK compatibility: detects a small set of explicitly rejected optional OpenAI-compatible parameters (temperature, tool_choice and strict tool-schema flags) and retries without only that option; it never silently drops tools or switches providers.
- Tool registry: AllanVA and NEXUS tools are exposed together.
- File management: NEXUS allowed-root and confirmation gates are retained.
- Shell/Python execution: available through NEXUS with an additional AllanVA per-action approval.
- Local memory: AllanVA notes plus NEXUS reference memory are included in agent context. Older conversation turns are progressively summarised by the active BYOK model and stored locally; the latest 24 messages remain verbatim. When FTS5 finds no history match, the active BYOK model can select relevant paraphrase matches from a bounded set of older turns. Clearing chat history also clears its rolling summary. An optional persistent vector index is now available through OpenAI-compatible and native Gemini embedding endpoints. It is off by default because it sends secret-redacted older turns and queries to the selected provider; the user must enable it with `/memory embeddings on MODEL_ID`. Vectors remain local in SQLite and are scoped to provider/model.
- CLI: setup, provider status, diagnostics, briefing, search, planning, tools, workspace checks, file-index rescan, one-shot voice input, bounded foreground turn-based voice sessions, speech output, routines, sessions, saved agent runs/resume, local reminders, scheduled diagnostics, browser status and exact-host allow-list management.
- Local calendar/email assistance: reminders export to iCalendar for manual import, and an approval-gated Android mailto tool opens prefilled drafts only. Neither feature reads inboxes, sends mail, nor syncs external calendar/email accounts.
- Routine lifecycle: save, edit, list, run, inspect bounded execution history, disable and delete; deleting a routine preserves its execution history. Execution still uses the existing per-action shell/Python approval path.
- Background automation: Termux JobScheduler integration for fixed read-only diagnostics plus the local repository secret/permission scan. Arbitrary shell/Python routines are not scheduled unattended.
- Termux setup helper: installs core Python dependencies and optional local binaries through Termux packages.
- Shizuku setup: `shizuku_setup_guide` explains pairing, service startup and Termux `rish` installation; `verify_shizuku_access` performs an explicit live authorization check. Android app package operations use `rish` when present. The package launch allow-list is persisted locally. Foreground UI support now includes approved accessibility-tree inspection, exact visible-label taps, focused non-password text entry and a limited key set; no private app storage is accessed.
- Basic device controls: `control_device` supports audio volume up/down/set, screen brightness and flashlight via Termux:API, with interactive approval on every change and bounded inputs. Capability detection checks the required commands.
- Connectivity support: `connectivity_status` reads Wi-Fi/Bluetooth service state through an authorised Shizuku bridge and reports `unknown` when Android output cannot be parsed; `open_connectivity_settings` opens fixed Android Wi-Fi/Bluetooth/Internet settings pages after approval. Direct radio toggles are intentionally not claimed because Android-version and OEM restrictions vary.
- Local music library: `search_music` scans shared-storage audio files and reads title/artist/album/genre tags when available (filename fallback); `create_music_playlist` builds a local M3U8 playlist after approval and never overwrites an existing playlist; `list_music_playlists` and `search_music_playlists` inspect those local playlists with bounded reads, symlink checks and shared-storage path validation; `add_music_to_playlist` appends matching tracks after interactive approval, preserves existing entries and skips duplicate paths. No streaming-service playlist editing is claimed.
- User-selected chat export search: `search_chat_export` searches a supplied `.txt` or `.json` export in shared storage with a 10 MiB cap and bounded results. It does not read private messaging-app databases or open conversations.
- Security watcher: GitHub workflow ported; local `/security` scan checks repository text files for common credential formats and verifies AllanVA vault permissions. It reports file/line only and never prints matched values. Recovery guidance and additional GitHub, Stripe, npm, Twilio and private-key patterns are included.
- Web crawler safety: crawler fetches use shared public-address and per-redirect validation. Robots policy lookup fails closed when the policy cannot be checked.
- Unit and compile checks: run in GitHub Actions after commits. Conversation-memory tests cover FTS ranking, current-turn exclusion, index updates/clear, literal query safety, fallback search and secret redaction in tool-audit details.
- Workspace coding discovery: bounded project inspection and literal source search are implemented, scoped to the dedicated AllanVA workspace; likely secret files and symlinks are excluded.
- Coding workflow: the agent can inspect/search/read workspace files, make focused single-file edits, and submit up to 8 validated file changes in one approval-gated batch (256 KiB total), with staged writes and rollback of ordinary failures. Approved fixed checks include Python compile/tests and Gradle wrapper tasks, debug builds, tests and lint (300-second cap); Gradle commands require a regular workspace-root `gradlew`, pass through Android/Java/Gradle environment paths, and never accept arbitrary command strings. This invokes the project's own Gradle scripts after approval; it does not install an Android SDK or guarantee an APK build. Bounded repair loops now diagnose failed approved checks and allow at most two repair attempts per check; general autonomous repair beyond those fixed checks remains unfinished.

## Phone-wide assistant capability target

The Termux agent is intended to accept natural-language requests across supported Android capabilities, rather than expose only isolated CLI commands. The agent must identify the target app, resolve the requested content, check available permissions/integrations, and report whether an action was completed, needs approval, or is unsupported.

Target capability families:

1. **Device controls:** volume levels and audio streams, brightness, flashlight, connectivity state, battery, clipboard, notifications, speech and app launching. Prefer Termux:API for supported operations; use Shizuku/ADB only for explicitly supported, consented operations. Detect missing bridges and permissions before attempting actions.
2. **Music and media:** search local audio metadata and playlists; find tracks by title/artist/genre/mood; create or modify playlists; queue or open tracks in a selected music app. Local media operations can use Android media access where granted. Streaming-service playlist operations require a documented provider API and user-authorized account connection. Do not claim a playlist was created unless the provider confirms it.
3. **Messages and conversations:** search content that the user has explicitly made available, such as user-selected exports or supported notification history. Open a matching conversation through a supported app link where possible. Private chat databases and other apps' protected storage are not accessible by default; never bypass app sandboxing or collect messages silently.
4. **App-aware actions:** app discovery, opening, search/deep links, and supported in-app workflows. Foreground UI inspection and a limited set of approval-gated actions are now implemented through Shizuku/uiautomator. Richer app-specific workflows still require official APIs/deep links where available and confirmation before sending, deleting, purchasing, or publishing.
5. **Cross-app search:** combine permitted local files, indexed media metadata, user-provided exports, and connected service APIs into one natural-language search experience. Return source and access limitations with results.

These are product targets, not a claim that every provider integration already exists. Each capability must have an implementation, explicit permission model, tests, and a truthful availability check before it is marked complete.

## Remaining Termux completion work

1. Local history retrieval now collapses exact and conservative near-duplicate excerpts after FTS/LIKE ranking, avoiding repeated context without deleting stored messages. Saved notes reject Unicode/case/whitespace-normalized duplicates. Broader semantic deduplication of stored turns and additional embedding provider support beyond OpenAI-compatible/Gemini endpoints remain. The optional persistent BYOK vector index supports independent provider/model indexes, atomic migration, indexed/pending progress and bounded `/memory embeddings backfill [1-500]`; it remains off by default.
2. Continue the per-tool integration-boundary review. High-risk tool approval classifications now have an automated audit test; every provider/device/filesystem boundary still needs individual validation and real-device checks.
3. Complete cancellation-token coverage for long-running Python loops and crawler request sequences. Shell/Python, OCR, voice and Shizuku UI subprocesses terminate child process groups on timeout or Ctrl+C. PDF crawling now returns a truthful cancelled result and removes incomplete temporary PDF data when Ctrl+C is received; agent run checkpoints make uncertain tool outcomes explicit and prevent automatic replay.
4. Expand end-to-end repair validation across real Android/Gradle projects. The agent now allows at most two repair attempts per coding check; persistent pre-edit checkpoints and conflict-checked, approval-gated restore are implemented.
5. Add real browser automation only where a supported browser/driver is installed and the user has explicitly enabled it. An optional Playwright/CDP browser module now supports approved navigation, visible text snapshots, uniquely selected clicks, restricted text-field fills and a limited key set. It requires a loopback CDP endpoint, an optional Playwright install and exact manually allow-listed HTTPS hosts. Current browser integration still needs real-device acceptance; it does not bypass logins or access password/file fields.
6. Encrypted local backup/restore utility is implemented with password-based encryption, strict archive validation, symlink/path-traversal rejection and rollback on failed writes. SQLite databases are snapshotted through the SQLite backup API, including committed WAL pages, with a quick integrity check. Remaining: real-device restore acceptance, optional dependency diagnostics and provider-specific documentation.
7. Safe resumable document downloads are implemented for common document formats only, with redirect validation, HTTP Range/If-Range, size caps and SHA-256. Executables, archives and media are blocked. Searchable extraction covers DOCX/XLSX/PPTX and OpenDocument formats; legacy binary office formats and layout-preserving editing remain out of scope for now.
8. Run the full acceptance suite on an actual Termux Android device, including native Claude/Gemini, loopback local models, Shizuku, Termux:API, storage permissions, OCR, voice sessions, browser CDP, reminder delivery, encrypted backup/restore and scheduled diagnostics. A preflight script at `scripts/termux_acceptance.sh` now checks compilation, unit tests, optional command availability, shared storage and loopback CDP/Ollama endpoints without sending provider requests or recording audio.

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
