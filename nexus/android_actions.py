import json
import os
import shutil
import subprocess
import shlex
from pathlib import Path
import re
import signal
import xml.etree.ElementTree as ET

DEFAULT_ALLOWED_PACKAGES = {
    "com.android.settings",
    "com.android.chrome",
    "com.termux",
}
ALLOWLIST_FILE = Path.home() / ".nexus" / "android_allowed_packages.json"
_PKG_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z0-9_]+)+$")


def _load_allowed_packages():
    try:
        data = json.loads(ALLOWLIST_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {item for item in data if isinstance(item, str) and _PKG_RE.fullmatch(item)}
    except (OSError, ValueError, TypeError):
        pass
    return set(DEFAULT_ALLOWED_PACKAGES)


def _persist_allowed_packages():
    ALLOWLIST_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(ALLOWLIST_FILE.parent, 0o700)
    if ALLOWLIST_FILE.is_symlink():
        raise OSError("Refusing to write through a symlinked Android allow-list file.")
    temp = ALLOWLIST_FILE.with_suffix(".tmp")
    if temp.is_symlink():
        raise OSError("Refusing to write through a symlinked temporary allow-list file.")
    temp.write_text(json.dumps(sorted(ALLOWED_PACKAGES), indent=2) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(ALLOWLIST_FILE)
    os.chmod(ALLOWLIST_FILE, 0o600)


ALLOWED_PACKAGES = _load_allowed_packages()

def android_action(
    action: str = "status",
    package: str | None = None,
    adb_cmd: str | None = None,
    shizuku_cmd: str | None = None,
    dry_run: bool = True,
    confirm: bool = False,
) -> dict:
    act = (action or "status").strip().lower()
    has_adb = bool(shutil.which("adb"))
    has_rish = bool(shutil.which("rish"))

    if act == "status":
        return {
            "ok": True,
            "adb_available": has_adb,
            "shizuku_rish_available": has_rish,
            "allowed_packages": sorted(ALLOWED_PACKAGES),
        }

    if act == "launch_app":
        pkg = (package or "").strip()
        if pkg not in ALLOWED_PACKAGES:
            return {
                "ok": False,
                "action": "launch_app",
                "error": "Package not in ALLOWED_PACKAGES.",
                "allowed_packages": sorted(ALLOWED_PACKAGES),
            }
        cmd = (
            ["rish", "-c", f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1"]
            if has_rish
            else ["adb", "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"]
        )
        if dry_run or not confirm:
            return {
                "ok": True,
                "action": "launch_app",
                "package": pkg,
                "dry_run": bool(dry_run),
                "confirm_required": not bool(confirm),
                "command": cmd,
            }
        if not shutil.which(cmd[0]):
            return {"ok": False, "action": "launch_app", "error": f"{cmd[0]} not available."}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return {
            "ok": proc.returncode == 0,
            "action": "launch_app",
            "package": pkg,
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[:500],
            "stderr": (proc.stderr or "").strip()[:500],
        }

    if act == "adb_exec":
        raw = (adb_cmd or "").strip()
        allowed_adb = {"devices", "get-state"}
        parts = raw.split()
        if not parts or parts[0] not in allowed_adb:
            return {
                "ok": False,
                "action": "adb_exec",
                "error": "Only read-only adb subcommands (devices, get-state) are allowed here.",
            }
        cmd = ["adb", *parts]
        if dry_run or not confirm:
            return {"ok": True, "action": "adb_exec", "dry_run": bool(dry_run), "confirm_required": not bool(confirm), "command": cmd}
        if not has_adb:
            return {"ok": False, "action": "adb_exec", "error": "adb not available."}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return {
            "ok": proc.returncode == 0,
            "action": "adb_exec",
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[:500],
            "stderr": (proc.stderr or "").strip()[:500],
        }

    if act == "shizuku_exec":
        raw = (shizuku_cmd or "").strip()
        allowed_shizuku = {"id", "pm list packages -3", "dumpsys battery"}
        if raw not in allowed_shizuku:
            return {
                "ok": False,
                "action": "shizuku_exec",
                "error": "Shizuku command not in allowlist.",
                "allowed_commands": sorted(allowed_shizuku),
            }
        cmd = ["rish", "-c", raw]
        if dry_run or not confirm:
            return {"ok": True, "action": "shizuku_exec", "dry_run": bool(dry_run), "confirm_required": not bool(confirm), "command": cmd}
        if not has_rish:
            return {"ok": False, "action": "shizuku_exec", "error": "rish not available in PATH."}
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return {
            "ok": proc.returncode == 0,
            "action": "shizuku_exec",
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[:1000],
            "stderr": (proc.stderr or "").strip()[:500],
        }

    return {"ok": False, "error": f"Unknown action: {act}"}

def _rish_fixed(command: str, timeout: int = 15) -> dict:
    if not shutil.which("rish"):
        return {"ok": False, "error": "rish is not available. Start Shizuku and authorize Termux."}
    proc = None
    try:
        proc = subprocess.Popen(
            ["rish", "-c", command], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace",
            start_new_session=True, shell=False,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as interrupted:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = proc.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout, stderr = proc.communicate()
            if isinstance(interrupted, KeyboardInterrupt):
                raise
            return {"ok": False, "error": "Android UI command timed out.",
                    "stdout": (stdout or "")[:1000], "stderr": (stderr or "")[:1000]}
        except KeyboardInterrupt:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
            raise
    except OSError as exc:
        return {"ok": False, "error": "Could not start Shizuku bridge: " + type(exc).__name__}
    return {"ok": proc.returncode == 0, "returncode": proc.returncode,
            "stdout": (stdout or "")[:1200000],
            "stderr": (stderr or "")[:1000]}


def _screen_nodes() -> tuple[list[dict], str | None]:
    path = "/data/local/tmp/AllanVA-uiautomator.xml"
    dump = _rish_fixed("uiautomator dump " + path, timeout=20)
    if not dump.get("ok"):
        return [], dump.get("stderr") or dump.get("error") or "uiautomator dump failed."
    try:
        read = _rish_fixed("cat " + path, timeout=10)
        if not read.get("ok"):
            return [], read.get("stderr") or "Could not read the UI hierarchy."
        raw = read.get("stdout") or ""
        if not raw or len(raw.encode("utf-8")) > 1024 * 1024:
            return [], "UI hierarchy is empty or exceeds the 1 MiB safety limit."
        root = ET.fromstring(raw)
    except ET.ParseError:
        return [], "Android returned malformed UI hierarchy XML."
    finally:
        _rish_fixed("rm -f " + path, timeout=5)
    nodes = []
    for element in root.iter():
        attrs = element.attrib
        if not attrs or attrs.get("visible-to-user", "true").lower() == "false":
            continue
        password = attrs.get("password", "false").lower() == "true"
        text_value = "" if password else (attrs.get("text") or "")
        description = "" if password else (attrs.get("content-desc") or "")
        bounds = attrs.get("bounds", "")
        if not (text_value or description or attrs.get("clickable") == "true"
                or attrs.get("focused") == "true"):
            continue
        nodes.append({
            "index": len(nodes),
            "text": text_value[:180],
            "content_description": description[:180],
            "class": attrs.get("class", "")[:120],
            "resource_id": attrs.get("resource-id", "")[:180],
            "bounds": bounds[:80],
            "clickable": attrs.get("clickable") == "true",
            "enabled": attrs.get("enabled", "true") == "true",
            "visible": attrs.get("visible-to-user", "true") == "true",
            "focused": attrs.get("focused") == "true",
            "password": password,
        })
        if len(nodes) >= 120:
            break
    return nodes, None


def inspect_screen(_args: dict | None = None) -> dict:
    """Read the current foreground accessibility tree only; no app-private files."""
    nodes, error = _screen_nodes()
    if error:
        return {"ok": False, "error": error}
    return {"ok": True, "nodes": nodes, "count": len(nodes),
            "note": "Only the current visible accessibility hierarchy was read. Password field values are omitted."}


def _bounds_center(value: str):
    match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", value or "")
    if not match:
        return None
    x1, y1, x2, y2 = map(int, match.groups())
    if x2 <= x1 or y2 <= y1 or x2 > 10000 or y2 > 10000:
        return None
    return (x1 + x2) // 2, (y1 + y2) // 2


def tap_text(args: dict) -> dict:
    wanted = " ".join(str(args.get("text") or "").split()).casefold()
    if not wanted or len(wanted) > 180:
        return {"ok": False, "error": "text must contain 1 to 180 characters."}
    nodes, error = _screen_nodes()
    if error:
        return {"ok": False, "error": error}
    matches = [
        node for node in nodes
        if wanted in {
            " ".join(node["text"].split()).casefold(),
            " ".join(node["content_description"].split()).casefold(),
        } and node["enabled"]
    ]
    if not matches:
        return {"ok": False, "error": "No enabled visible node matched that exact text."}
    choice = args.get("match_index")
    if len(matches) > 1 and choice is None:
        return {"ok": False, "ambiguous": True,
                "matches": [{"match_index": i, "text": n["text"],
                             "content_description": n["content_description"],
                             "bounds": n["bounds"]} for i, n in enumerate(matches[:20])]}
    if choice is None:
        choice = 0
    if isinstance(choice, bool) or not isinstance(choice, int) or not 0 <= choice < len(matches):
        return {"ok": False, "error": "match_index is outside the matching elements."}
    node = matches[choice]
    center = _bounds_center(node["bounds"])
    if not center:
        return {"ok": False, "error": "The selected element has no safe, valid screen bounds."}
    result = _rish_fixed("input tap %d %d" % center, timeout=10)
    return {"ok": bool(result.get("ok")), "matched_text": wanted,
            "match_index": choice, "tap": {"x": center[0], "y": center[1]},
            "error": result.get("stderr") or result.get("error")}


def type_text(args: dict) -> dict:
    value = args.get("text")
    if not isinstance(value, str) or not value or len(value) > 500:
        return {"ok": False, "error": "text must contain 1 to 500 characters."}
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return {"ok": False, "error": "Control characters and newlines are blocked."}
    nodes, error = _screen_nodes()
    if error:
        return {"ok": False, "error": error}
    focused = [node for node in nodes if node["focused"]]
    if len(focused) != 1:
        return {"ok": False, "error": "Exactly one focused UI element is required before typing."}
    field = focused[0]
    if field["password"] or "password" in field["class"].lower():
        return {"ok": False, "error": "Typing into password fields is blocked."}
    if not field.get("enabled", True):
        return {"ok": False, "error": "The focused field is disabled."}
    if "edittext" not in field["class"].lower():
        return {"ok": False, "error": "The focused element is not a recognised editable text field."}
    encoded = value.replace(" ", "%s")
    result = _rish_fixed("input text " + shlex.quote(encoded), timeout=15)
    return {"ok": bool(result.get("ok")), "characters": len(value),
            "focused_field_class": field["class"],
            "error": result.get("stderr") or result.get("error")}


def press_key(args: dict) -> dict:
    key = str(args.get("key") or "").strip().lower()
    codes = {"back": 4, "enter": 66, "tab": 61, "escape": 111,
             "home": 3, "menu": 82, "dpad_up": 19, "dpad_down": 20,
             "dpad_left": 21, "dpad_right": 22, "dpad_center": 23,
             "page_up": 92, "page_down": 93}
    if key not in codes:
        return {"ok": False, "error": "Unsupported key. Use back, enter, tab, escape, home, menu, dpad directions or page_up/page_down."}
    result = _rish_fixed("input keyevent " + str(codes[key]), timeout=10)
    return {"ok": bool(result.get("ok")), "key": key,
            "error": result.get("stderr") or result.get("error")}


def _tool_android_action(args: dict) -> dict:
    return android_action(
        action=args.get("action", "status"),
        package=args.get("package"),
        adb_cmd=args.get("adb_cmd"),
        shizuku_cmd=args.get("shizuku_cmd"),
        dry_run=bool(args.get("dry_run", True)),
        confirm=bool(args.get("confirm", False)),
    )

SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "android_action",
            "description": "Check ADB/Shizuku status or run guarded allowlisted app launch, adb, or shizuku commands.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "package": {"type": "string"},
                    "adb_cmd": {"type": "string"},
                    "shizuku_cmd": {"type": "string"},
                    "dry_run": {"type": "boolean"},
                    "confirm": {"type": "boolean"},
                },
                "required": [],
            },
        },
    }
]

