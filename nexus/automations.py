"""Saved automation routines, safe editing and bounded execution history."""
from __future__ import annotations

import argparse
import json
import re
import time

from nexus import memory, shell

MIN_TIMEOUT = 5
MAX_TIMEOUT = 180
MAX_NAME = 60
MAX_PAYLOAD = 4000
MAX_DESCRIPTION = 200


def _ensure_tables(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS routines (
            name TEXT PRIMARY KEY,
            description TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'shell',
            action_payload TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            run_count INTEGER NOT NULL DEFAULT 0,
            last_status TEXT NOT NULL DEFAULT 'never_run',
            last_run_at REAL
        );
        CREATE TABLE IF NOT EXISTS routine_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            routine_name TEXT NOT NULL,
            status TEXT NOT NULL,
            output_summary TEXT NOT NULL DEFAULT '',
            ran_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS routine_runs_name_id
            ON routine_runs(routine_name, id DESC);
        """
    )
    conn.commit()


def _name(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("name must be text.")
    value = re.sub(r"[^a-z0-9_-]+", "_", raw.strip().lower()).strip("_-")
    if not value:
        raise ValueError("name is required and must contain letters or numbers.")
    if len(value) > MAX_NAME:
        raise ValueError(f"name must be {MAX_NAME} characters or fewer.")
    return value


def _kind(raw: str) -> str:
    if not isinstance(raw, str) or raw.strip().lower() not in ("shell", "python"):
        raise ValueError("kind must be 'shell' or 'python'.")
    return raw.strip().lower()


def _payload(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("payload is required.")
    if len(raw.encode("utf-8")) > MAX_PAYLOAD:
        raise ValueError(f"payload must be {MAX_PAYLOAD} bytes or fewer.")
    return raw.strip()


def _description(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("description must be text.")
    clean = raw.strip()
    if len(clean) > MAX_DESCRIPTION:
        raise ValueError(f"description must be {MAX_DESCRIPTION} characters or fewer.")
    return clean


def _timeout(raw) -> int:
    try:
        value = int(raw if raw is not None else 30)
    except (TypeError, ValueError):
        raise ValueError("timeout must be an integer.") from None
    if not MIN_TIMEOUT <= value <= MAX_TIMEOUT:
        raise ValueError(f"timeout must be between {MIN_TIMEOUT} and {MAX_TIMEOUT} seconds.")
    return value


def save_routine(name: str, kind: str, payload: str, description: str = "") -> dict:
    try:
        rname = _name(name)
        rkind = _kind(kind)
        action = _payload(payload)
        desc = _description(description)
    except ValueError as exc:
        return {"error": str(exc)}

    conn = memory.connect()
    try:
        _ensure_tables(conn)
        conn.execute(
            """
            INSERT INTO routines(name, description, kind, action_payload, enabled)
            VALUES(?,?,?,?,1)
            ON CONFLICT(name) DO UPDATE SET
                description=excluded.description,
                kind=excluded.kind,
                action_payload=excluded.action_payload,
                enabled=1
            """,
            (rname, desc, rkind, action),
        )
        conn.commit()
    finally:
        conn.close()
    return {"saved": True, "name": rname, "kind": rkind}


def edit_routine(name: str, kind: str | None = None,
                 payload: str | None = None,
                 description: str | None = None) -> dict:
    """Update only explicitly supplied fields; never executes the edited routine."""
    try:
        rname = _name(name)
        updates = {}
        if kind is not None:
            updates["kind"] = _kind(kind)
        if payload is not None:
            updates["action_payload"] = _payload(payload)
        if description is not None:
            updates["description"] = _description(description)
        if not updates:
            return {"error": "Provide at least one field to edit: kind, payload or description."}
    except ValueError as exc:
        return {"error": str(exc)}

    assignments = ", ".join(f"{column}=?" for column in updates)
    values = list(updates.values()) + [rname]
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        cur = conn.execute(
            f"UPDATE routines SET {assignments}, enabled=1 WHERE name=?", values
        )
        conn.commit()
        if not cur.rowcount:
            return {"edited": False, "name": rname,
                    "error": f"Routine '{rname}' not found."}
        return {"edited": True, "name": rname,
                "updated_fields": sorted(updates), "enabled": True}
    finally:
        conn.close()


def disable_routine(name: str) -> dict:
    try:
        rname = _name(name)
    except ValueError as exc:
        return {"error": str(exc)}
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        cur = conn.execute("UPDATE routines SET enabled=0 WHERE name=?", (rname,))
        conn.commit()
        return {"disabled": bool(cur.rowcount), "name": rname,
                "error": None if cur.rowcount else f"Routine '{rname}' not found."}
    finally:
        conn.close()


def delete_routine(name: str) -> dict:
    try:
        rname = _name(name)
    except ValueError as exc:
        return {"error": str(exc)}
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        cur = conn.execute("DELETE FROM routines WHERE name=?", (rname,))
        conn.commit()
        return {"deleted": bool(cur.rowcount), "name": rname,
                "history_preserved": True,
                "error": None if cur.rowcount else f"Routine '{rname}' not found."}
    finally:
        conn.close()


def run_routine(name: str, timeout: int = 30) -> dict:
    try:
        rname = _name(name)
        secs = _timeout(timeout)
    except ValueError as exc:
        return {"error": str(exc)}
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT name, kind, action_payload, enabled FROM routines WHERE name=?",
            (rname,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return {"error": f"Routine '{rname}' not found."}
    if not row["enabled"]:
        return {"error": f"Routine '{rname}' is disabled."}

    if row["kind"] == "python":
        result = shell.run_python(code=row["action_payload"], timeout=secs)
    else:
        result = shell.run_shell(command=row["action_payload"], timeout=secs)

    if not isinstance(result, dict):
        result = {"success": False, "error": "Routine runner returned an invalid result."}
    ok = bool(result.get("success"))
    if result.get("cancelled"):
        status = "cancelled"
    elif result.get("timed_out"):
        status = "timed_out"
    else:
        status = "ok" if ok else "failed"
    summary = (
        (result.get("stdout") or "") + "\n" +
        (result.get("stderr") or "") + (result.get("error") or "") +
        (result.get("cancelled") or "")
    ).strip()[:500]
    now = time.time()

    conn = memory.connect()
    try:
        _ensure_tables(conn)
        conn.execute(
            "UPDATE routines SET run_count=run_count+1, last_status=?, last_run_at=? WHERE name=?",
            (status, now, rname),
        )
        conn.execute(
            "INSERT INTO routine_runs(routine_name,status,output_summary,ran_at) VALUES(?,?,?,?)",
            (rname, status, summary, now),
        )
        conn.commit()
    finally:
        conn.close()

    return {"routine": rname, "status": status, "success": ok,
            "summary": summary, "detail": result}


def routine_history(name: str | None = None, limit: int = 20) -> dict:
    try:
        count = max(1, min(int(limit), 100))
        rname = _name(name) if name is not None else None
    except (TypeError, ValueError) as exc:
        return {"error": str(exc)}
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        if rname:
            rows = conn.execute(
                "SELECT routine_name,status,output_summary,ran_at FROM routine_runs "
                "WHERE routine_name=? ORDER BY id DESC LIMIT ?", (rname, count)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT routine_name,status,output_summary,ran_at FROM routine_runs "
                "ORDER BY id DESC LIMIT ?", (count,)
            ).fetchall()
        return {"runs": [
            {"routine": row["routine_name"], "status": row["status"],
             "summary": row["output_summary"],
             "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ran_at"]))}
            for row in rows
        ]}
    finally:
        conn.close()


def list_routines() -> dict:
    conn = memory.connect()
    try:
        _ensure_tables(conn)
        rows = conn.execute(
            "SELECT name,description,kind,enabled,run_count,last_status,last_run_at "
            "FROM routines ORDER BY name ASC"
        ).fetchall()
        return {
            "routines": [
                {"name": row["name"], "description": row["description"],
                 "kind": row["kind"], "enabled": bool(row["enabled"]),
                 "run_count": row["run_count"], "last_status": row["last_status"],
                 "last_run": time.strftime("%Y-%m-%d %H:%M", time.localtime(row["last_run_at"]))
                 if row["last_run_at"] else None}
                for row in rows
            ],
            "recent_runs": routine_history(limit=10)["runs"],
        }
    finally:
        conn.close()


def _tool_routine(args: dict) -> dict:
    if not isinstance(args, dict):
        return {"error": "Arguments must be a JSON object."}
    action = str(args.get("action") or "list").strip().lower()
    if action == "save":
        return save_routine(args.get("name") or "", args.get("kind") or "shell",
                            args.get("payload") or "", args.get("description") or "")
    if action == "edit":
        return edit_routine(args.get("name") or "", args.get("kind"),
                            args.get("payload"), args.get("description"))
    if action == "run":
        return run_routine(args.get("name") or "", args.get("timeout", 30))
    if action == "disable":
        return disable_routine(args.get("name") or "")
    if action == "delete":
        return delete_routine(args.get("name") or "")
    if action == "history":
        return routine_history(args.get("name"), args.get("limit", 20))
    if action == "list":
        return list_routines()
    return {"error": "action must be save, edit, run, list, history, disable or delete."}


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "manage_routine",
        "description": (
            "Save, edit, list, inspect execution history, run with the normal "
            "shell/Python approval gate, disable or delete a named routine. "
            "Editing never executes code. Deleting preserves run history."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string",
                           "enum": ["save", "edit", "run", "list", "history", "disable", "delete"]},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "kind": {"type": "string", "enum": ["shell", "python"]},
                "payload": {"type": "string"},
                "timeout": {"type": "integer", "minimum": MIN_TIMEOUT, "maximum": MAX_TIMEOUT},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
}]
TOOLS = {"manage_routine": _tool_routine}


def main() -> None:
    parser = argparse.ArgumentParser(prog="nexus.automations")
    sub = parser.add_subparsers(dest="cmd", required=True)
    save = sub.add_parser("save")
    save.add_argument("name")
    save.add_argument("kind", choices=["shell", "python"])
    save.add_argument("payload")
    save.add_argument("--desc", default="")
    edit = sub.add_parser("edit")
    edit.add_argument("name")
    edit.add_argument("--kind", choices=["shell", "python"])
    edit.add_argument("--payload")
    edit.add_argument("--desc")
    run = sub.add_parser("run")
    run.add_argument("name")
    run.add_argument("--timeout", type=int, default=30)
    history = sub.add_parser("history")
    history.add_argument("--name")
    history.add_argument("--limit", type=int, default=20)
    sub.add_parser("list")
    disable = sub.add_parser("disable")
    disable.add_argument("name")
    delete = sub.add_parser("delete")
    delete.add_argument("name")
    args = parser.parse_args()
    if args.cmd == "save":
        result = save_routine(args.name, args.kind, args.payload, args.desc)
    elif args.cmd == "edit":
        result = edit_routine(args.name, args.kind, args.payload, args.desc)
    elif args.cmd == "run":
        result = run_routine(args.name, args.timeout)
    elif args.cmd == "history":
        result = routine_history(args.name, args.limit)
    elif args.cmd == "disable":
        result = disable_routine(args.name)
    elif args.cmd == "delete":
        result = delete_routine(args.name)
    else:
        result = list_routines()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
