"""Local SQLite conversation memory."""
from pathlib import Path
import os, sqlite3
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
        self.db.commit()

    def add(self, role: str, content: str):
        self.db.execute("INSERT INTO messages(role,content) VALUES(?,?)", (role, content))
        self.db.commit()

    def recent(self, limit: int = 16) -> list[dict]:
        rows = self.db.execute(
            "SELECT role,content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def clear(self):
        self.db.execute("DELETE FROM messages")
        self.db.commit()

    def close(self):
        self.db.close()
