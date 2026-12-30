"""Local SQLite conversation memory and tool audit log."""
import json
import os
import sqlite3
from .security import APP_DIR

DB = APP_DIR / "memory.sqlite3"

class Memory:
    def __init__(self):
        APP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(DB)
        os.chmod(DB, 0o600)
        self.db.execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS tool_audit (
            id INTEGER PRIMARY KEY, tool TEXT NOT NULL, outcome TEXT NOT NULL,
            details TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self.db.commit()

    def add(self, role: str, content: str):
        self.db.execute("INSERT INTO messages(role,content) VALUES(?,?)", (role, content))
        self.db.commit()

    def recent(self, limit: int = 16) -> list[dict]:
        rows = self.db.execute(
            "SELECT role,content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def record_tool_event(self, tool: str, outcome: str, details: dict):
        self.db.execute(
            "INSERT INTO tool_audit(tool,outcome,details) VALUES(?,?,?)",
            (tool, outcome, json.dumps(details, ensure_ascii=False)[:4000]),
        )
        self.db.commit()

    def recent_tool_events(self, limit: int = 10) -> list[tuple]:
        return self.db.execute(
            "SELECT tool,outcome,created_at FROM tool_audit ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def clear(self):
        self.db.execute("DELETE FROM messages")
        self.db.commit()

    def close(self):
        self.db.close()
