# AllanVA

AllanVA is a BYOK-first, local-first personal AI assistant for Termux on Android. It is the single runtime and credential owner for the NEXUS capability set.

## Core principles

- Bring your own AI provider key. No developer-owned keys, hidden fallback credentials or hosted backend.
- Native Anthropic Claude and Google Gemini APIs are supported alongside OpenAI-compatible endpoints. Local OpenAI-compatible servers may use HTTP only on localhost/loopback addresses.
- The provider key is stored in AllanVA's encrypted local vault. NEXUS compatibility modules receive it in memory only.
- AllanVA is the single supported entry point: `python -m allanva` or `allanva`. `python -m nexus` forwards to AllanVA.
- File changes use NEXUS's on-screen confirmation gates. Shell and Python execution require a separate AllanVA approval for every run.
- Android actions and other external side effects require interactive approval.
- Optional Android capabilities depend on Termux:API, installed packages, Android permissions and device support.

## Termux installation

```sh
git clone -b development/termux-agent-core https://github.com/DrPhrma/AllanVA.git
cd AllanVA
bash scripts/setup_termux.sh
python -m allanva
```

The setup script uses Termux's packaged `python-cryptography` instead of compiling cryptography from source. It installs core Python dependencies plus optional local tools for OCR, PDF processing, file opening, media handling and Termux:API command-line access. It does not install the Termux:API Android companion app or grant Android permissions.

If you already have the repository installed, update it with `git pull origin development/termux-agent-core`, then run `pip install httpx requests beautifulsoup4 mutagen` followed by `pip install -e . --no-deps`.

## Testing the current completion branch

The stable install instructions above remain on `development/termux-agent-core`. To test the unfinished super-prompt completion work on a separate Termux checkout:

```sh
git clone -b work/complete-termux-runtime https://github.com/DrPhrma/AllanVA.git AllanVA-test
cd AllanVA-test
pkg install -y python-cryptography
python -m pip install httpx requests beautifulsoup4 mutagen
REAL_HOME="$HOME"
export PATH="$REAL_HOME/bin:$PREFIX/bin:$PATH"
mkdir -p "$REAL_HOME/AllanVA-test-home"
HOME="$REAL_HOME/AllanVA-test-home" python -m allanva
```

This deliberately avoids the editable global install in `scripts/setup_termux.sh` and uses a separate `HOME` so test credentials, memory, reminders and allow-lists do not touch the stable AllanVA/NEXUS state. Use `/setup` inside the test instance if it needs a provider key. Do not paste provider keys into chat. If the checkout already exists, fetch and switch to `work/complete-termux-runtime` before updating it. Do not replace the stable checkout until device acceptance passes.

Optional browser integration requires `HOME="$REAL_HOME/AllanVA-test-home" python -m pip install '.[browser]'` from the checkout plus an already-running Chromium browser exposing a loopback-only CDP endpoint. Add exact HTTPS hosts manually with `/browser allow DOMAIN`. Android foreground UI actions require Shizuku and Termux authorization. Local reminders use Android JobScheduler polling every 15 minutes, not exact alarms.

## Ported NEXUS capabilities

The original NEXUS modules are preserved under `nexus/` and registered with AllanVA's agent. The port includes:

- Multi-step tool calling, intent-based tool selection and provider routing.
- Live streamed assistant responses for OpenAI-compatible, native Claude and native Gemini providers, including tool-call reconstruction and existing approval gates.
- File indexing, search, metadata, text extraction, PDF reading and optional OCR.
- File and folder management, archives, batch rename, trash and undo.
- Web research, URL reading, crawling, PDF discovery and download workflows.
- Photo indexing and image/vision analysis through the active encrypted BYOK profile. Images are resized locally, cloud upload requires explicit consent, and photo tags stay local. `/vision model MODEL_ID` can select a separate vision model for the active profile.
- Termux and Android diagnostics, device capability checks, app discovery and consented app actions.
- Shell and Python execution, Git operations, coding checks and JSON/text utilities.
- Persistent memory, notes, sessions, task plans, routines and briefings, including rolling conversation summaries, BYOK model-assisted paraphrase fallback and an opt-in persistent vector embedding index. Embeddings remain off by default.
- One-shot and bounded foreground turn-based voice input/output, plus Termux:API integrations.
- Security checks and diagnostic helpers.

