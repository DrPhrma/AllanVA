"""Read-only security checks for the AllanVA source tree and local vault permissions."""
from __future__ import annotations

import os
import re
from pathlib import Path

from allanva.security import APP_DIR

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache",
             ".mypy_cache", "build", "dist", ".idea"}
MAX_FILES = 5000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FINDINGS = 100

SECRET_RULES = (
    ("provider_or_service_token",
     re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{20,}|AKIA[0-9A-Z]{16})\b")),
    ("private_key_material",
     re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
LEGACY_KEY_NAMES = {
    "GROQ_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY", "LOCAL_AI_API_KEY", "TAVILY_API_KEY",
}


def _permission_finding(path: Path, label: str) -> dict | None:
    if not path.exists():
        return None
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        return {"type": "permission_check_failed", "path": label}
    if mode & 0o077:
        return {"type": "permissions_too_open", "path": label,
                "mode": oct(mode), "expected": "owner-only access"}
    return None


def scan_repository() -> dict:
    root = PROJECT_ROOT.resolve()
    findings = []
    scanned = 0
    skipped_large = 0
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for filename in files:
            path = Path(current) / filename
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                size = path.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES:
                skipped_large += 1
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            scanned += 1
            for line_number, line in enumerate(text.splitlines(), 1):
                for rule, pattern in SECRET_RULES:
                    if pattern.search(line):
                        findings.append({
                            "type": "possible_secret",
                            "rule": rule,
                            "path": str(path.relative_to(root)),
                            "line": line_number,
                        })
                        break
                if len(findings) >= MAX_FINDINGS or scanned >= MAX_FILES:
                    break
            if len(findings) >= MAX_FINDINGS or scanned >= MAX_FILES:
                break
        if len(findings) >= MAX_FINDINGS or scanned >= MAX_FILES:
            break

    for path, label in (
        (APP_DIR, "~/.allanva"),
        (APP_DIR / "vault.bin", "~/.allanva/vault.bin"),
        (APP_DIR / "vault.salt", "~/.allanva/vault.salt"),
    ):
        issue = _permission_finding(path, label)
        if issue:
            findings.append(issue)

    legacy_env = Path.home() / ".nexus" / ".env"
    if legacy_env.is_file():
        try:
            for line_number, line in enumerate(
                legacy_env.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                key = line.split("=", 1)[0].strip() if "=" in line else ""
                if key in LEGACY_KEY_NAMES and line.split("=", 1)[1].strip():
                    findings.append({
                        "type": "legacy_plaintext_credential",
                        "path": "~/.nexus/.env",
                        "line": line_number,
                        "key_name": key,
                    })
        except OSError:
            findings.append({"type": "legacy_env_unreadable", "path": "~/.nexus/.env"})

    old_tavily = Path.home() / ".nexus_tavily_key"
    if old_tavily.is_file():
        findings.append({
            "type": "legacy_plaintext_credential",
            "path": "~/.nexus_tavily_key",
            "note": "Move this credential into AllanVA /setup, then remove the old plaintext file manually.",
        })

    return {
        "ok": not findings,
        "scope": "AllanVA repository and credential-file permissions only",
        "files_scanned": scanned,
        "files_skipped_large": skipped_large,
        "findings": findings[:MAX_FINDINGS],
        "finding_count": len(findings),
        "truncated": len(findings) > MAX_FINDINGS,
        "note": "Possible-secret matches show file paths and line numbers only. Secret values are never returned. This is a heuristic scan, not proof that a file is malicious or safe.",
    }


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "run_security_scan",
        "description": "Run a read-only heuristic secret and local vault-permission scan on the AllanVA repository only. It never prints secret values or scans phone storage.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}]
TOOLS = {"run_security_scan": lambda _args: scan_repository()}
