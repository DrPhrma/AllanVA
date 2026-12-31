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


def _history_terms(query: str, maximum: int = 12) -> list[str]:
    """Extract bounded literal terms for safe FTS and LIKE queries."""
    terms = []
    for token in re.findall(r"[A-Za-z0-9_]{3,}", str(query or "").lower()):
        if token not in terms:
            terms.append(token)
        if len(terms) >= maximum:
            break
    return terms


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
        self.db.execute("""CREATE TABLE IF NOT EXISTS conversation_summary (
            id INTEGER PRIMARY KEY CHECK(id=1),
            summary TEXT NOT NULL,
            last_message_id INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self._fts_available = self._setup_history_index()
        self.db.commit()

    def _setup_history_index(self) -> bool:
        """Create a local full-text index, retaining LIKE search as a fallback."""
        try:
            existing = self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='message_fts'"
            ).fetchone()
            self.db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS message_fts USING "
                "fts5(role, content, content='messages', content_rowid='id', "
                "tokenize='porter unicode61')"
            )
            self.db.executescript("""
                CREATE TRIGGER IF NOT EXISTS messages_fts_insert AFTER INSERT ON messages BEGIN
                    INSERT INTO message_fts(rowid, role, content)
                    VALUES (new.id, new.role, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS messages_fts_delete AFTER DELETE ON messages BEGIN
                    INSERT INTO message_fts(message_fts, rowid, role, content)
                    VALUES ('delete', old.id, old.role, old.content);
                END;
                CREATE TRIGGER IF NOT EXISTS messages_fts_update AFTER UPDATE ON messages BEGIN
                    INSERT INTO message_fts(message_fts, rowid, role, content)
                    VALUES ('delete', old.id, old.role, old.content);
                    INSERT INTO message_fts(rowid, role, content)
                    VALUES (new.id, new.role, new.content);
                END;
            """)
            if not existing:
                self.db.execute("INSERT INTO message_fts(message_fts) VALUES('rebuild')")
            return True
        except sqlite3.OperationalError:
            # Some Python/SQLite builds omit FTS5. Conversation search remains usable.
            return False

    def add(self, role: str, content: str) -> int:
        safe_content = _redact_secrets(str(content))
        cursor = self.db.execute(
            "INSERT INTO messages(role,content) VALUES(?,?)", (role, safe_content)
        )
        self.db.commit()
        return int(cursor.lastrowid)

    def summary_state(self) -> dict:
        row = self.db.execute(
            "SELECT summary,last_message_id,updated_at FROM conversation_summary WHERE id=1"
        ).fetchone()
        return ({"summary": row[0], "last_message_id": row[1], "updated_at": row[2]}
                if row else {"summary": "", "last_message_id": 0})

    def messages_for_summary(self, keep_recent: int = 24, limit: int = 60) -> list[dict]:
        keep = max(8, min(int(keep_recent), 100))
        count = max(1, min(int(limit), 100))
        cutoff = self.db.execute(
            "SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?", (keep - 1,)
        ).fetchone()
        if not cutoff:
            return []
        state = self.summary_state()
        rows = self.db.execute(
            "SELECT id,role,content,created_at FROM messages "
            "WHERE id>? AND id<? ORDER BY id ASC LIMIT ?",
            (int(state.get("last_message_id", 0)), int(cutoff[0]), count),
        ).fetchall()
        return [
            {"id": row[0], "role": row[1], "content": row[2], "created_at": row[3]}
            for row in rows
        ]

    def history_candidates(self, limit: int = 40, exclude_recent: int = 24) -> list[dict]:
        """Return bounded older turns for model-assisted paraphrase retrieval."""
        count = max(1, min(int(limit), 60))
        keep = max(8, min(int(exclude_recent), 100))
        cutoff = self.db.execute(
            "SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?", (keep - 1,)
        ).fetchone()
        if not cutoff:
            return []
        rows = self.db.execute(
            "SELECT id,role,content,created_at FROM messages "
            "WHERE id<? ORDER BY id DESC LIMIT ?", (int(cutoff[0]), count)
        ).fetchall()
        return [
            {"id": row[0], "role": row[1], "content": row[2], "created_at": row[3]}
            for row in rows
        ]

    def save_summary(self, summary: str, last_message_id: int) -> None:
        clean = _redact_secrets(str(summary or "").strip())
        if not clean or len(clean) > 8000:
            raise ValueError("Conversation summary must contain 1 to 8000 characters.")
        last_id = int(last_message_id)
        if last_id < 0:
            raise ValueError("Summary message cursor is invalid.")
        self.db.execute(
            "INSERT INTO conversation_summary(id,summary,last_message_id) VALUES(1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET summary=excluded.summary, "
            "last_message_id=MAX(conversation_summary.last_message_id,excluded.last_message_id), "
            "updated_at=CURRENT_TIMESTAMP",
            (clean, last_id),
        )
        self.db.commit()

    def conversation_summary(self) -> str:
        return str(self.summary_state().get("summary") or "")

    def recent(self, limit: int = 16) -> list[dict]:
        rows = self.db.execute(
            "SELECT role,content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def search_history(self, query: str, limit: int = 8) -> list[dict]:
        """Rank relevant older turns with FTS5; fall back to bounded LIKE search."""
        terms = _history_terms(query)
        if not terms:
            return []
        bounded_limit = max(1, min(int(limit or 8), 12))
        newest = "(SELECT COALESCE(MAX(id), 0) FROM messages)"
        if self._fts_available:
            # Every token is quoted, so user text cannot inject FTS operators.
            match = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
            try:
                rows = self.db.execute(
                    "SELECT m.role, m.content, m.created_at "
                    "FROM message_fts JOIN messages m ON m.id = message_fts.rowid "
                    f"WHERE message_fts MATCH ? AND m.id < {newest} "
                    "ORDER BY bm25(message_fts), m.id DESC LIMIT ?",
                    (match, bounded_limit),
                ).fetchall()
                return [
                    {"role": role, "content": content[:1800], "created_at": created}
                    for role, content, created in rows
                ]
            except sqlite3.OperationalError:
                # A damaged or incompatible FTS index must not disable chat memory.
                self._fts_available = False

        clauses = " OR ".join("lower(content) LIKE ?" for _ in terms)
        params = [f"%{term.replace('%', '')}%" for term in terms]
        params.append(bounded_limit)
        rows = self.db.execute(
            "SELECT role, content, created_at FROM messages "
            f"WHERE id < {newest} AND ({clauses}) ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [{"role": role, "content": content[:1800], "created_at": created}
                for role, content, created in rows]

    def record_tool_event(self, tool: str, outcome: str, details: dict):
        safe_details = _redact_secrets(json.dumps(details, ensure_ascii=False))
        self.db.execute(
            "INSERT INTO tool_audit(tool,outcome,details) VALUES(?,?,?)",
            (tool, outcome, safe_details[:4000]),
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
        self.db.execute("DELETE FROM conversation_summary")
        self.db.commit()

    def close(self):
        self.db.close()
