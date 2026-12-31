"""Search user-selected chat export files without accessing app-private data."""
from __future__ import annotations

import json
import os
from pathlib import Path

from nexus import phone

MAX_BYTES = 10 * 1024 * 1024
MAX_MATCHES = 40
ALLOWED_EXTENSIONS = {".txt", ".json"}


def _safe_export(raw: str):
    if not isinstance(raw, str) or not raw.strip():
        return None, "Provide the full path to a chat export file."
    shared = os.path.realpath(phone.SHARED)
    path = os.path.realpath(os.path.expanduser(raw.strip()))
    if not (path == shared or path.startswith(shared + os.sep)):
        return None, "Chat export search is limited to shared phone storage."
    if os.path.islink(os.path.expanduser(raw.strip())):
        return None, "Symbolic links are not accepted."
    if Path(path).suffix.lower() not in ALLOWED_EXTENSIONS:
        return None, "Supported exports are plain-text .txt and .json files."
    if not os.path.isfile(path):
        return None, "Chat export file was not found."
    try:
        size = os.path.getsize(path)
    except OSError:
        return None, "Could not inspect the export file."
    if size > MAX_BYTES:
        return None, "Chat export exceeds the 10 MiB search limit."
    return path, None


def _json_text(value, output, depth=0):
    if depth > 8 or len(output) >= 50000:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (str, int, float)):
                output.append(str(item))
            else:
                _json_text(item, output, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _json_text(item, output, depth + 1)
    elif isinstance(value, (str, int, float)):
        output.append(str(value))


def search_chat_export(args: dict) -> dict:
    query = str(args.get("query") or "").strip()
    if not query or len(query) > 200:
        return {"ok": False, "error": "Search query must contain 1-200 characters."}
    path, error = _safe_export(args.get("path", ""))
    if error:
        return {"ok": False, "error": error}
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except UnicodeError:
        return {"ok": False, "error": "This export is not valid UTF-8 text."}
    except OSError as exc:
        return {"ok": False, "error": "Could not read export: " + str(exc)[:120]}
    if len(raw.encode("utf-8")) > MAX_BYTES:
        return {"ok": False, "error": "Chat export exceeds the 10 MiB search limit."}
    lines = []
    if Path(path).suffix.lower() == ".json":
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {"ok": False, "error": "JSON export is malformed."}
        flattened = []
        _json_text(parsed, flattened)
        lines = flattened
    else:
        lines = raw.splitlines()
    needle = query.casefold()
    matches = []
    for index, line in enumerate(lines, 1):
        if needle in line.casefold():
            matches.append({"line": index, "text": line[:700]})
            if len(matches) >= MAX_MATCHES:
                break
    return {"ok": True, "file": os.path.basename(path),
            "matches": matches, "match_count_returned": len(matches),
            "truncated": len(matches) == MAX_MATCHES,
            "note": "Searched only the export file you selected. No messaging app database or account was accessed; results stay local."}


SCHEMAS = [{"type": "function", "function": {
    "name": "search_chat_export",
    "description": "Search a user-selected WhatsApp, Telegram, or other plain-text/JSON chat export stored in shared phone storage. Does not access private messaging app databases.",
    "parameters": {"type": "object", "properties": {
        "path": {"type": "string", "description": "Full path to the exported .txt or .json file in shared storage."},
        "query": {"type": "string"}},
        "required": ["path", "query"]}}}]

TOOLS = {"search_chat_export": search_chat_export}
