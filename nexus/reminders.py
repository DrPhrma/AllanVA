"""Local reminders with best-effort Termux JobScheduler delivery.

The Android JobScheduler polls every 15 minutes. Delivery is therefore not an
exact alarm and may be delayed by Android battery/background restrictions.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from nexus import phone

HOME = Path.home()
DATA_DIR = HOME / ".nexus"
DB_PATH = DATA_DIR / "reminders.sqlite3"
JOB_ID = 74032
MIN_INTERVAL_MS = 15 * 60 * 1000
RUNNER = DATA_DIR / "dispatch_reminders.sh"
_SECRET = re.compile(
    r"(?i)(?:\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,})\b|\b(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+)"
)


class ReminderError(ValueError):
    pass


def _connect():
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        due_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        sent_at TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        last_error TEXT NOT NULL DEFAULT ''
    )""")
    conn.commit()
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass
    return conn


def _parse_due(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ReminderError("due_at must be an ISO-8601 date/time with a timezone offset.")
    try:
        due = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReminderError("Use ISO-8601, for example 2027-01-02T09:00:00+05:30.") from exc
    if due.tzinfo is None or due.utcoffset() is None:
        raise ReminderError("Include a timezone offset. Local time without an offset is ambiguous.")
    now = datetime.now(timezone.utc)
    utc_due = due.astimezone(timezone.utc)
    if utc_due <= now:
        raise ReminderError("Reminder time must be in the future.")
    if (utc_due - now).total_seconds() > 5 * 365 * 86400:
        raise ReminderError("Reminder time must be within the next five years.")
    return utc_due


def add_reminder(title: str, due_at: str) -> dict:
    clean = " ".join(str(title or "").split())
    if not clean or len(clean) > 160:
        raise ReminderError("Reminder title must contain 1 to 160 characters.")
    if _SECRET.search(clean):
        raise ReminderError("Reminder title appears to contain a credential. It was not saved.")
    due = _parse_due(due_at)
    conn = _connect()
    try:
        count = conn.execute("SELECT COUNT(*) FROM reminders WHERE status='pending'").fetchone()[0]
        if count >= 500:
            raise ReminderError("The local reminder limit of 500 pending items has been reached.")
        cur = conn.execute(
            "INSERT INTO reminders(title,due_at,created_at) VALUES(?,?,?)",
            (clean, due.isoformat(), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        return {"ok": True, "id": int(cur.lastrowid), "title": clean,
                "due_at": due.isoformat(), "status": "pending"}
    finally:
        conn.close()


def list_reminders(limit: int = 50, include_sent: bool = False) -> dict:
    count = max(1, min(int(limit), 100))
    conn = _connect()
    try:
        sql = "SELECT id,title,due_at,status,sent_at,attempts,last_error FROM reminders"
        if not include_sent:
            sql += " WHERE status='pending'"
        sql += " ORDER BY due_at ASC LIMIT ?"
        rows = conn.execute(sql, (count,)).fetchall()
        return {"reminders": [dict(row) for row in rows], "count": len(rows)}
    finally:
        conn.close()


def delete_reminder(reminder_id: int) -> dict:
    if isinstance(reminder_id, bool) or not isinstance(reminder_id, int) or reminder_id < 1:
        raise ReminderError("Reminder ID must be a positive integer.")
    conn = _connect()
    try:
        cur = conn.execute("DELETE FROM reminders WHERE id=? AND status='pending'", (reminder_id,))
        conn.commit()
        if cur.rowcount == 0:
            return {"ok": False, "error": "No pending reminder with that ID."}
        return {"ok": True, "deleted_id": reminder_id}
    finally:
        conn.close()


def schedule_reminders() -> dict:
    command = shutil.which("termux-job-scheduler")
    if not command:
        return {"ok": False, "scheduled": False,
                "error": "termux-job-scheduler is unavailable. Install the Termux:API app and termux-api package."}
    runner_text = (
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "set -eu\n"
        'exec "$PREFIX/bin/python" -m nexus.reminders dispatch\n'
    )
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = RUNNER.with_suffix(".tmp")
    temp.write_text(runner_text, encoding="utf-8")
    os.chmod(temp, 0o700)
    temp.replace(RUNNER)
    os.chmod(RUNNER, 0o700)
    try:
        proc = subprocess.run(
            [command, "--script", str(RUNNER), "--job-id", str(JOB_ID),
             "--period-ms", str(MIN_INTERVAL_MS), "--persisted", "true",
             "--battery-not-low", "true"],
            capture_output=True, text=True, errors="replace",
            timeout=20, shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "scheduled": False,
                "error": "Could not schedule reminder delivery: " + type(exc).__name__}
    return {"ok": proc.returncode == 0, "scheduled": proc.returncode == 0,
            "job_id": JOB_ID, "interval_minutes": 15,
            "output": (proc.stdout or "")[:1000],
            "error": (proc.stderr or "")[:1000] or None}


def cancel_reminder_schedule() -> dict:
    command = shutil.which("termux-job-scheduler")
    if not command:
        return {"ok": False, "error": "termux-job-scheduler is unavailable."}
    try:
        proc = subprocess.run([command, "--cancel", "--job-id", str(JOB_ID)],
                              capture_output=True, text=True, errors="replace",
                              timeout=20, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": type(exc).__name__}
    return {"ok": proc.returncode == 0, "job_id": JOB_ID,
            "error": (proc.stderr or "")[:1000] or None}


def dispatch_due(now: datetime | None = None, notifier=None) -> dict:
    from nexus import termux_api
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    conn = _connect()
    sent, failed = [], []
    try:
        rows = conn.execute(
            "SELECT id,title,due_at FROM reminders WHERE status='pending' AND due_at<=? ORDER BY due_at LIMIT 50",
            (current.isoformat(),),
        ).fetchall()
        for row in rows:
            notification = notifier or termux_api._run_api
            result = notification([
                "termux-notification", "--id", str(row["id"]),
                "-t", "AllanVA reminder", "-c", row["title"],
            ])
            ok = isinstance(result, dict) and not result.get("error") and result.get("ok", True)
            if ok:
                conn.execute(
                    "UPDATE reminders SET status='sent',sent_at=?,last_error='' WHERE id=? AND status='pending'",
                    (current.isoformat(), int(row["id"])),
                )
                sent.append(int(row["id"]))
            else:
                error = str((result or {}).get("error") or "Notification delivery failed.")[:300]
                conn.execute(
                    "UPDATE reminders SET attempts=attempts+1,last_error=? WHERE id=? AND status='pending'",
                    (error, int(row["id"])),
                )
                failed.append({"id": int(row["id"]), "error": error})
        conn.commit()
    finally:
        conn.close()
    return {"ok": not failed, "sent_ids": sent, "failed": failed,
            "checked_at": current.isoformat()}


def _ics_escape(value: str) -> str:
    return (str(value).replace("\\", "\\\\")
            .replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n")
            .replace("\r", ""))


def _fold_ics_line(line: str) -> str:
    raw = line.encode("utf-8")
    chunks = []
    first = True
    while raw:
        limit = 75 if first else 74
        cut = min(limit, len(raw))
        while cut < len(raw) and cut > 0 and (raw[cut] & 0xC0) == 0x80:
            cut -= 1
        if cut == 0:
            cut = min(limit, len(raw))
        chunks.append(raw[:cut].decode("utf-8"))
        raw = raw[cut:]
        if raw:
            raw = b" " + raw
        first = False
    return "\r\n".join(chunks)


def _ics_target(path: str | None) -> Path:
    shared = Path(phone.SHARED).expanduser()
    roots = [shared, DATA_DIR]
    if path and str(path).strip():
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
    else:
        root = shared if shared.exists() else DATA_DIR
        target = root / ("Download/AllanVA/reminders.ics" if shared.exists()
                         else "exports/reminders.ics")
    raw_target = Path(os.path.abspath(str(target)))
    allowed = False
    for root in roots:
        raw_root = Path(os.path.abspath(str(root)))
        root_real = root.resolve()
        for candidate in (raw_root, root_real):
            try:
                relative = raw_target.parent.relative_to(candidate)
            except ValueError:
                continue
            probe = candidate
            for part in relative.parts:
                probe = probe / part
                if probe.exists() and probe.is_symlink():
                    raise ReminderError("Calendar export path cannot traverse symbolic links.")
            allowed = True
            break
        if allowed:
            break
    if not allowed:
        raise ReminderError("Calendar export must be inside shared phone storage or the NEXUS data folder.")
    if raw_target.suffix.lower() != ".ics":
        raise ReminderError("Calendar export filename must end in .ics.")
    if raw_target.exists() or raw_target.is_symlink():
        raise ReminderError("Calendar export already exists. Choose a new filename.")
    raw_target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return raw_target


def export_reminders_ics(path: str | None = None, include_sent: bool = False) -> dict:
    target = _ics_target(path)
    conn = _connect()
    try:
        sql = "SELECT id,title,due_at FROM reminders"
        if not include_sent:
            sql += " WHERE status='pending'"
        sql += " ORDER BY due_at ASC LIMIT 500"
        items = [dict(row) for row in conn.execute(sql).fetchall()]
    finally:
        conn.close()
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0",
        "PRODID:-//AllanVA//Local Reminders//EN",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
    ]
    for item in items:
        due = datetime.fromisoformat(item["due_at"]).astimezone(timezone.utc)
        lines.extend([
            "BEGIN:VEVENT",
            "UID:allanva-reminder-%s@local" % item["id"],
            "DTSTAMP:" + now,
            "DTSTART:" + due.strftime("%Y%m%dT%H%M%SZ"),
            "SUMMARY:" + _ics_escape(item["title"]),
            "DESCRIPTION:" + _ics_escape("Created by AllanVA. Local notification delivery is best-effort."),
            "STATUS:CONFIRMED",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    payload = ("\r\n".join(_fold_ics_line(line) for line in lines) + "\r\n").encode("utf-8")
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise ReminderError("Calendar export already exists. Choose a new filename.") from exc
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {"ok": True, "path": str(target), "events": len(items),
            "bytes": len(payload), "format": "iCalendar 2.0",
            "note": "Import this file into your calendar app. This is an export, not live account sync."}


def manage_reminders(args: dict) -> dict:
    action = str(args.get("action") or "list").lower()
    if action == "add":
        created = add_reminder(args.get("title"), args.get("due_at"))
        schedule = schedule_reminders()
        created["scheduler"] = schedule
        created["delivery_note"] = "Best-effort delivery via Android JobScheduler polling every 15 minutes; not an exact alarm."
        return created
    if action == "delete":
        result = delete_reminder(args.get("id"))
        if result.get("ok"):
            pending = list_reminders(1)["count"]
            result["scheduler"] = schedule_reminders() if pending else cancel_reminder_schedule()
        return result
    if action == "export":
        return export_reminders_ics(args.get("path"), bool(args.get("include_sent", False)))
    return list_reminders(args.get("limit", 50))


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "manage_reminders",
        "description": "Add, list, delete or export local reminders. Add requires an ISO-8601 date/time with timezone offset. Android JobScheduler delivery is best-effort and may be delayed up to 15 minutes or longer by battery restrictions. Add/delete/export require approval.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "delete", "export"]},
                "title": {"type": "string"},
                "due_at": {"type": "string"},
                "id": {"type": "integer"},
                "limit": {"type": "integer"},
                "path": {"type": "string"},
                "include_sent": {"type": "boolean"},
            },
            "required": ["action"],
        },
    },
}]
TOOLS = {"manage_reminders": manage_reminders}


def main():
    import argparse
    parser = argparse.ArgumentParser(prog="python -m nexus.reminders")
    parser.add_argument("action", choices=["dispatch"])
    args = parser.parse_args()
    print(json.dumps(dispatch_due(), ensure_ascii=False))


if __name__ == "__main__":
    main()