A registered tool does not prove that the underlying package, companion app, Android permission or device capability is available. AllanVA should report missing prerequisites rather than pretending a feature ran.

## Main commands

- `/help` show commands
- `/setup` add or change an AI API key with the guided provider menu
- `/provider` show the active provider and model without exposing keys
- `/provider switch LABEL` switch the active encrypted profile
- `/provider validate` check the active key and selected model through the provider's model-list API when available
- `/provider limit TOKENS` set a daily token cap for the active profile (0 = unlimited)
- `/vision model [MODEL_ID|reset]` choose a separate vision model for the active encrypted provider profile
- `/usage` show today's token usage and all-time usage totals
- `/status` show runtime and capability registration status
- `/doctor` run local diagnostics
- `/security` scan AllanVA source files for likely hardcoded credentials and check local vault permissions
- `/brief` show a device and project briefing
- `/search QUERY` search the web with Tavily
- `/plan TASK` generate a task plan
- `/tools` list registered tools and permission levels
- `/project` inspect the current project inside the dedicated workspace
- `/check OPERATION` run a fixed workspace diagnostic or code check
- `/rescan` refresh the phone file index
- `/voice` listen, transcribe and send the transcript to AllanVA
- `/voice session [1-20]` run a bounded foreground spoken conversation
- `/runs` list saved agent runs
- `/resume RUN_ID` safely resume a saved run without replaying an uncertain tool action
- `/remind list|add|delete|dispatch` manage local reminders
- `/browser status|allow|remove` manage the exact-host browser allow-list
- `/say TEXT` speak text using Termux:API
- `/routines` list saved automation routines
- `/sessions` list saved NEXUS sessions
- `/schedule status|logs|cancel|diagnostics MINUTES` manage a fixed local diagnostics job (minimum 15-minute interval)
- `/audit` show recent AllanVA tool activity
- `/workspace` show the dedicated AllanVA workspace
- `/memory`, `/remember TEXT`, `/forget ID` manage AllanVA notes
- `/clear` clear AllanVA conversation history after confirmation
- `/exit` quit

The full original super-prompt capability matrix is tracked in [docs/SUPER_PROMPT_CAPABILITY_MATRIX.md](docs/SUPER_PROMPT_CAPABILITY_MATRIX.md). The Termux-first implementation plan is in [docs/TERMUX_ROADMAP.md](docs/TERMUX_ROADMAP.md).

The AI can also use the wider NEXUS tool collection directly in conversation, including memory, resumable agent runs, file operations, safe resumable document downloads, office document text extraction, web research, Git, diagnostics, voice sessions, local reminders, allow-listed browser automation, routines and approval-gated Android foreground UI actions. Saved routines can be edited, listed, run, inspected through execution history, disabled or deleted. Approved workspace edits create persistent pre-edit checkpoints; restore is approval-gated and refuses to overwrite files changed since the checkpoint. Shell/Python timeouts and Ctrl-C terminate their child process groups. Background scheduling is deliberately limited to fixed local diagnostics, repository secret scanning and the fixed 15-minute local reminder dispatcher. Reminder delivery is best-effort and can be delayed by Android. Arbitrary user-supplied scripts are not scheduled.

## AI reasoning, context and memory

AllanVA is designed as a general-purpose assistant, not a fixed command menu. Its reasoning quality comes from the BYOK model selected by the user; AllanVA adds the surrounding context and execution layer.

Vector memory is opt-in. Use `/memory embeddings on MODEL_ID` to enable it, `/memory embeddings backfill [COUNT]` to explicitly index up to 500 older turns, and `/memory embeddings off` to clear stored vectors. Once enabled, each semantic-memory query may incrementally backfill up to 24 older turns and send the search query to the selected embedding provider. Manual backfill can index up to 500 older turns. These remote embedding calls may incur provider charges. Indexes are isolated by provider/model so switching models does not silently mix vectors.

