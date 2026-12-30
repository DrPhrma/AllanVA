"""Safe Termux JobScheduler integration for fixed local diagnostics only."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

JOB_ID = 74031
MIN_INTERVAL_MINUTES = 15
MAX_INTERVAL_MINUTES = 7 * 24 * 60
NEXUS_DIR = Path.home() / ".nexus"
RUNNER = NEXUS_DIR / "scheduled_diagnostics.sh"


def _available() -> str | None:
    return shutil.which("termux-job-scheduler")


def _run(args: list[str]) -> dict:
    cmd = _available()
    if not cmd:
        return {"ok": False, "error": "termux-job-scheduler is unavailable. Install the Termux:API app and run pkg install termux-api."}
    try:
        proc = subprocess.run([cmd, *args], capture_output=True, text=True,
                              errors="replace", timeout=20, shell=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Termux JobScheduler command timed out."}
    except OSError as exc:
        return {"ok": False, "error": f"Could not start Termux JobScheduler: {type(exc).__name__}."}
    output = (proc.stdout or "").strip()[:2000]
    error = (proc.stderr or "").strip()[:1000]
    return {"ok": proc.returncode == 0, "returncode": proc.returncode,
            "output": output, "error": error or None}


def _ensure_runner() -> Path:
    NEXUS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(NEXUS_DIR, 0o700)
    except OSError:
        pass
    content = (
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "set -eu\n"
        'exec "$PREFIX/bin/python" -m nexus.scheduled_diagnostics\n'
    )
    tmp = RUNNER.with_suffix(".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o700)
    tmp.replace(RUNNER)
    os.chmod(RUNNER, 0o700)
    return RUNNER


def schedule_diagnostics(interval_minutes: int = 60, persisted: bool = False) -> dict:
    try:
        interval = int(interval_minutes)
    except (TypeError, ValueError):
        return {"ok": False, "error": "interval_minutes must be an integer."}
    if not MIN_INTERVAL_MINUTES <= interval <= MAX_INTERVAL_MINUTES:
        return {"ok": False, "error": f"Choose an interval from {MIN_INTERVAL_MINUTES} to {MAX_INTERVAL_MINUTES} minutes."}
    if not isinstance(persisted, bool):
        return {"ok": False, "error": "persisted must be true or false."}
    runner = _ensure_runner()
    result = _run([
        "--script", str(runner),
        "--job-id", str(JOB_ID),
        "--period-ms", str(interval * 60 * 1000),
        "--persisted", "true" if persisted else "false",
        "--battery-not-low", "true",
    ])
    result.update({"job_id": JOB_ID, "interval_minutes": interval,
                   "persisted": persisted, "task": "read_only_local_diagnostics"})
    return result


def pending_jobs() -> dict:
    result = _run(["--pending"])
    if result.get("ok"):
        lines = [line for line in (result.get("output") or "").splitlines()
                 if str(JOB_ID) in line]
        result["allanva_job"] = lines
        result["scheduled"] = bool(lines)
    return result


def cancel_diagnostics() -> dict:
    result = _run(["--cancel", "--job-id", str(JOB_ID)])
    result.update({"job_id": JOB_ID})
    return result


def read_diagnostics_log(limit: int = 20) -> dict:
    try:
        count = max(1, min(int(limit), 100))
    except (TypeError, ValueError):
        return {"ok": False, "error": "limit must be an integer from 1 to 100."}
    path = NEXUS_DIR / "scheduled_diagnostics.jsonl"
    if not path.is_file():
        return {"ok": True, "entries": [], "note": "No scheduled diagnostics have run yet."}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    except OSError as exc:
        return {"ok": False, "error": f"Could not read diagnostics log: {type(exc).__name__}."}
    return {"ok": True, "entries": lines}


def manage_schedule(args: dict) -> dict:
    action = str(args.get("action") or "status").strip().lower()
    if action == "schedule":
        return schedule_diagnostics(args.get("interval_minutes", 60),
                                    args.get("persisted", False))
    if action == "cancel":
        return cancel_diagnostics()
    if action == "logs":
        return read_diagnostics_log(args.get("limit", 20))
    return pending_jobs()


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "manage_diagnostics_schedule",
        "description": "List, schedule or cancel a fixed read-only local diagnostics job using Termux JobScheduler. Periodic intervals are at least 15 minutes. No user-supplied code or shell commands are run.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "schedule", "cancel", "logs"]},
                "interval_minutes": {"type": "integer"},
                "persisted": {"type": "boolean"},
                "limit": {"type": "integer"},
            },
            "required": ["action"],
        },
    },
}]
TOOLS = {"manage_diagnostics_schedule": manage_schedule}
