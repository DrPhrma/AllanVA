"""Permission-aware tool registry. Only explicitly registered tools can run."""
from __future__ import annotations

import json
import os
import platform
from datetime import datetime
from typing import Callable


class ToolError(RuntimeError):
    pass


class ToolRegistry:
    """Small allow-listed registry with JSON-schema validation and risk labels."""

    def __init__(self):
        self._handlers: dict[str, Callable[[dict], dict]] = {
            "get_local_time": self._get_local_time,
            "get_termux_environment": self._get_termux_environment,
        }
        self._definitions = [
            {
                "type": "function",
                "function": {
                    "name": "get_local_time",
                    "description": "Get the device's current local date, time and UTC offset.",
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "required": [],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_termux_environment",
                    "description": "Get non-sensitive Termux, Python and Android runtime diagnostics. Never returns API keys or private files.",
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "required": [],
                        "additionalProperties": False,
                    },
                },
            },
        ]

    @property
    def definitions(self) -> list[dict]:
        return self._definitions

    @property
    def descriptions(self) -> list[dict]:
        return [
            {"name": "get_local_time", "risk": "read_only", "approval": "not_required"},
            {"name": "get_termux_environment", "risk": "read_only", "approval": "not_required"},
        ]

    def execute(self, name: str, raw_arguments: str) -> dict:
        handler = self._handlers.get(name)
        if handler is None:
            raise ToolError(f"Tool is not registered: {name}")
        try:
            arguments = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ToolError("Tool arguments were not valid JSON.") from exc
        if not isinstance(arguments, dict) or arguments:
            raise ToolError("This tool accepts no arguments.")
        return handler(arguments)

    @staticmethod
    def _get_local_time(_: dict) -> dict:
        now = datetime.now().astimezone()
        return {
            "local_time": now.isoformat(timespec="seconds"),
            "timezone": now.tzname() or "unknown",
            "utc_offset": now.strftime("%z"),
        }

    @staticmethod
    def _get_termux_environment(_: dict) -> dict:
        prefix = os.environ.get("PREFIX", "")
        return {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "architecture": platform.machine(),
            "termux_detected": bool(prefix and "com.termux" in prefix),
            "termux_prefix_configured": bool(prefix),
        }