The agent now:
- Includes the phone's current local date/time and timezone in each request so relative dates can be interpreted against the runtime clock.
- Keeps a larger recent conversation window for follow-up references and multi-step tasks.
- Retrieves relevant older conversation excerpts from local SQLite history, with a BYOK model-assisted paraphrase fallback when FTS5 finds no match.
- Retrieves relevant long-term NEXUS memories by keyword and includes user-approved AllanVA notes as reference context.
- Progressively summarises older turns using the active BYOK model while retaining the latest 24 messages verbatim.
- Uses explicit reasoning rules for preserving constraints, checking assumptions, handling uncertainty, choosing tools, researching time-sensitive questions and verifying actions.
- Allows up to eight bounded tool rounds for multi-step tasks before stopping safely.

Memory storage is local. FTS5 retrieval is local; only when it finds no history match, the active BYOK model receives up to 36 bounded, secret-redacted older turns to select paraphrase matches. Rolling summaries are also generated by the selected BYOK model. No alternate provider is used. This is model-assisted recall, not a persistent embedding/vector index, and it can still miss ambiguous references. The current date/time comes from the phone clock and is not proof of the user's physical location. For current information, the configured model must use the available web research tools and evaluate sources. A model's built-in knowledge can still be outdated or vary by provider.

For the strongest reasoning, configure a capable reasoning/general-purpose model with tool calling. OpenAI-compatible providers use Chat Completions; native Claude and Gemini profiles use their native request formats. AllanVA does not silently switch models or send prompts to another provider. Provider/model availability, context limits, tool calling quality and costs are controlled by the user's chosen provider.

Provider compatibility is adaptive within the OpenAI-compatible Chat Completions format: if an endpoint explicitly rejects an optional `temperature`, `tool_choice` or strict function-schema setting, AllanVA retries with that unsupported option removed. It does not silently remove the actual tools or pretend tool calling works when the endpoint rejects it. This helps with reasoning models and gateways that implement slightly different subsets of the format.

"Any API key" still has a compatibility boundary: the key must belong to a provider endpoint that accepts the configured HTTPS OpenAI-compatible Chat Completions API, and the selected model must support the features needed. Native Anthropic Claude and Google Gemini profiles have dedicated adapters and their own request/response formats. Other vendor-specific APIs still need their own adapter. A key also cannot grant access to a model, quota or feature that the provider account does not have.

## Workspace coding workflow

AllanVA 0.8.0 adds bounded project discovery inside `~/allanva-workspace`:

- `inspect_project` summarizes project files, languages and common build manifests without reading file contents.
- `search_project` performs literal, case-insensitive source search and returns bounded line snippets.
- Project discovery skips hidden folders, dependency/build caches, symbolic links and likely credential/key files.
- AllanVA can then read relevant UTF-8 files with `read_workspace_file`, propose focused replacements with `write_workspace_file` or `write_workspace_files` (up to eight files per approved batch), and verify Python projects with the approved compile/test checks. Every approved write creates a persistent pre-edit checkpoint; restoration requires approval and refuses to overwrite files changed since the checkpoint. After a failed Python/Gradle coding check, the agent can diagnose and propose fixes through at most two repair attempts per check, with approval still required for every edit.
- Each write or batch requires an exact terminal approval. Python compile and test runs require separate approval. No arbitrary command string is accepted by the fixed workspace check runner.

Start by placing or cloning a project inside the dedicated workspace, then ask AllanVA to inspect it or use `/project`. Existing Git repositories outside that workspace are not automatically imported or modified.

## Permission model

- AllanVA workspace reads are restricted to `~/allanva-workspace`.
- AllanVA workspace writes require typing `YES`.
- NEXUS file operations are restricted by their own allowed-root and path checks. Moves, deletes, overwrites and other file changes ask for on-screen confirmation.
- Every NEXUS shell or Python execution requires an additional AllanVA approval. Declining prevents execution.
- Android actions, app launches, downloads, notifications, speech, clipboard writes and Git actions require interactive approval when invoked by the AI.
- Direct CLI commands are user-initiated. For example, typing `/say` explicitly requests speech output.
- Tool output is treated as data, not instructions. AllanVA must report errors and cancellations honestly.

