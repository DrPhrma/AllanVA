# AllanVA

AllanVA is a BYOK-first, local-first personal AI assistant for Termux on Android. The NEXUS capability set has been ported into the AllanVA repository and is exposed through AllanVA's encrypted credential vault and permission-aware tool registry.

## Core principles

- Bring your own AI provider key. No developer-owned keys, hidden fallback credentials or hosted backend.
- The provider key is stored in AllanVA's encrypted local vault. NEXUS compatibility modules receive it in memory only.
- AllanVA is the single supported entry point: `python -m allanva` or `allanva`. `python -m nexus` forwards to AllanVA.
- File changes use NEXUS's on-screen confirmation gates. Shell and Python execution require a separate AllanVA approval for every run.
- Android actions and other external side effects require interactive approval.
- Optional Android capabilities depend on Termux:API, installed packages, Android permissions and device support.

## Termux installation

```sh
pkg update && pkg upgrade
pkg install python git python-cryptography
git clone https://github.com/DrPhrma/AllanVA.git
cd AllanVA
git checkout development/nexus-capability-port
python -m venv .venv
. .venv/bin/activate
pip install httpx requests beautifulsoup4
pip install -e . --no-deps
python -m allanva
```

On Termux, use the packaged `python-cryptography` package rather than compiling cryptography from source. The `--no-deps` install avoids pip attempting an unsupported Rust build on Android. Install the listed Python dependencies first. Configure your own HTTPS OpenAI-compatible provider when prompted. API keys are hidden while typing.

## Ported NEXUS capabilities

The original NEXUS modules are preserved under `nexus/` and registered with AllanVA's agent. The port includes:

- Multi-step tool calling, intent-based tool selection and provider routing.
- File indexing, search, metadata, text extraction, PDF reading and optional OCR.
- File and folder management, archives, batch rename, trash and undo.
- Web search, URL reading, crawling, PDF discovery and download workflows.
- Photo indexing and optional image/vision analysis.
- Termux and Android diagnostics, device capability checks, app discovery and app actions.
- Shell and Python execution, Git operations, coding checks and JSON/text utilities.
- Persistent NEXUS memory, notes, sessions, task plans, routines and briefings.
- Optional voice input/output and Termux:API integrations.
- Security checks and diagnostic helpers.

Optional features can be unavailable until their Termux packages or companion apps are installed. A registered tool is not proof that the underlying Android capability is available.

## Commands

- `/help` show commands
- `/setup` configure the BYOK provider and Tavily key
- `/search QUERY` search the web with Tavily
- `/plan TASK` generate a task plan
- `/tools` list all registered tools and permission levels
- `/check OPERATION` run a fixed workspace diagnostic or code check
- `/audit` show recent AllanVA tool activity
- `/workspace` show the dedicated AllanVA workspace
- `/memory`, `/remember TEXT`, `/forget ID` manage AllanVA notes
- `/clear` clear AllanVA conversation history after confirmation
- `/exit` quit

## Permission model

- AllanVA workspace reads are restricted to `~/allanva-workspace`.
- AllanVA workspace writes require typing `YES`.
- NEXUS file operations are restricted by their own allowed-root and path checks. Moves, deletes, overwrites and other file changes ask for on-screen confirmation.
- Every NEXUS shell or Python execution requires an additional AllanVA approval. Declining prevents execution.
- Android actions, app launches, downloads, notifications, speech and Git operations are approval-gated by AllanVA.
- Tool output is treated as data, not instructions. AllanVA must report errors and cancellations honestly.

Review a command and its working directory before approving it. Do not approve code or shell operations you do not understand.

## BYOK and credential handling

The NEXUS provider adapter reads the decrypted provider configuration passed by AllanVA at runtime. It does not read or write the legacy `~/.nexus/.env` key file. No provider key is copied into source files, logs, Git history or memory. Use `/setup` to change the provider configuration.

The current AllanVA setup accepts one OpenAI-compatible HTTPS endpoint and one user-owned key. The original NEXUS router code is preserved, but multi-provider credential storage and switching are not enabled until AllanVA has encrypted multi-provider vault support.

## Data and optional integrations

NEXUS's existing local indexes, logs and session data retain their compatibility paths under `~/.nexus`. AllanVA's encrypted vault and conversation history remain under `~/.allanva`. No old NEXUS plaintext API key is imported.

For optional Android features, install Termux:API from the same trusted source as Termux, install the Termux `termux-api` package, and grant Android permissions only when needed. Use `termux-setup-storage` only if you want to enable shared-storage features.

## Development status

The NEXUS source modules have been copied into this branch and wired into AllanVA's tool registry. CI and local device testing are still required before calling every optional feature verified. Android Assistant/default-assistant integration and an APK remain separate future work.
