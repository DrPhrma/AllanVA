# NEXUS capability migration

This branch ports the NEXUS Python package into AllanVA without changing the original NEXUS repository.

## Source snapshot

- Source repository: `ABHVIKisAFK/nexus`
- Source branch: `main`
- Source tree commit: `3102ab4ab92b94a09c278e9bb9284e90a87be817`
- Port branch: `development/nexus-capability-port`

All 45 Python modules from the NEXUS package are preserved under `nexus/`. The original README is retained at `docs/NEXUS_ORIGINAL_README.md`. The NEXUS security watcher is installed as `.github/workflows/security-watch.yml`.

## BYOK bridge

`nexus.config.configure_byok()` receives the provider object already decrypted by AllanVA. NEXUS's provider and router use that in-memory configuration. They do not read or write `~/.nexus/.env`. AllanVA remains the only credential setup and storage interface.

The current vault supports one OpenAI-compatible HTTPS provider. NEXUS's original multi-provider adapter code is preserved, but provider switching is intentionally constrained to the configured AllanVA BYOK provider until encrypted multi-provider vault support exists.

## Runtime integration

`allanva.tools.ToolRegistry` merges NEXUS schemas and handlers into the AllanVA tool registry. Shell and Python execution, app launches, Android actions, installs/downloads, notifications, speech, clipboard writes, routines and Git actions require an AllanVA approval. NEXUS's file-management functions retain their own on-screen confirmation gates.

Optional NEXUS modules may still require extra Termux packages, Android companion apps or permissions. Registration does not mean every optional capability is available on every device.

## Verification

Run:

```sh
python -m compileall -q allanva nexus tests
python -m unittest discover -s tests -v
```

CI covers syntax and unit tests. Real-device verification is still required for Termux:API, storage, OCR, voice, app control and other Android-specific features.