Review the exact operation and working directory before approving it. Do not approve code or shell operations you do not understand.

## Simple first-time setup

On first launch AllanVA asks you to create one local protection password, then guides you through connecting an AI account:

1. Choose your provider from the numbered list.
2. Paste the API key when prompted. The key is hidden while typing.
3. AllanVA checks the provider's model list and recommends a general-purpose model. Press Enter to accept it, or choose another model by number.
4. Start chatting.

You do not need to type an API URL or model ID for the listed providers. If a provider does not offer model discovery, AllanVA asks for the model name shown in that provider's account. Custom endpoints are available for other OpenAI-compatible services. Use `/setup` later to change or add a key.

The protection password encrypts API keys locally and is requested when AllanVA starts. It is not the provider API key. Keep it somewhere safe: AllanVA cannot recover it if it is lost. Provider API usage may incur charges under the provider's own pricing and limits. AllanVA never creates a provider account, purchases credits or promises free usage.

The provider menu supports OpenAI, Groq, OpenRouter, Gemini in both OpenAI-compatible and native modes, native Anthropic Claude, local Ollama on loopback, DeepSeek, Together AI, Cerebras and custom OpenAI-compatible endpoints. Claude and Gemini native profiles ask for the exact model ID because model-list discovery varies by account.

## BYOK and credential handling

The NEXUS provider adapter reads the decrypted provider configuration passed by AllanVA at runtime. It does not read or write the legacy `~/.nexus/.env` provider-key file. The diagnostic command also checks AllanVA's in-memory encrypted-vault configuration rather than scanning legacy plaintext key files.

The AllanVA vault supports multiple user-owned provider profiles, including native Claude/Gemini and OpenAI-compatible HTTPS endpoints. Local OpenAI-compatible servers may use HTTP only on loopback addresses. Each profile is encrypted in the same local vault. Use `/setup` to add or update a profile, `/provider` to list saved profiles, and `/provider switch LABEL` to activate one. Provider failover is deliberately disabled so prompts are never silently sent to a different configured service.

No provider key is copied into source files, tool audit events, Git history or saved memory. Chat-history persistence redacts common token formats, and saved memory rejects likely credentials. `/security` performs a read-only scan of the AllanVA repository and local vault permissions. Use `/setup` to change provider configuration. Never paste your API key into chat or terminal commands.

## Optional Termux and Android prerequisites

For OCR and scanned PDFs, install the Tesseract and Poppler packages. For voice, battery, clipboard, notifications, text-to-speech and background diagnostics scheduling, install the Termux:API Android companion app from the same trusted source as Termux, install the `termux-api` package, and grant Android permissions only when needed. Android's JobScheduler enforces a minimum periodic interval of 15 minutes, and actual execution timing is controlled by Android. For shared-storage features, run `termux-setup-storage` and grant the permission. Git and media helpers use the packages installed by the setup script.

## Search exported chats

`search_chat_export` can search a chat export that you explicitly choose by full path in shared phone storage. Plain-text `.txt` and `.json` exports are supported, with a 10 MiB file limit and bounded result snippets. This does not access WhatsApp/Telegram private databases, account backups, or hidden app storage. Export the conversation through the messaging app's own export feature first, then point AllanVA at that file.

## Local music library

`search_music` searches audio files in shared phone storage by title, artist, album, or genre. Install/update AllanVA's dependencies to include Mutagen for embedded audio tags; filenames are used when tags are unavailable. `create_music_playlist` creates an M3U8 file in `Music/AllanVA Playlists` after interactive approval. Existing playlists are never overwritten. `list_music_playlists` lists those local playlists and reports track/missing-file counts; `search_music_playlists` finds tracks or playlists by name. Playlist reading is bounded, ignores symlinked playlist files, and ignores entries resolving outside shared storage. These are local playlist files, not changes to Spotify, YouTube Music, or another streaming account. Streaming-service playlist editing needs a separate official provider API and user-authorized account connection.

## Android device controls

