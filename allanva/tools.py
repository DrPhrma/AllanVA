"""Permission-aware, workspace-scoped tools for AllanVA."""
from __future__ import annotations

import json
import os
import platform
from datetime import datetime
from pathlib import Path
from typing import Callable

MAX_READ_BYTES = 64 * 1024
MAX_WRITE_BYTES = 64 * 1024
MAX_LIST_ITEMS = 200


class ToolError(RuntimeError):
    pass


class ToolRegistry:
    """Allow-listed tools. File writes require an interactive approval callback."""

    def __init__(self, workspace: str | Path | None = None,
                 approval_callback: Callable[[str], bool] | None = None):
        self.workspace = Path(workspace or os.environ.get(
            "ALLANVA_WORKSPACE", str(Path.home() / "allanva-workspace")
        )).expanduser()
        self.workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.workspace = self.workspace.resolve()
        self.approval_callback = approval_callback
        self._handlers = {
            "get_local_time": self._get_local_time,
            "get_termux_environment": self._get_termux_environment,
            "list_workspace": self._list_workspace,
            "read_workspace_file": self._read_workspace_file,
            "write_workspace_file": self._write_workspace_file,
        }
        self._definitions = [
            self._tool("get_local_time", "Get the device's current local date, time and UTC offset.", {}),
            self._tool("get_termux_environment", "Get non-sensitive Termux, Python and Android runtime diagnostics.", {}),
            self._tool("list_workspace", "List files and folders inside AllanVA's dedicated workspace. Path is relative; use '.' for the workspace root.", {
                "path": {"type": "string"}
            }, ["path"]),
            self._tool("read_workspace_file", "Read a UTF-8 text file inside AllanVA's dedicated workspace. Maximum 64 KiB.", {
                "path": {"type": "string"}
            }, ["path"]),
            self._tool("write_workspace_file", "Create or replace a UTF-8 text file inside the workspace. This always asks the user for approval before writing.", {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "overwrite": {"type": "boolean"}
            }, ["path", "content", "overwrite"]),
        ]

    @staticmethod
    def _tool(name: str, description: str, properties: dict,
              required: list[str] | None = None) -> dict:
        return {"type": "function", "function": {
            "name": name, "description": description, "strict": True,
            "parameters": {"type": "object", "properties": properties,
                           "required": required or [],
                           "additionalProperties": False}
        }}

    @property
    def definitions(self) -> list[dict]:
        return self._definitions

    @property
    def descriptions(self) -> list[dict]:
        return [
            {"name": "get_local_time", "risk": "read_only", "approval": "not_required"},
            {"name": "get_termux_environment", "risk": "read_only", "approval": "not_required"},
            {"name": "list_workspace", "risk": "read_only", "approval": "not_required"},
            {"name": "read_workspace_file", "risk": "read_only", "approval": "not_required"},
            {"name": "write_workspace_file", "risk": "writes_user_file", "approval": "required_each_time"},
        ]

    def execute(self, name: str, raw_arguments: str) -> dict:
        handler = self._handlers.get(name)
        if handler is None:
            raise ToolError(f"Tool is not registered: {name}")
        try:
            arguments = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ToolError("Tool arguments were not valid JSON.") from exc
        if not isinstance(arguments, dict):
            raise ToolError("Tool arguments must be a JSON object.")
        expected = {
            "get_local_time": set(), "get_termux_environment": set(),
            "list_workspace": {"path"}, "read_workspace_file": {"path"},
            "write_workspace_file": {"path", "content", "overwrite"},
        }[name]
        if set(arguments) != expected:
            raise ToolError("Tool arguments did not match the required schema.")
        return handler(arguments)

    def _safe_path(self, raw: str) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise ToolError("A non-empty relative workspace path is required.")
        relative = Path(raw)
        if relative.is_absolute() or any(part in ("..", "") for part in relative.parts):
            raise ToolError("Absolute paths and parent-directory traversal are not allowed.")
        candidate = self.workspace / relative
        current = self.workspace
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ToolError("Symbolic links are not allowed in workspace paths.")
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.workspace)
        except ValueError as exc:
            raise ToolError("Path escapes the AllanVA workspace.") from exc
        return resolved

    @staticmethod
    def _get_local_time(_: dict) -> dict:
        now = datetime.now().astimezone()
        return {"local_time": now.isoformat(timespec="seconds"),
                "timezone": now.tzname() or "unknown", "utc_offset": now.strftime("%z")}

    @staticmethod
    def _get_termux_environment(_: dict) -> dict:
        prefix = os.environ.get("PREFIX", "")
        return {"platform": platform.platform(), "python": platform.python_version(),
                "architecture": platform.machine(),
                "termux_detected": bool(prefix and "com.termux" in prefix),
                "termux_prefix_configured": bool(prefix)}

    def _list_workspace(self, args: dict) -> dict:
        target = self._safe_path(args["path"])
        if not target.exists() or not target.is_dir():
            raise ToolError("Workspace directory does not exist.")
        items = []
        for item in sorted(target.iterdir(), key=lambda p: p.name.lower())[:MAX_LIST_ITEMS]:
            if item.is_symlink():
                kind = "symlink_blocked"
            elif item.is_dir():
                kind = "directory"
            elif item.is_file():
                kind = "file"
            else:
                kind = "other"
            items.append({"name": item.name, "type": kind})
        return {"path": str(target.relative_to(self.workspace)) or ".",
                "items": items, "truncated": len(list(target.iterdir())) > MAX_LIST_ITEMS}

    def _read_workspace_file(self, args: dict) -> dict:
        target = self._safe_path(args["path"])
        if not target.exists() or not target.is_file() or target.is_symlink():
            raise ToolError("Workspace file does not exist or is not a regular file.")
        size = target.stat().st_size
        if size > MAX_READ_BYTES:
            raise ToolError(f"File exceeds the {MAX_READ_BYTES}-byte read limit.")
        try:
            content = target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ToolError("Only UTF-8 text files can be read by this tool.") from exc
        return {"path": str(target.relative_to(self.workspace)), "content": content, "bytes": size}

    def _write_workspace_file(self, args: dict) -> dict:
        raw_path, content, overwrite = args["path"], args["content"], args["overwrite"]
        if not isinstance(content, str) or not isinstance(overwrite, bool):
            raise ToolError("Invalid file content or overwrite flag.")
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_WRITE_BYTES:
            raise ToolError(f"File exceeds the {MAX_WRITE_BYTES}-byte write limit.")
        target = self._safe_path(raw_path)
        exists = target.exists()
        if exists and not overwrite:
            raise ToolError("File already exists. Set overwrite=true only if replacement is intended.")
        if target.exists() and not target.is_file():
            raise ToolError("Target is not a regular file.")
        if self.approval_callback is None:
            raise ToolError("Writing is disabled because no interactive approval handler is configured.")
        action = f"Write {len(encoded)} bytes to {target.relative_to(self.workspace)}" + (" (replace existing file)" if exists else "")
        if not self.approval_callback(action):
            return {"approved": False, "message": "User declined the write. No file or directory was changed."}
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self._safe_path(raw_path)
        if exists:
            target.write_bytes(encoded)
        else:
            with target.open("xb") as handle:
                handle.write(encoded)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return {"approved": True, "path": str(target.relative_to(self.workspace)),
                "bytes_written": len(encoded)}
