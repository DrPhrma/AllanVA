"""Permission-aware, workspace-scoped tools for AllanVA."""
from __future__ import annotations

import hashlib
import json
import os
import re
import platform
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable
from .security import APP_DIR

MAX_READ_BYTES = 64 * 1024
MAX_WRITE_BYTES = 64 * 1024
MAX_LIST_ITEMS = 200
MAX_COMMAND_OUTPUT = 12 * 1024
COMMAND_TIMEOUT_SECONDS = 30
BUILD_TIMEOUT_SECONDS = 300


class ToolError(RuntimeError):
    pass


class ToolRegistry:
    """Allow-listed tools. Writes and code execution require interactive approval."""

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
            "write_workspace_files": self._write_workspace_files,
            "run_workspace_check": self._run_workspace_check,
            "list_workspace_checkpoints": self._list_workspace_checkpoints,
            "restore_workspace_checkpoint": self._restore_workspace_checkpoint,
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
            self._tool("write_workspace_files", "Create or replace up to 8 UTF-8 files in one approved workspace operation. Every path is workspace-scoped; all files are validated before approval and writes are rolled back on ordinary errors.", {
                "files": {"type": "array", "items": {"type": "object",
                    "properties": {"path": {"type": "string"}, "content": {"type": "string"},
                                   "overwrite": {"type": "boolean"}},
                    "required": ["path", "content", "overwrite"],
                    "additionalProperties": False}}
            }, ["files"]),
            self._tool("run_workspace_check",
                       "Run one fixed diagnostic or coding check inside the dedicated workspace. No arbitrary commands or arguments are accepted. Python compile/tests and Gradle wrapper operations require user approval.",
                       {"operation": {"type": "string", "enum": [
                           "python_version", "git_status", "git_diff_stat",
                           "git_log", "python_compile", "python_tests", "gradle_tasks",
                           "gradle_build_debug", "gradle_test", "gradle_lint"
                       ]}}, ["operation"]),
            self._tool("list_workspace_checkpoints",
                       "List automatic pre-edit workspace checkpoints, including their IDs and changed paths. Read-only.",
                       {}),
            self._tool("restore_workspace_checkpoint",
                       "Restore files from an automatic pre-edit checkpoint only when their current contents still match the version written by that batch. Requires explicit approval.",
                       {"checkpoint_id": {"type": "string"}}, ["checkpoint_id"]),
        ]
        # NEXUS's full capability registry is loaded as an additional tool
        # provider. AllanVA remains the entry point and credential owner.
        try:
            from nexus import tools as nexus_tools
            self._nexus_tools = nexus_tools
            self._nexus_definitions = list(nexus_tools.SCHEMAS)
            self._nexus_load_error = None
        except Exception as exc:
            self._nexus_tools = None
            self._nexus_definitions = []
            self._nexus_load_error = f"{type(exc).__name__}: {exc}"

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
        return self._definitions + self._nexus_definitions

    @property
    def descriptions(self) -> list[dict]:
        base = [
            {"name": "get_local_time", "risk": "read_only", "approval": "not_required"},
            {"name": "get_termux_environment", "risk": "read_only", "approval": "not_required"},
            {"name": "list_workspace", "risk": "read_only", "approval": "not_required"},
            {"name": "read_workspace_file", "risk": "read_only", "approval": "not_required"},
            {"name": "write_workspace_file", "risk": "writes_user_file", "approval": "required_each_time"},
            {"name": "write_workspace_files", "risk": "multi_file_workspace_change", "approval": "required_once_for_batch"},
            {"name": "run_workspace_check", "risk": "fixed_diagnostics_build_or_code_execution",
             "approval": "required_for_compile_and_tests"},
            {"name": "list_workspace_checkpoints", "risk": "read_only_workspace_checkpoint_list",
             "approval": "not_required"},
            {"name": "restore_workspace_checkpoint", "risk": "workspace_restore",
             "approval": "required_each_time"},
        ]
        internal_gate = {
            "write_text_file", "move_paths", "delete_paths", "copy_paths",
            "make_folder", "undo_file_action", "archive_files", "batch_rename",
            "organize_folder", "share_file", "trash_bin",
        }
        for schema in self._nexus_definitions:
            name = schema.get("function", {}).get("name", "unknown")
            if name in {"inspect_project", "search_project"}:
                base.append({"name": name, "risk": "read_only_workspace_code",
                             "approval": "not_required"})
            elif name in {"search_music", "search_music_playlists", "list_music_playlists", "search_chat_export", "connectivity_status"}:
                base.append({"name": name, "risk": "read_only_local_media_search",
                             "approval": "not_required"})
            elif name in {"run_security_scan", "browser_status"}:
                base.append({"name": name, "risk": "read_only_security_or_browser_status",
                             "approval": "not_required"})
            elif name in internal_gate:
                base.append({"name": name, "risk": "user_data_change",
                             "approval": "NEXUS_on_screen_confirmation"})
            elif name == "manage_diagnostics_schedule":
                base.append({"name": name, "risk": "background_task_control",
                             "approval": "required_for_schedule_or_cancel"})
            elif name == "manage_routine":
                base.append({"name": name, "risk": "automation_control",
                             "approval": "required_for_save_run_disable_delete"})
            elif name == "manage_reminders":
                base.append({"name": name, "risk": "local_reminder_control",
                             "approval": "required_for_add_delete_export"})
            elif name in {"run_shell", "run_python", "launch_app", "android_action",
                          "install_apk", "download_apk", "download_file", "find_pdfs",
                          "pdf_to_text", "open_file", "open_pdf", "send_notification",
                          "speak_text", "speak_aloud", "listen_speech", "manage_routine",
                          "clipboard", "manage_git", "control_device", "create_music_playlist",
                          "add_music_to_playlist", "open_connectivity_settings",
                          "browser_navigate", "browser_snapshot", "browser_click",
                          "browser_fill", "browser_press", "inspect_screen",
                          "tap_text", "type_text", "press_key", "manage_app_allowlist", "compose_email_draft"}:
                base.append({"name": name, "risk": "code_device_or_external_action",
                             "approval": "required_each_time"})
            else:
                base.append({"name": name, "risk": "NEXUS_tool",
                             "approval": "tool_policy"})
        return base

    @staticmethod
    def _validate_schema_arguments(name: str, arguments: dict, schema: dict) -> None:
        params = schema.get("function", {}).get("parameters") or {}
        properties = params.get("properties") or {}
        required = params.get("required") or []
        missing = [key for key in required if key not in arguments]
        if missing:
            raise ToolError(f"{name} is missing required argument(s): {', '.join(missing)}")
        if params.get("additionalProperties") is False:
            unknown = sorted(set(arguments) - set(properties))
            if unknown:
                raise ToolError(f"{name} received unsupported argument(s): {', '.join(unknown)}")

        def check_value(key: str, value, rule: dict) -> None:
            expected = rule.get("type")
            valid = True
            if expected == "string":
                valid = isinstance(value, str)
            elif expected == "integer":
                valid = isinstance(value, int) and not isinstance(value, bool)
            elif expected == "number":
                valid = isinstance(value, (int, float)) and not isinstance(value, bool)
            elif expected == "boolean":
                valid = isinstance(value, bool)
            elif expected == "array":
                valid = isinstance(value, list)
                if valid and isinstance(rule.get("items"), dict):
                    for index, item in enumerate(value):
                        check_value(f"{key}[{index}]", item, rule["items"])
            elif expected == "object":
                valid = isinstance(value, dict)
            if not valid:
                raise ToolError(f"{name} argument '{key}' must be {expected or 'valid'}.")
            choices = rule.get("enum")
            if choices is not None and value not in choices:
                raise ToolError(f"{name} argument '{key}' must be one of: {', '.join(map(str, choices))}.")

        for key, value in arguments.items():
            rule = properties.get(key)
            if isinstance(rule, dict):
                check_value(key, value, rule)

    def execute(self, name: str, raw_arguments: str) -> dict:
        handler = self._handlers.get(name)
        if handler is None:
            if self._nexus_tools is None or name not in self._nexus_tools.TOOLS:
                detail = f" (NEXUS load error: {self._nexus_load_error})" if self._nexus_load_error else ""
                raise ToolError(f"Tool is not registered: {name}{detail}")
            try:
                arguments = json.loads(raw_arguments or "{}")
            except json.JSONDecodeError as exc:
                raise ToolError("Tool arguments were not valid JSON.") from exc
            if not isinstance(arguments, dict):
                raise ToolError("Tool arguments must be a JSON object.")
            schema = next((item for item in self._nexus_definitions
                           if item.get("function", {}).get("name") == name), {})
            self._validate_schema_arguments(name, arguments, schema)
            approval_tools = {
                "run_shell", "run_python", "launch_app", "android_action",
                "install_apk", "download_apk", "download_file", "find_pdfs",
                "pdf_to_text", "open_file", "open_pdf", "send_notification",
                "speak_text", "speak_aloud", "listen_speech", "manage_routine",
                "clipboard", "manage_git", "manage_diagnostics_schedule", "control_device", "create_music_playlist", "add_music_to_playlist", "open_connectivity_settings",
                "browser_navigate", "browser_snapshot", "browser_click", "browser_fill", "browser_press",
                "inspect_screen", "tap_text", "type_text", "press_key", "manage_app_allowlist", "manage_reminders", "compose_email_draft",
            }
            requires_approval = name in approval_tools
            if name == "manage_routine" and arguments.get("action") == "list":
                requires_approval = False
            if name == "manage_diagnostics_schedule" and arguments.get("action") not in {"schedule", "cancel"}:
                requires_approval = False
            if name == "clipboard" and arguments.get("action") == "get":
                requires_approval = False
            if name == "manage_reminders" and arguments.get("action") == "list":
                requires_approval = False
            if name == "manage_app_allowlist" and arguments.get("action", "list") == "list":
                requires_approval = False
            if requires_approval:
                if self.approval_callback is None:
                    raise ToolError(f"{name} is disabled because interactive approval is unavailable.")
                preview = json.dumps(arguments, ensure_ascii=False)[:1200]
                if not self.approval_callback(f"Approve NEXUS action {name}: {preview}"):
                    return {"approved": False, "cancelled": True,
                            "message": "User declined. No action was executed."}
            return self._nexus_tools.run(name, json.dumps(arguments, ensure_ascii=False))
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
            "write_workspace_files": {"files"},
            "run_workspace_check": {"operation"},
            "list_workspace_checkpoints": set(),
            "restore_workspace_checkpoint": {"checkpoint_id"},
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
        entries = sorted(target.iterdir(), key=lambda p: p.name.lower())
        items = []
        for item in entries[:MAX_LIST_ITEMS]:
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
                "items": items, "truncated": len(entries) > MAX_LIST_ITEMS}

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
        result = self._write_workspace_files({
            "files": [{"path": args["path"], "content": args["content"],
                       "overwrite": args["overwrite"]}]
        })
        if not result.get("approved"):
            return result
        item = result["files_written"][0]
        return {"approved": True, "path": item["path"],
                "bytes_written": item["bytes_written"],
                "checkpoint_id": result.get("checkpoint_id")}

    def _checkpoint_root(self) -> Path:
        root = APP_DIR / "workspace-checkpoints"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass
        return root

    def _create_checkpoint(self, prepared: list[dict]) -> tuple[str, Path]:
        checkpoint_id = uuid.uuid4().hex[:12]
        root = self._checkpoint_root()
        folder = root / checkpoint_id
        folder.mkdir(mode=0o700)
        entries = []
        total_backup = 0
        try:
            for index, item in enumerate(prepared):
                target = item["target"]
                entry = {
                    "path": str(target.relative_to(self.workspace)),
                    "existed": bool(item["exists"]),
                    "after_sha256": hashlib.sha256(item["content"]).hexdigest(),
                    "backup": None,
                    "before_sha256": None,
                    "mode": 0o600,
                }
                if item["exists"]:
                    if target.is_symlink() or not target.is_file():
                        raise ToolError(f"Checkpoint target is no longer a regular file: {item['raw_path']}")
                    stat = target.stat()
                    size = stat.st_size
                    total_backup += size
                    if total_backup > 4 * 1024 * 1024:
                        raise ToolError("Checkpoint backup would exceed the 4 MiB safety limit.")
                    original = target.read_bytes()
                    backup_name = f"{index}.bin"
                    backup_path = folder / backup_name
                    backup_path.write_bytes(original)
                    os.chmod(backup_path, 0o600)
                    entry["backup"] = backup_name
                    entry["before_sha256"] = hashlib.sha256(original).hexdigest()
                    entry["mode"] = stat.st_mode & 0o777
                entries.append(entry)
            manifest = {"id": checkpoint_id, "created_at": datetime.now().astimezone().isoformat(),
                        "workspace": str(self.workspace), "entries": entries}
            manifest_path = folder / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            os.chmod(manifest_path, 0o600)
            return checkpoint_id, folder
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def _list_workspace_checkpoints(self, _: dict) -> dict:
        root = self._checkpoint_root()
        checkpoints = []
        for folder in sorted(root.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
            if folder.is_symlink() or not folder.is_dir():
                continue
            manifest_path = folder / "manifest.json"
            try:
                if manifest_path.is_symlink() or not manifest_path.is_file():
                    continue
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                entries = manifest.get("entries")
                if manifest.get("id") != folder.name or not isinstance(entries, list):
                    continue
                checkpoints.append({
                    "id": folder.name,
                    "created_at": manifest.get("created_at"),
                    "files": [item.get("path") for item in entries if isinstance(item, dict)],
                })
            except (OSError, ValueError, TypeError):
                continue
            if len(checkpoints) >= 30:
                break
        return {"checkpoints": checkpoints}

    def _restore_workspace_checkpoint(self, args: dict) -> dict:
        checkpoint_id = args["checkpoint_id"]
        if not isinstance(checkpoint_id, str) or not re.fullmatch(r"[a-f0-9]{12}", checkpoint_id):
            raise ToolError("Checkpoint ID must be a 12-character lowercase hexadecimal ID.")
        folder = self._checkpoint_root() / checkpoint_id
        if folder.is_symlink() or not folder.is_dir():
            raise ToolError("Checkpoint was not found.")
        manifest_path = folder / "manifest.json"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise ToolError("Checkpoint manifest is missing or unsafe.")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ToolError("Checkpoint manifest could not be read.") from exc
        if manifest.get("id") != checkpoint_id or manifest.get("workspace") != str(self.workspace):
            raise ToolError("Checkpoint does not belong to this workspace.")
        entries = manifest.get("entries")
        if not isinstance(entries, list) or not entries or len(entries) > 8:
            raise ToolError("Checkpoint manifest is invalid.")
        prepared = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ToolError("Checkpoint entry is invalid.")
            target = self._safe_path(entry.get("path", ""))
            if target.is_symlink() or not target.is_file():
                raise ToolError(f"Checkpoint target is missing or unsafe: {entry.get('path')}")
            current = target.read_bytes()
            if hashlib.sha256(current).hexdigest() != entry.get("after_sha256"):
                raise ToolError(f"Checkpoint conflict: {entry.get('path')} changed after the checkpoint. No files were restored.")
            original = None
            if entry.get("existed"):
                backup_name = entry.get("backup")
                if not isinstance(backup_name, str) or not re.fullmatch(r"[0-7]+\.bin", backup_name):
                    raise ToolError("Checkpoint backup reference is invalid.")
                backup_path = folder / backup_name
                if backup_path.is_symlink() or not backup_path.is_file():
                    raise ToolError("Checkpoint backup is missing or unsafe.")
                original = backup_path.read_bytes()
                if hashlib.sha256(original).hexdigest() != entry.get("before_sha256"):
                    raise ToolError("Checkpoint backup integrity check failed.")
            prepared.append({"target": target, "original": original,
                             "mode": int(entry.get("mode", 0o600)),
                             "path": entry.get("path")})
        if self.approval_callback is None:
            raise ToolError("Restore is disabled because interactive approval is unavailable.")
        preview = "\n".join("- " + item["path"] for item in prepared)
        if not self.approval_callback(
            f"Restore checkpoint {checkpoint_id}. This will replace or remove these workspace files:\n{preview}"
        ):
            return {"approved": False, "cancelled": True,
                    "message": "User declined. No workspace files were changed."}
        staged = []
        records = []
        try:
            for item in prepared:
                target = item["target"]
                fd, rollback_name = tempfile.mkstemp(prefix=".allanva-restore-rollback-", dir=str(target.parent))
                os.close(fd)
                rollback_path = Path(rollback_name)
                rollback_path.unlink()
                stage_path = None
                if item["original"] is not None:
                    fd, stage_name = tempfile.mkstemp(prefix=".allanva-restore-stage-", dir=str(target.parent))
                    stage_path = Path(stage_name)
                    with os.fdopen(fd, "wb") as handle:
                        handle.write(item["original"])
                        handle.flush()
                    os.chmod(stage_path, item["mode"])
                staged.append((target, rollback_path, stage_path))
            for target, rollback_path, stage_path in staged:
                os.replace(target, rollback_path)
                records.append((target, rollback_path))
                if stage_path is not None:
                    os.replace(stage_path, target)
        except Exception as exc:
            rollback_errors = []
            for target, rollback_path in reversed(records):
                try:
                    if target.exists():
                        target.unlink()
                    if rollback_path.exists():
                        os.replace(rollback_path, target)
                except OSError as rollback_exc:
                    rollback_errors.append(type(rollback_exc).__name__)
            for _, _, stage_path in staged:
                if stage_path and stage_path.exists():
                    stage_path.unlink()
            if rollback_errors:
                raise ToolError("Checkpoint restore failed; rollback needs attention: " + ", ".join(rollback_errors)) from exc
            raise ToolError(f"Checkpoint restore failed; previous files were restored: {type(exc).__name__}") from exc
        for _, rollback_path in records:
            if rollback_path.exists():
                rollback_path.unlink()
        return {"approved": True, "checkpoint_id": checkpoint_id,
                "restored_files": [item["path"] for item in prepared],
                "note": "Files created by the original batch were removed; replaced files were restored."}

    def _write_workspace_files(self, args: dict) -> dict:
        files = args["files"]
        if not isinstance(files, list) or not files or len(files) > 8:
            raise ToolError("Provide between 1 and 8 files for a batch write.")

        prepared = []
        seen = set()
        total_bytes = 0
        for entry in files:
            if not isinstance(entry, dict) or set(entry) != {"path", "content", "overwrite"}:
                raise ToolError("Each batch item must contain exactly path, content and overwrite.")
            raw_path, content, overwrite = entry["path"], entry["content"], entry["overwrite"]
            if not isinstance(content, str) or not isinstance(overwrite, bool):
                raise ToolError("Each batch item needs UTF-8 text content and a boolean overwrite flag.")
            encoded = content.encode("utf-8")
            if len(encoded) > MAX_WRITE_BYTES:
                raise ToolError(f"Each file must be at most {MAX_WRITE_BYTES} bytes.")
            total_bytes += len(encoded)
            if total_bytes > 256 * 1024:
                raise ToolError("A batch may contain at most 256 KiB in total.")
            target = self._safe_path(raw_path)
            key = str(target)
            if key in seen:
                raise ToolError("A batch cannot write to the same path more than once.")
            seen.add(key)
            exists = target.exists()
            if target.is_symlink() or (exists and not target.is_file()):
                raise ToolError("Every batch target must be a regular file or a new file.")
            if exists and not overwrite:
                raise ToolError(f"{target.relative_to(self.workspace)} already exists; overwrite must be true.")
            prepared.append({
                "raw_path": raw_path, "target": target, "content": encoded,
                "exists": exists, "overwrite": overwrite,
            })

        if self.approval_callback is None:
            raise ToolError("Batch writing is disabled because interactive approval is unavailable.")
        preview = "\n".join(
            f"- {item['target'].relative_to(self.workspace)} "
            f"({len(item['content'])} bytes"
            f"{', replace' if item['exists'] else ', create'})"
            for item in prepared
        )
        if not self.approval_callback(
            f"Approve one batch write of {len(prepared)} workspace files "
            f"({total_bytes} bytes total):\n{preview}"
        ):
            return {"approved": False, "cancelled": True,
                    "message": "User declined. No workspace files were changed."}

        checkpoint_id, checkpoint_folder = self._create_checkpoint(prepared)
        staged = []
        records = []
        try:
            # Create and validate all parent directories only after approval.
            for item in prepared:
                item["target"].parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                target = self._safe_path(item["raw_path"])
                if target.exists() != item["exists"]:
                    raise ToolError("A target changed while approval was pending. No files were written.")
                if target.is_symlink() or (target.exists() and not target.is_file()):
                    raise ToolError("A target is no longer a regular file. No files were written.")
                item["target"] = target

                fd, temp_name = tempfile.mkstemp(prefix=".allanva-stage-", dir=str(target.parent))
                staged_path = Path(temp_name)
                staged.append((item, staged_path))
                with os.fdopen(fd, "wb") as handle:
                    handle.write(item["content"])
                    handle.flush()
                os.chmod(staged_path, 0o600)

            # Stage every file first. Existing files are moved aside so ordinary
            # write failures can restore the previous contents.
            for item, staged_path in staged:
                target = item["target"]
                backup_path = None
                if item["exists"]:
                    fd, backup_name = tempfile.mkstemp(prefix=".allanva-backup-", dir=str(target.parent))
                    os.close(fd)
                    backup_path = Path(backup_name)
                    os.replace(target, backup_path)
                records.append((target, backup_path))
                os.replace(staged_path, target)

        except Exception as exc:
            rollback_errors = []
            for target, backup_path in reversed(records):
                try:
                    if target.exists():
                        target.unlink()
                    if backup_path is not None and backup_path.exists():
                        os.replace(backup_path, target)
                except OSError as rollback_exc:
                    rollback_errors.append(type(rollback_exc).__name__)
            for _, staged_path in staged:
                try:
                    if staged_path.exists():
                        staged_path.unlink()
                except OSError:
                    pass
            if rollback_errors:
                raise ToolError(
                    "Batch write failed and rollback needs attention: "
                    + ", ".join(rollback_errors)
                ) from exc
            shutil.rmtree(checkpoint_folder, ignore_errors=True)
            if isinstance(exc, ToolError):
                raise
            raise ToolError(f"Batch write failed; previous files were restored: {type(exc).__name__}") from exc

        # Backup cleanup is deliberately outside the rollback-protected block:
        # a cleanup failure must never trigger a rollback after backups are gone.
        for _, backup_path in records:
            if backup_path is not None and backup_path.exists():
                try:
                    backup_path.unlink()
                except OSError:
                    pass

        return {
            "approved": True,
            "files_written": [
                {"path": str(item["target"].relative_to(self.workspace)),
                 "bytes_written": len(item["content"])}
                for item, _ in staged
            ],
            "total_bytes": total_bytes,
            "checkpoint_id": checkpoint_id,
            "rolled_back_on_error": True,
        }

    def _run_workspace_check(self, args: dict) -> dict:
        operation = args["operation"]
        commands = {
            "python_version": [sys.executable, "--version"],
            "git_status": ["git", "status", "--short", "--branch"],
            "git_diff_stat": ["git", "diff", "--stat"],
            "git_log": ["git", "log", "-5", "--oneline"],
            "python_compile": [sys.executable, "-m", "compileall", "-q", "."],
            "python_tests": [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        }
        gradle_args = {
            "gradle_tasks": ["tasks", "--all"],
            "gradle_build_debug": ["assembleDebug"],
            "gradle_test": ["test"],
            "gradle_lint": ["lint"],
        }
        if operation not in commands and operation not in gradle_args:
            raise ToolError("That workspace check is not allow-listed.")
        if operation in gradle_args:
            wrapper = self._safe_path("gradlew")
            if not wrapper.exists() or not wrapper.is_file() or wrapper.is_symlink():
                raise ToolError("No regular Gradle wrapper (gradlew) exists at the workspace root.")
            shell = shutil.which("sh")
            if not shell:
                raise ToolError("A POSIX shell is required to run the Gradle wrapper.")
            command = [shell, str(wrapper), *gradle_args[operation]]
        else:
            command = list(commands[operation])

        if operation in {"python_compile", "python_tests"} or operation in gradle_args:
            if self.approval_callback is None:
                raise ToolError("Code execution is disabled because no interactive approval handler is configured.")
            if not self.approval_callback(f"Run approved workspace operation: {operation}"):
                return {"approved": False, "operation": operation,
                        "message": "User declined. Nothing was executed."}
        if command[0] == "git":
            git = shutil.which("git")
            if not git:
                raise ToolError("Git is not installed or not available on PATH.")
            command[0] = git

        safe_env = {}
        for key in ("PATH", "HOME", "PREFIX", "TMPDIR", "LANG", "LC_ALL",
                    "JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT",
                    "ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "GRADLE_USER_HOME"):
            if key in os.environ:
                safe_env[key] = os.environ[key]
        safe_env["PYTHONNOUSERSITE"] = "1"
        timeout = BUILD_TIMEOUT_SECONDS if operation in gradle_args else COMMAND_TIMEOUT_SECONDS
        try:
            completed = subprocess.run(
                command, cwd=self.workspace, env=safe_env, shell=False,
                capture_output=True, text=True, timeout=timeout,
                check=False,
            )
            stdout = (completed.stdout or "")[-MAX_COMMAND_OUTPUT:]
            stderr = (completed.stderr or "")[-MAX_COMMAND_OUTPUT:]
            return {"approved": True, "operation": operation,
                    "returncode": completed.returncode,
                    "stdout": stdout, "stderr": stderr,
                    "timed_out": False, "timeout_seconds": timeout}
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            return {"approved": True, "operation": operation, "returncode": None,
                    "stdout": str(stdout)[-MAX_COMMAND_OUTPUT:],
                    "stderr": str(stderr)[-MAX_COMMAND_OUTPUT:],
                    "timed_out": True, "timeout_seconds": timeout}
        except OSError as exc:
            raise ToolError(f"Could not run the approved workspace check: {exc.__class__.__name__}") from exc