SCHEMAS.extend([
    {
        "type": "function", "function": {
            "name": "inspect_screen",
            "description": "Read the current foreground Android accessibility hierarchy. Requires user approval because visible app content may be private. Password values are omitted and app-private storage is never read.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        }
    },
    {
        "type": "function", "function": {
            "name": "tap_text",
            "description": "Tap one enabled visible UI element by exact text or content description. Ambiguous matches require a match_index. Requires user approval.",
            "parameters": {"type": "object", "properties": {
                "text": {"type": "string"}, "match_index": {"type": "integer"}},
                "required": ["text"]},
        }
    },
    {
        "type": "function", "function": {
            "name": "type_text",
            "description": "Type up to 500 characters into exactly one focused, non-password Android EditText field. Requires user approval. Password fields and control characters are blocked.",
            "parameters": {"type": "object", "properties": {
                "text": {"type": "string"}}, "required": ["text"]},
        }
    },
    {
        "type": "function", "function": {
            "name": "press_key",
            "description": "Press a limited Android navigation key. Enter may submit a form. Requires user approval.",
            "parameters": {"type": "object", "properties": {
                "key": {"type": "string"}}, "required": ["key"]},
        }
    },
])
TOOLS = {
    "android_action": _tool_android_action,
}
TOOLS.update({
    "inspect_screen": inspect_screen,
    "tap_text": tap_text,
    "type_text": type_text,
    "press_key": press_key,
})

import re as _re

_PKG_RE = _re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z0-9_]+)+$")