With the official Termux:API app and matching `termux-api` package installed, AllanVA can request user-approved changes to supported audio streams (`volume_up`, `volume_down`, `volume_set`), screen brightness (0-255), and flashlight state. These commands are surfaced through the `control_device` tool. Each setting change requires AllanVA's interactive approval prompt. Run the device capability check to see whether `termux-volume`, `termux-brightness`, and `termux-torch` are installed. Missing commands are reported rather than silently substituted.

## Shizuku setup for advanced Android controls

Shizuku is optional. AllanVA detects whether the `rish` terminal bridge is installed, provides a guided setup tool, and has a separate explicit authorization check. It does not pair devices, start Shizuku, or grant permissions silently.

1. Install Shizuku from its official source and open it.
2. On Android 11 or newer, enable Developer options and Wireless debugging.
3. In Shizuku, tap **Pairing**. In Android Wireless debugging, choose **Pair device with pairing code** and enter that code in the Shizuku pairing notification.
4. Return to Shizuku and tap **Start**. Pairing alone does not start the service. After a reboot, check whether the service needs to be started again.
5. In Shizuku, open **Use Shizuku in terminal apps** and follow its current instructions to install the `rish` script into Termux. Use the instructions shown by the installed Shizuku app rather than an untrusted script download.
6. In AllanVA, ask for the Shizuku setup guide, then explicitly run `verify_shizuku_access`. Review and grant the Android permission prompt for Termux only if you intended to authorize it.

On Android versions without Wireless debugging, Shizuku requires a supported root or computer-assisted ADB start method. Shizuku does not grant access to every app's private storage, chats, or account data. A working bridge only enables the Android operations AllanVA has explicitly implemented and tested.

## Encrypted local backup and restore

AllanVA includes an encrypted backup utility for the local `~/.allanva` and `~/.nexus` data folders:

```sh
python -m nexus.backup create ~/storage/downloads/allanva-backup.avb
python -m nexus.backup restore ~/storage/downloads/allanva-backup.avb
```

Create asks for a new backup password twice. Restore asks for that password. The backup uses Scrypt-derived Fernet encryption, restrictive file permissions, bounded archive sizes, path/link validation, and rollback if a restore write fails. It never overwrites an existing backup file. Files absent from the backup are left untouched. SQLite databases are snapshotted through SQLite's backup API, including committed WAL pages, with an integrity check. Stop AllanVA before creating or restoring a backup anyway so related session/config files remain consistent as a set. Keep the backup password separately: it cannot be recovered. Automated tests cover encryption, wrong passwords, traversal rejection and symlink/WAL exclusions. Real-device restore acceptance is still required before calling this feature fully verified.

## Optional semantic memory embeddings

AllanVA keeps lexical SQLite/FTS memory as its default. An optional persistent vector index can improve paraphrase retrieval, but it is **off by default** because embedding calls send older, secret-redacted conversation turns and search queries to the configured provider and may incur charges.

In the chat CLI:
```text
/memory embeddings status
/memory embeddings on text-embedding-3-small
/memory embeddings backfill 120
/memory embeddings off
```

Use the exact embedding model ID supported by the active OpenAI-compatible or Gemini provider. Gemini's native embedding model can be selected explicitly (for example, `gemini-embedding-001`). Anthropic's native API does not expose embeddings, so it is not supported for this feature. Vectors are stored locally in the AllanVA SQLite database, scoped to provider and model, and removed when embeddings are turned off. Disabling embeddings does not delete conversation history. The first retrieval may index older messages in bounded batches.

## Optional browser UI automation

Browser automation is an optional integration, not a bundled browser. It requires the optional Playwright client and an existing Chromium browser exposing a **loopback-only** Chrome DevTools Protocol endpoint (default `http://127.0.0.1:9222`). No remote CDP endpoint is accepted.

- Install the optional Python extra with `pip install '.[browser]'` from the project checkout.
- Add exact HTTPS hostnames manually in the AllanVA CLI with `/browser allow docs.example.com`.
- Inspect readiness with `/browser status`; remove a host with `/browser remove docs.example.com`.
- Navigation, page reading, clicking, text-field filling and limited keypresses require approval each time. Only allow-listed hostnames and their public-address-validated resources are permitted. Password and file inputs are blocked.
- A local CDP endpoint must already be configured by the device/browser. Browser connection and action support still require real-device acceptance.

