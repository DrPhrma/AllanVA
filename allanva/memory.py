"""Local SQLite conversation memory and tool audit log."""
import copy
import json
import math
import os
import re
import sqlite3
import unicodedata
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


def _redact_json_value(value):
    """Redact string leaves before JSON encoding so the serialized JSON stays valid."""
    if isinstance(value, str):
        return _redact_secrets(value)
    if isinstance(value, list):
        return [_redact_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact_json_value(item) for key, item in value.items()}
    return value


def _sanitize_checkpoint_url(value: str) -> str:
    return "[redacted-url]"


def _sanitize_tool_arguments(name: str, arguments) -> dict:
    """Remove private text and URL credentials from resumable tool arguments."""
    safe = copy.deepcopy(arguments) if isinstance(arguments, dict) else {}
    if name == "compose_email_draft":
        return {"to": ["[redacted]"], "cc": [], "subject": "[redacted]", "body": "[redacted]"}
    if name == "type_text":
        return {"text": "[redacted]"}
    if name == "search_chat_export":
        return {"query": "[redacted]", "path": "[redacted]"}
    if name == "browser_fill":
        if "value" in safe:
            safe["value"] = "[redacted]"
    elif name in {"speak_text", "speak_aloud", "send_notification"}:
        for key in ("text", "body", "message"):
            if key in safe:
                safe[key] = "[redacted]"
    elif name == "clipboard":
        for key in ("text", "value"):
            if key in safe:
                safe[key] = "[redacted]"
    if name in {"download_file", "browser_navigate"}:
        url = safe.get("url")
        if isinstance(url, str):
            safe["url"] = _sanitize_checkpoint_url(url)
    return safe


def _sanitize_agent_run_messages(messages):
    """Keep resumable tool structure while omitting private UI, clipboard and draft content."""
    safe = copy.deepcopy(messages)
    tool_names = {}
    for message in safe:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                if not isinstance(function, dict):
                    continue
                name = function.get("name", "")
                call_id = call.get("id", "")
                if call_id:
                    tool_names[call_id] = name
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except (ValueError, TypeError):
                    arguments = {}
                function["arguments"] = json.dumps(
                    _sanitize_tool_arguments(name, arguments), ensure_ascii=False
                )
        elif message.get("role") == "tool":
            name = tool_names.get(message.get("tool_call_id"), "")
            if name in {"inspect_screen", "browser_snapshot", "listen_speech",
                        "clipboard", "search_chat_export"}:
                message["content"] = json.dumps({
                    "ok": True, "content_not_stored": True,
                    "note": "Private screen, transcript, chat-export or clipboard content was omitted from the persistent run checkpoint."
                })
            elif name in {"browser_navigate", "browser_click", "browser_status"}:
                try:
                    result = json.loads(message.get("content") or "{}")
                except (ValueError, TypeError):
                    result = {}
                if isinstance(result, dict):
                    payload = result.get("result") if isinstance(result.get("result"), dict) else result
                    if isinstance(payload.get("url"), str):
                        payload["url"] = _sanitize_checkpoint_url(payload["url"])
                    for page in payload.get("pages") or []:
                        if isinstance(page, dict) and isinstance(page.get("url"), str):
                            page["url"] = _sanitize_checkpoint_url(page["url"])
                    message["content"] = json.dumps(result, ensure_ascii=False)
    return safe

def _history_terms(query: str, maximum: int = 12) -> list[str]:
    """Extract bounded literal terms for safe FTS and LIKE queries."""
    terms = []
    for token in re.findall(r"[A-Za-z0-9_]{3,}", str(query or "").lower()):
        if token not in terms:
            terms.append(token)
        if len(terms) >= maximum:
            break
    return terms

def _history_similarity_key(text: str) -> tuple[str, set[str]]:
    """Normalize a history excerpt for conservative local duplicate detection."""
    normalized = unicodedata.normalize("NFKC", str(text or "")).casefold()
    tokens = re.findall(r"[^\\W_]+", normalized, flags=re.UNICODE)
    return " ".join(tokens), set(tokens)


