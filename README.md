# AllanVA

AllanVA is a BYOK-first, local-first AI assistant being developed for Termux.

## Current focus

The first milestone is a reliable Python assistant in Termux. Android UI and Google Assistant-style integration are deliberately deferred until the Termux runtime is reliable.

## Principles

- Bring your own AI provider key and Tavily key. No developer-owned fallback credentials.
- Credentials are encrypted locally with a passphrase-derived key.
- Conversation history and tool audit events are stored locally in SQLite.
- No cloud account or AllanVA backend is required.
- Tools are allow-listed. Workspace reads are read-only; every workspace write requires an interactive terminal approval.
- AllanVA has no arbitrary shell-execution tool. A fixed workspace-check tool supports Python version, local Git status/diff/log, compilation and unit tests. Compilation and tests require a separate approval each time.

## Termux installation

```sh
pkg update && pkg upgrade
pkg install python git python-cryptography
git clone https://github.com/DrPhrma/AllanVA.git
cd AllanVA
git checkout development/termux-agent-core
python -m venv .venv
. .venv/bin/activate
pip install httpx
pip install -e . --no-deps
allanva
```

On Termux, use the packaged `python-cryptography` rather than compiling cryptography from source. The `--no-deps` install avoids pip attempting an unsupported Rust build on Android. Configure your own OpenAI-compatible provider when prompted. API keys are hidden while typing. Tavily search is optional.

## Commands

- `/help` show commands
- `/setup` configure provider and keys
- `/search QUERY` search via Tavily
- `/plan TASK` generate a task plan
- `/tools` list registered tools and permission levels
- `/check OPERATION` run a fixed workspace check: `python_version`, `git_status`, `git_diff_stat`, `git_log`, `python_compile` or `python_tests`
- `/audit` show recent tool activity
- `/workspace` show the dedicated workspace path
- `/memory` list saved memory notes
- `/remember TEXT` save a user-approved note
- `/forget ID` delete a saved note
- `/clear` clear local conversation history after confirmation
- `/exit` quit

## Workspace tools

AllanVA creates a dedicated workspace at `~/allanva-workspace` by default. You can change it with the `ALLANVA_WORKSPACE` environment variable before starting AllanVA.

The AI can list folders and read UTF-8 text files only inside this workspace. Reads are limited to 64 KiB per file. It can propose creating or replacing a text file, but the terminal asks for approval for every write. Type `YES` to approve or anything else to decline. Declined writes do not create directories or change files. Paths outside the workspace, parent traversal and symbolic links are blocked.

## User-managed memory

Use `/remember TEXT` to save a note, `/memory` to review notes, and `/forget ID` to remove one. Notes are included as reference context in requests sent to your configured AI provider, so only save information you are comfortable sending to that provider. Conversation history and saved notes are separate; `/clear` clears conversation history but does not delete saved notes.

## Current capability status

Implemented: BYOK chat, encrypted local credentials, SQLite conversation history, user-managed persistent notes, task planning, Tavily search, allow-listed function calling, local time and Termux diagnostics, workspace listing/reading, approval-gated workspace writing and tool audit log.

Not implemented yet: arbitrary shell command execution, arbitrary device file access, voice, Android system control, scheduled automation and default-assistant integration. These remain planned and must have separate permission controls and tests.

## Security

Keep the vault passphrase safe. Losing it means encrypted keys cannot be recovered. Do not commit `~/.allanva`, paste keys into issues or share terminal logs containing secrets.