## Resumable agent runs

AllanVA now checkpoints multi-step agent runs locally. Use `/runs` to inspect saved runs and `/resume RUN_ID` to continue a paused or interrupted run. Context is stored in the local SQLite database with credential redaction and a 1 MiB per-run limit.

If interruption occurs after a tool is marked as started, AllanVA will **not repeat that action**. It inserts an explicit unknown-outcome result, marks later queued tool calls as not executed, and tells the model to ask you to verify before proposing another action. Each resumed tool action still passes through its normal approval gate.

## Resumable document downloads

The `download_file` tool accepts public HTTPS documents only: PDF, TXT, Markdown, CSV, DOCX, XLSX, PPTX, ODT, ODS and ODP. It validates every redirect, caps files at 80 MiB, stores partials with URL hashes and ETag/Last-Modified validators, resumes with HTTP Range when supported, and reports a SHA-256 checksum. Executables, APKs, archives and media are blocked. Downloads go only into shared phone storage or the NEXUS downloads folder and require approval.

## Office document text indexing

The document indexer extracts searchable text from PDF, DOCX, XLSX, PPTX, ODT, ODS and ODP files, plus TXT, Markdown and CSV. Spreadsheet values and slide/paragraph text are indexed with size and archive-expansion limits. This is text extraction for search and context, not a full-fidelity office editor or layout-preserving converter. Legacy binary DOC/XLS/PPT formats remain unsupported.

## Approval-gated Android UI actions

With Shizuku running and Termux authorized, AllanVA can inspect the current foreground accessibility hierarchy, tap a uniquely matched visible label, type into one focused non-password text field, and press a small allow-listed set of navigation keys. Every read/action requires approval, password field values are omitted, and the package launch allow-list persists locally. This does not read app-private databases, bypass sandboxing, or provide unattended UI control. Real-device/OEM acceptance is still required.

## Local reminders

AllanVA supports local reminders stored in `~/.nexus/reminders.sqlite3`. Add one with a timezone-aware ISO-8601 timestamp:

```text
/remind add "Revise maths" | 2027-01-02T09:00:00+05:30
/remind list
/remind delete 1
/remind export
```

The fixed Termux JobScheduler task polls every 15 minutes and posts due reminders through Termux:API. This is best-effort delivery, not an exact alarm; Android battery restrictions, force-stop or missing Termux:API permissions can delay or prevent notifications. Failed deliveries remain pending for retry. Adding/deleting reminders and exporting calendar files through the AI requires approval. `/remind export` creates an iCalendar (.ics) file for manual import into a calendar app; it does not sync an account.

## Email drafts

The approval-gated `compose_email_draft` tool can open the installed Android mail app with a prefilled recipient, CC, subject and body. It never reads inboxes, sends mail or attaches files. The user must review the draft and press Send manually.

## Local data

AllanVA's encrypted vault and conversation history remain under `~/.allanva`. NEXUS compatibility indexes, logs, memory and session data remain under `~/.nexus`. No old NEXUS plaintext API key is imported. These local data directories are ignored by Git.

## Termux device acceptance preflight

After installing AllanVA in Termux, run:

```bash
bash scripts/termux_acceptance.sh
```

The preflight compiles the local modules, runs the unit suite, checks optional Termux/Android command availability, verifies shared-storage write access with a temporary file that is removed, and probes only loopback browser/Ollama endpoints. It does not send provider requests, record audio, capture the screen, or create reminders. Shizuku's `rish -c id` check may prompt for authorization. A clean preflight is not a substitute for testing OCR, voice, browser UI, notifications, backups and real provider calls on the device.

## Development status

The Termux branch is the active development target. NEXUS source modules are integrated into AllanVA's runtime and BYOK flow. CI checks syntax and unit tests as code changes land. Full end-to-end testing across the user's Android device and optional integrations is intentionally reserved for the final Termux acceptance pass. Android companion/default-assistant integration and an APK are out of scope until the Termux runtime is complete.