def _deduplicate_history_rows(rows: list[dict], limit: int) -> list[dict]:
    """Collapse exact and very-near duplicate excerpts without remote calls.

    Near-duplicate matching is deliberately conservative and bounded to the
    small result set returned by the history index.
    """
    selected = []
    keys = []
    for row in rows:
        normalized, tokens = _history_similarity_key(row.get("content", ""))
        if not normalized:
            continue
        duplicate = False
        for previous_text, previous_tokens in keys:
            if normalized == previous_text:
                duplicate = True
                break
            if len(tokens) < 6 or len(previous_tokens) < 6:
                continue
            overlap = len(tokens & previous_tokens)
            union = len(tokens | previous_tokens)
            jaccard = overlap / union if union else 0.0
            containment = overlap / min(len(tokens), len(previous_tokens))
            if jaccard >= 0.84 or containment >= 0.94:
                duplicate = True
                break
        if duplicate:
            continue
        selected.append(row)
        keys.append((normalized, tokens))
        if len(selected) >= limit:
            break
    return selected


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
        self.db.execute("""CREATE TABLE IF NOT EXISTS memory_settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS message_embeddings (
            message_id INTEGER NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            dimensions INTEGER NOT NULL,
            vector_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(message_id, provider, model),
            FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE)""")
        embedding_pk = [
            row[1] for row in sorted(
                (row for row in self.db.execute("PRAGMA table_info(message_embeddings)").fetchall()
                 if row[5]),
                key=lambda row: row[5],
            )
        ]
        if embedding_pk != ["message_id", "provider", "model"]:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.execute("DROP TABLE IF EXISTS message_embeddings_new")
                self.db.execute("""CREATE TABLE message_embeddings_new (
                    message_id INTEGER NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    dimensions INTEGER NOT NULL,
                    vector_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(message_id, provider, model),
                    FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE)""")
                self.db.execute(
                    "INSERT OR REPLACE INTO message_embeddings_new "
                    "(message_id,provider,model,dimensions,vector_json,created_at) "
                    "SELECT message_id,provider,model,dimensions,vector_json,created_at "
                    "FROM message_embeddings"
                )
                self.db.execute("DROP TABLE message_embeddings")
                self.db.execute("ALTER TABLE message_embeddings_new RENAME TO message_embeddings")
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
        self.db.execute("CREATE INDEX IF NOT EXISTS message_embeddings_lookup "
                        "ON message_embeddings(provider,model,message_id)")
        self.db.execute("""CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            messages_json TEXT NOT NULL,            current_tool_json TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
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
                    "SELECT m.id, m.role, m.content, m.created_at "
                    "FROM message_fts JOIN messages m ON m.id = message_fts.rowid "
                    f"WHERE message_fts MATCH ? AND m.id < {newest} "
                    "ORDER BY bm25(message_fts), m.id DESC LIMIT ?",
                    (match, bounded_limit),
                ).fetchall()
                return _deduplicate_history_rows(
                    [{"id": message_id, "role": role, "content": content[:1800],
                      "created_at": created}
                     for message_id, role, content, created in rows],
                    bounded_limit,
                )
            except sqlite3.OperationalError:
                # A damaged or incompatible FTS index must not disable chat memory.
                self._fts_available = False

        clauses = " OR ".join("lower(content) LIKE ?" for _ in terms)
        params = [f"%{term.replace('%', '')}%" for term in terms]
        params.append(bounded_limit)
        rows = self.db.execute(
            "SELECT id, role, content, created_at FROM messages "
            f"WHERE id < {newest} AND ({clauses}) ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return _deduplicate_history_rows(
            [{"id": message_id, "role": role, "content": content[:1800],
              "created_at": created}
             for message_id, role, content, created in rows],
            bounded_limit,
        )

    def set_embeddings(self, enabled: bool, model: str = "", provider: str = "") -> dict:
        """Opt in/out of remote embedding calls; disabled by default."""
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean.")
        if enabled:
            selected_model = str(model or "").strip()
            selected_provider = str(provider or "").strip().lower()
            if not selected_model or len(selected_model) > 160:
                raise ValueError("Enter an embedding model ID (1 to 160 characters).")
            if not selected_provider:
                raise ValueError("An active provider name is required.")
            self.db.execute(
                "INSERT INTO memory_settings(key,value) VALUES('embeddings_enabled','1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'"
            )
            self.db.execute(
                "INSERT INTO memory_settings(key,value) VALUES('embedding_model',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (selected_model,)
            )
            self.db.execute(
                "INSERT INTO memory_settings(key,value) VALUES('embedding_provider',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (selected_provider,)
            )
        else:
            self.db.execute(
                "INSERT INTO memory_settings(key,value) VALUES('embeddings_enabled','0') "
                "ON CONFLICT(key) DO UPDATE SET value='0'"
            )
            self.db.execute("DELETE FROM message_embeddings")
        self.db.commit()
        return self.embedding_settings()

    def embedding_settings(self) -> dict:
        rows = dict(self.db.execute(
            "SELECT key,value FROM memory_settings WHERE key IN "
            "('embeddings_enabled','embedding_model','embedding_provider')"
        ).fetchall())
        provider = rows.get("embedding_provider", "")
        model = rows.get("embedding_model", "")
        total = self.db.execute("SELECT COUNT(*) FROM message_embeddings").fetchone()[0]
        if provider and model:
            count = self.db.execute(
                "SELECT COUNT(*) FROM message_embeddings WHERE provider=? AND model=?",
                (provider, model),            ).fetchone()[0]
            cutoff = self.db.execute(
                "SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET 23"
            ).fetchone()
            pending = 0
            if rows.get("embeddings_enabled") == "1" and cutoff:
                pending = self.db.execute(
                    "SELECT COUNT(*) FROM messages m WHERE m.id<? AND NOT EXISTS "
                    "(SELECT 1 FROM message_embeddings e WHERE e.message_id=m.id "
                    "AND e.provider=? AND e.model=?)",
                    (int(cutoff[0]), provider, model),
                ).fetchone()[0]
        else:
            count = 0
            pending = 0
        return {
            "enabled": rows.get("embeddings_enabled") == "1",
            "model": model,
            "provider": provider,
            "indexed_messages": int(count),
            "pending_messages": int(pending),
            "total_indexed_messages": int(total),
            "privacy": "When enabled, older redacted conversation turns and each search query are sent to the configured embedding provider.",
        }

    def embedding_candidates(self, provider: str, model: str, limit: int = 24,
                             exclude_recent: int = 24) -> list[dict]:
        count = max(1, min(int(limit), 48))
        keep = max(8, min(int(exclude_recent), 100))
        cutoff = self.db.execute(
            "SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?", (keep - 1,)
        ).fetchone()
        if not cutoff:
            return []
        rows = self.db.execute(
            "SELECT m.id,m.content FROM messages m LEFT JOIN message_embeddings e "
            "ON e.message_id=m.id AND e.provider=? AND e.model=? "
            "WHERE m.id<? AND e.message_id IS NULL ORDER BY m.id DESC LIMIT ?",
            (provider, model, int(cutoff[0]), count),
        ).fetchall()
        return [{"id": int(row[0]), "content": row[1][:1800]} for row in rows]

    def save_embedding(self, message_id: int, provider: str, model: str,
                       vector: list[float]) -> None:
        if not isinstance(vector, list) or not 8 <= len(vector) <= 4096:
            raise ValueError("Embedding vector dimensions are invalid.")
        clean = []
        for value in vector:
            number = float(value)
            if not math.isfinite(number):
                raise ValueError("Embedding contains a non-finite value.")
            clean.append(number)
        self.db.execute(
            "INSERT INTO message_embeddings(message_id,provider,model,dimensions,vector_json) "
            "VALUES(?,?,?,?,?) ON CONFLICT(message_id,provider,model) DO UPDATE SET "
            "provider=excluded.provider,model=excluded.model,dimensions=excluded.dimensions,"
            "vector_json=excluded.vector_json,created_at=CURRENT_TIMESTAMP",
            (int(message_id), str(provider), str(model), len(clean),
             json.dumps(clean, separators=(",", ":"))),
        )
        self.db.commit()

    def search_embeddings(self, vector: list[float], provider: str, model: str,
                          limit: int = 6, exclude_recent: int = 24,
                          minimum_score: float = 0.25) -> list[dict]:
        if not isinstance(vector, list) or not vector:
            return []
        query = [float(value) for value in vector]
        if any(not math.isfinite(value) for value in query):
            return []
        qnorm = math.sqrt(sum(value * value for value in query))
        if not qnorm:
            return []
        keep = max(8, min(int(exclude_recent), 100))
        cutoff = self.db.execute(
            "SELECT id FROM messages ORDER BY id DESC LIMIT 1 OFFSET ?", (keep - 1,)
        ).fetchone()
        if not cutoff:
            return []
        rows = self.db.execute(
            "SELECT m.id,m.role,m.content,m.created_at,e.dimensions,e.vector_json "
            "FROM message_embeddings e JOIN messages m ON m.id=e.message_id "
            "WHERE e.provider=? AND e.model=? AND m.id<? ORDER BY m.id DESC LIMIT 2000",
            (str(provider), str(model), int(cutoff[0])),
        ).fetchall()
        ranked = []
        for row in rows:
            if int(row[4]) != len(query):
                continue
            try:
                candidate = json.loads(row[5])
                if not isinstance(candidate, list) or len(candidate) != len(query):
                    continue
                values = [float(value) for value in candidate]
                if any(not math.isfinite(value) for value in values):
                    continue
                norm = math.sqrt(sum(value * value for value in values))
                if not norm:
                    continue
                score = sum(a * b for a, b in zip(query, values)) / (qnorm * norm)
            except (ValueError, TypeError, json.JSONDecodeError):
                continue
            if score >= float(minimum_score):
                ranked.append((score, row))
        ranked.sort(key=lambda item: (item[0], int(item[1][0])), reverse=True)
        return [
            {"id": int(row[0]), "role": row[1], "content": row[2][:1800],
             "created_at": row[3], "similarity": round(score, 4)}
            for score, row in ranked[:max(1, min(int(limit), 12))]
        ]

    def create_agent_run(self, messages: list[dict], metadata: dict | None = None) -> str:
        import uuid
        run_id = uuid.uuid4().hex[:16]
        self.save_agent_run(run_id, messages, status="running",
                            metadata=metadata or {}, create=True)
        return run_id

    def save_agent_run(self, run_id: str, messages: list[dict], status: str = "running",
                       current_tool: dict | None = None,
                       metadata: dict | None = None, last_error: str = "",
                       create: bool = False) -> None:
        allowed = {"running", "model_call", "tool_started", "paused", "failed", "completed"}
        if status not in allowed:
            raise ValueError("Invalid agent run status.")
        if not isinstance(messages, list):
            raise ValueError("Agent run messages must be a list.")
        safe_messages = _sanitize_agent_run_messages(messages)
        serialized = json.dumps(_redact_json_value(safe_messages), ensure_ascii=False)
        if len(serialized.encode("utf-8")) > 1024 * 1024:
            raise ValueError("Agent run context exceeds the 1 MiB storage limit.")
        safe_tool = copy.deepcopy(current_tool) if current_tool else None
        if safe_tool:
            safe_tool["arguments"] = _sanitize_tool_arguments(
                str(safe_tool.get("name") or ""), safe_tool.get("arguments")
            )
            pending = safe_tool.get("remaining_calls")
            if isinstance(pending, list):
                for item in pending:
                    if isinstance(item, dict):
                        item["arguments"] = _sanitize_tool_arguments(
                            str(item.get("name") or ""), item.get("arguments")
                        )
        tool_json = json.dumps(_redact_json_value(safe_tool), ensure_ascii=False) if safe_tool else ""
        metadata_json = json.dumps(_redact_json_value(metadata or {}), ensure_ascii=False)
        if len(tool_json) > 12000 or len(metadata_json) > 12000:
            raise ValueError("Agent run metadata is too large.")
        if create:
            self.db.execute(
                "INSERT INTO agent_runs(run_id,status,messages_json,current_tool_json,metadata_json,last_error) "
                "VALUES(?,?,?,?,?,?)",
                (run_id, status, serialized, tool_json, metadata_json, _redact_secrets(str(last_error)[:500])),
            )
        else:
            cur = self.db.execute(
                "UPDATE agent_runs SET status=?,messages_json=?,current_tool_json=?,"
                "metadata_json=?,last_error=?,updated_at=CURRENT_TIMESTAMP WHERE run_id=?",
                (status, serialized, tool_json, metadata_json, _redact_secrets(str(last_error)[:500]), run_id),
            )
            if cur.rowcount == 0:
                raise ValueError("Agent run was not found.")
        self.db.commit()

    def load_agent_run(self, run_id: str) -> dict | None:
        row = self.db.execute(
            "SELECT run_id,status,messages_json,current_tool_json,metadata_json,last_error,created_at,updated_at "
            "FROM agent_runs WHERE run_id=?", (str(run_id),)
        ).fetchone()
        if not row:
            return None
        try:
            messages = json.loads(row[2])
            current_tool = json.loads(row[3]) if row[3] else None
            metadata = json.loads(row[4]) if row[4] else {}
        except (ValueError, TypeError):
            raise ValueError("Stored agent run is damaged and cannot be resumed.")
        if not isinstance(messages, list) or not isinstance(metadata, dict):
            raise ValueError("Stored agent run has an invalid structure.")
        return {"run_id": row[0], "status": row[1], "messages": messages,
                "current_tool": current_tool, "metadata": metadata,
                "last_error": row[5], "created_at": row[6], "updated_at": row[7]}

    def list_agent_runs(self, limit: int = 20) -> list[dict]:
        count = max(1, min(int(limit), 50))
        rows = self.db.execute(
            "SELECT run_id,status,last_error,created_at,updated_at FROM agent_runs "
            "ORDER BY updated_at DESC LIMIT ?", (count,)
        ).fetchall()
        return [{"run_id": row[0], "status": row[1], "last_error": row[2],
                 "created_at": row[3], "updated_at": row[4]} for row in rows]

    def clear_agent_run(self, run_id: str) -> bool:
        cur = self.db.execute("DELETE FROM agent_runs WHERE run_id=?", (str(run_id),))
        self.db.commit()
        return cur.rowcount > 0

    def record_tool_event(self, tool: str, outcome: str, details: dict):
        safe_details = _redact_secrets(json.dumps(details, ensure_ascii=False))
        self.db.execute(
            "INSERT INTO tool_audit(tool,outcome,details) VALUES(?,?,?)",            (tool, outcome, safe_details[:4000]),
        )
        self.db.commit()

    def recent_tool_events(self, limit: int = 10) -> list[tuple]:
        return self.db.execute(
            "SELECT tool,outcome,created_at FROM tool_audit ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def add_note(self, content: str) -> int:
        clean = str(content or "").strip()
        if not clean or len(clean) > 2000:
            raise ValueError("A memory note must contain 1 to 2000 characters.")
        if _contains_secret(clean):
            raise ValueError("Memory notes cannot contain API keys, passwords or tokens.")
        normalized = " ".join(unicodedata.normalize("NFKC", clean).casefold().split())
        for note_id, existing in self.db.execute("SELECT id,content FROM saved_notes"):
            previous = " ".join(unicodedata.normalize("NFKC", existing).casefold().split())
            if previous == normalized:
                raise ValueError("An equivalent memory note already exists as #" + str(note_id) + ".")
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
        self.db.execute("DELETE FROM message_embeddings")
        self.db.execute("DELETE FROM agent_runs")
        self.db.execute("DELETE FROM conversation_summary")
        self.db.commit()

    def close(self):
        self.db.close()