def manage_app_allowlist(action: str = "list", package: str | None = None) -> dict:
    act = (action or "list").strip().lower()
    if act == "list":
        return {"ok": True, "action": "list", "allowed_packages": sorted(ALLOWED_PACKAGES)}

    pkg = (package or "").strip()
    if not _PKG_RE.match(pkg):
        return {
            "ok": False,
            "action": act,
            "error": "Invalid package name. Expected format like com.example.app.",
        }

    if act == "add":
        existed = pkg in ALLOWED_PACKAGES
        ALLOWED_PACKAGES.add(pkg)
        try:
            _persist_allowed_packages()
        except OSError as exc:
            if not existed:
                ALLOWED_PACKAGES.discard(pkg)
            return {"ok": False, "error": "Could not persist app allow-list: " + type(exc).__name__}
        return {"ok": True, "action": "add", "package": pkg, "allowed_packages": sorted(ALLOWED_PACKAGES)}

    if act == "remove":
        existed = pkg in ALLOWED_PACKAGES
        ALLOWED_PACKAGES.discard(pkg)
        try:
            _persist_allowed_packages()
        except OSError as exc:
            if existed:
                ALLOWED_PACKAGES.add(pkg)
            return {"ok": False, "error": "Could not persist app allow-list: " + type(exc).__name__}
        return {
            "ok": True,
            "action": "remove",
            "package": pkg,
            "removed": existed,
            "allowed_packages": sorted(ALLOWED_PACKAGES),
        }

    return {"ok": False, "error": f"Unknown allowlist action: {act}. Use list, add, or remove."}

def _tool_manage_app_allowlist(args: dict) -> dict:
    return manage_app_allowlist(
        action=args.get("action", "list"),
        package=args.get("package"),
    )

SCHEMAS.append(
    {
        "type": "function",
        "function": {
            "name": "manage_app_allowlist",
            "description": "List, add, or remove allowed Android package names for guarded launch_app actions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "package": {"type": "string"},
                },
                "required": [],
            },
        },
    }
)

TOOLS["manage_app_allowlist"] = _tool_manage_app_allowlist
