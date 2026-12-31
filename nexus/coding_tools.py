"""Register workspace-scoped coding discovery tools for AllanVA."""
import os
from pathlib import Path

from allanva.coding import CodingError, inspect_project as _inspect, search_project as _search

def _workspace() -> Path:
    return Path(os.environ.get(
        "ALLANVA_WORKSPACE", str(Path.home() / "allanva-workspace")
    )).expanduser().resolve()

def inspect_project(args: dict) -> dict:
    try:
        return _inspect(_workspace(), args.get("path", "."))
    except CodingError as exc:
        return {"ok": False, "error": str(exc)}

def search_project(args: dict) -> dict:
    try:
        return _search(
            _workspace(), args.get("query", ""),
            args.get("path", "."), args.get("max_results", 30),
        )
    except CodingError as exc:
        return {"ok": False, "error": str(exc)}

SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "inspect_project",
            "description": "Inspect the structure and technology markers of the AllanVA workspace project. Read-only, bounded scan. Never follows symlinks.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_project",
            "description": "Search literal text in source and project files inside the AllanVA workspace. Read-only, case-insensitive, bounded results.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "path": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
]

TOOLS = {"inspect_project": inspect_project, "search_project": search_project}
