"""Read-only project inspection and literal source search for AllanVA."""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv",
    "node_modules", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "build", "dist",
}
MAX_SCAN_FILES = 2000
MAX_SEARCH_FILE_BYTES = 256 * 1024
MAX_QUERY_LENGTH = 200
SENSITIVE_NAMES = {".env", ".env.local", ".env.production", "credentials.json",
                   "secrets.json", "id_rsa", "id_ed25519"}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db"}


class CodingError(ValueError):
    """A project inspection request could not be safely completed."""


def _root_path(workspace: Path, raw: str = ".") -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise CodingError("A relative workspace path is required.")
    rel = Path(raw)
    if rel.is_absolute() or ".." in rel.parts:
        raise CodingError("Absolute paths and parent-directory traversal are not allowed.")
    target = workspace / rel
    current = workspace
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise CodingError("Symbolic links are not followed by project tools.")
    resolved = target.resolve()
    try:
        resolved.relative_to(workspace)
    except ValueError as exc:
        raise CodingError("Path escapes the AllanVA workspace.") from exc
    if not resolved.is_dir():
        raise CodingError("Project path is not a directory.")
    return resolved


def _walk_files(root: Path):
    seen = 0
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(
            d for d in dirs
            if d not in SKIP_DIRS and not d.startswith(".")
            and not (base / d).is_symlink()
        )
        depth = len(base.relative_to(root).parts)
        if depth >= 8:
            dirs[:] = []
        for name in sorted(files):
            path = base / name
            if path.is_symlink() or name.startswith("."):
                continue
            if not path.is_file():
                continue
            yield path
            seen += 1
            if seen >= MAX_SCAN_FILES:
                return


def inspect_project(workspace: Path, path: str = ".") -> dict:
    root = _root_path(workspace, path)
    counts = Counter()
    total_bytes = 0
    files_seen = 0
    manifests = []
    top_level = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if child.is_symlink():
            continue
        if child.is_dir():
            top_level.append({"name": child.name + "/", "type": "directory"})
        elif child.is_file():
            top_level.append({"name": child.name, "type": "file"})
    markers = {
        "pyproject.toml", "setup.py", "requirements.txt", "package.json",
        "Cargo.toml", "go.mod", "pom.xml", "build.gradle", "build.gradle.kts",
        "pubspec.yaml", "Gemfile", "Makefile", "README.md",
    }
    for file in _walk_files(root):
        files_seen += 1
        try:
            total_bytes += file.stat().st_size
        except OSError:
            continue
        suffix = file.suffix.lower() or "[no extension]"
        counts[suffix] += 1
        if file.name in markers and len(manifests) < 40:
            manifests.append(str(file.relative_to(root)))
    return {
        "root": str(root.relative_to(workspace)) or ".",
        "files_scanned": files_seen,
        "scan_limit_reached": files_seen >= MAX_SCAN_FILES,
        "total_size_bytes": total_bytes,
        "file_types": dict(counts.most_common(20)),
        "project_markers": manifests,
        "top_level": top_level[:100],
        "limits": {"max_files": MAX_SCAN_FILES, "max_depth": 8,
                   "skipped_directories": sorted(SKIP_DIRS)},
    }


def search_project(workspace: Path, query: str, path: str = ".",
                   max_results: int = 30) -> dict:
    if not isinstance(query, str) or not query.strip():
        raise CodingError("Search query cannot be empty.")
    query = query.strip()
    if len(query) > MAX_QUERY_LENGTH:
        raise CodingError(f"Search query exceeds {MAX_QUERY_LENGTH} characters.")
    root = _root_path(workspace, path)
    try:
        limit = max(1, min(int(max_results), 50))
    except (TypeError, ValueError):
        raise CodingError("max_results must be an integer.") from None
    matches = []
    scanned = 0
    skipped_large = 0
    needle = query.casefold()
    for file in _walk_files(root):
        scanned += 1
        if file.name.lower() in SENSITIVE_NAMES or file.suffix.lower() in SENSITIVE_SUFFIXES:
            continue
        if file.name.lower().startswith(".env"):
            continue
        try:
            if file.stat().st_size > MAX_SEARCH_FILE_BYTES:
                skipped_large += 1
                continue
            raw = file.read_bytes()
            if b"\x00" in raw:
                continue
            content = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line_number, line in enumerate(content.splitlines(), 1):
            if needle in line.casefold():
                matches.append({
                    "path": str(file.relative_to(workspace)),
                    "line": line_number,
                    "snippet": line.strip()[:240],
                })
                if len(matches) > limit:
                    return {"query": query, "matches": matches[:limit], "truncated": True,
                            "files_scanned": scanned, "skipped_large_files": skipped_large}
    return {"query": query, "matches": matches, "truncated": False,
            "files_scanned": scanned, "skipped_large_files": skipped_large}
