# AllanVA

AllanVA is a BYOK-first, local-first AI assistant being developed for Termux.

## Current focus

The first milestone is a working Python assistant in Termux. Android UI and Google Assistant-style integration are deliberately deferred until the Termux runtime is reliable.

## Principles

- Bring your own AI provider key and Tavily key. No developer-owned fallback credentials.
- Credentials are encrypted locally with a passphrase-derived key. The passphrase is not saved.
- Conversation history is stored locally in SQLite.
- No cloud account or AllanVA backend is required.
- Network requests occur only to the provider and Tavily endpoints configured/used by the user.
- Tools must be permission-gated, auditable and honest about what they did.

## Termux installation

```sh
pkg update && pkg upgrade
pkg install python git
git clone https://github.com/DrPhrma/AllanVA.git
cd AllanVA
git checkout development/termux-agent-core
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .
allanva
```

On first run, create a vault passphrase, then configure an OpenAI-compatible provider. Enter your own API key when prompted. API keys are hidden while typing. You can configure Tavily or skip it and add it later with `/setup`.

## Commands

- `/help` show commands
- `/setup` configure provider and keys
- `/search QUERY` search via Tavily
- `/plan TASK` ask the configured model to produce a plan
- `/clear` clear local conversation history after confirmation
- `/exit` quit

## Status

The current Termux milestone provides provider-backed chat, encrypted BYOK setup, local conversation history, task planning and Tavily search. It does not yet provide autonomous tool execution, voice, Android system control, scheduled automation or unrestricted terminal execution. Those will be implemented as separate permission-controlled modules and tested before being marked complete.

## Security notes

Keep the vault passphrase safe. Losing it means the encrypted keys cannot be recovered. The encrypted vault lives under `~/.allanva` (or `ALLANVA_HOME` if set). Do not commit that directory, paste keys into issues, or share terminal logs containing secrets.
