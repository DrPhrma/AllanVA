"""Local SQLite conversation memory and tool audit log."""
import json
import os
import re
import sqlite3
from .security import APP_DIR

DB = APP_DIR / "memory.sqlite3"

_SECRET_PATTERNS = (
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,})\b"),
    re.compile(r"(?i)\b(api[_-]?key|password|passwd|secret|token)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)\bBearer\s+[^\s,;]+"),
)


def _contains_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)


def _redact_secrets(text: str) -> str:
    clean = text
    clean = _SECRET_PATTERNS[0].sub("[REDACTED]", clean)
    clean = _SECRET_PATTERNS[1].sub(lambda m: m.group(1) + "=[REDACTED]", clean)
    clean = _SECRET_PATTERNS[2].sub("Bearer [REDACTED]", clean)
    return clean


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
        self.db.execute("""CREATE TABLE IF NOT EXISTS saved_notes (
            id INTEGER PRIMARY KEY, content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self.db.commit()

    def add(self, role: str, content: str):
        safe_content = _redact_secrets(str(content))
        self.db.execute("INSERT INTO messages(role,content) VALUES(?,?)", (role, safe_content))
        self.db.commit()

    def recent(self, limit: int = 16) -> list[dict]:
        rows = self.db.execute(
            "SELECT role,content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def search_history(self, query: str, limit: int = 8) -> list[dict]:
        """Find relevant older conversation turns, excluding the current newest message."""
        terms = []
        for token in re.findall(r"[A-Za-z0-9_]{3,}", str(query or "").lower()):
            if token not in terms:
                terms.append(token)
            if len(terms) >= 8:
                break
        if not terms:
            return []
        clauses = " OR ".join("lower(content) LIKE ?" for _ in terms)
        params = [f"%{term.replace('%', '')}%" for term in terms]
        params.append(max(1, min(int(limit or 8), 12)))
        rows = self.db.execute(
            "SELECT role, content, created_at FROM messages "
            "WHERE id < (SELECT COALESCE(MAX(id), 0) FROM messages) "
            f"AND ({clauses}) ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [{"role": role, "content": content[:1800], "created_at": created}
                for role, content, created in rows]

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

    def add_note(self, content: str) -> int:
        clean = content.strip()
        if not clean or len(clean) > 2000:
            raise ValueError("A memory note must contain 1 to 2000 characters.")
        if _contains_secret(clean):
            raise ValueError("Memory notes cannot contain API keys, passwords or tokens.")
        cursor = self.db.execute("INSERT INTO saved_notes(content) VALUES(?)", (clean,))
        self.db.commit()
        return int(cursor.lastrowid)

    def saved_notes(self, limit: int = 30) -> list[tuple]:
        return self.db.execute(
            "SELECT id,content,created_at FROM saved_notes ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def delete_note(self, note_id: int) -> bool:
        cursor = self.db.execute("DELETE FROM saved_notes WHERE id=?", (note_id,))
        self.db.commit()
        return cursor.rowcount > 0

    def clear(self):
        self.db.execute("DELETE FROM messages")
        self.db.commit()

    def close(self):
        self.db.close()
