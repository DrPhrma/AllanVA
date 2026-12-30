"""Background entry point for fixed, read-only diagnostics."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from nexus.doctor import run_diagnostics
from nexus.security_scan import scan_repository


def main() -> int:
    root = Path.home() / ".nexus"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = run_diagnostics(check_network=False, check_credentials=False)
    security = scan_repository()
    record = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "healthy_core": bool(result.get("healthy_core")),
        "missing_binaries": result.get("missing_binaries", []),
        "missing_modules": result.get("missing_modules", []),
        "storage_and_db": result.get("storage_and_db", {}),
        "suggestions": result.get("suggestions", []),
        "security_scan": {
            "ok": bool(security.get("ok")),
            "finding_count": int(security.get("finding_count", 0)),
            "findings": security.get("findings", [])[:25],
        },
    }
    path = root / "scheduled_diagnostics.jsonl"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    os.chmod(path, 0o600)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
