import json
import os
import re
import subprocess
import shlex
import shutil
from pathlib import Path
from difflib import SequenceMatcher

CACHE = Path.home() / ".cache" / "nexus" / "app_labels.json"
USER_ID = "0"

def run(cmd, timeout=15):
    """Run fixed Android package-manager commands through Shizuku when available."""
    try:
        if cmd and cmd[0] in {"cmd", "am", "pm"} and shutil.which("rish"):
            return subprocess.run(
                ["rish", "-c", shlex.join(cmd)],
                capture_output=True, text=True, timeout=timeout
            )
        if not cmd or not shutil.which(cmd[0]):
            return None
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
    except Exception:
        return None

def normalize(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())

def installed_packages():
    result = run(["cmd", "package", "list", "packages",
                  "--user", USER_ID])
    if not result or result.returncode != 0:
        return []

    return sorted(set(
        match.group(1)
        for line in result.stdout.splitlines()
        if (match := re.search(r"package:([\w.]+)", line))
    ))

def apk_path(package):
    result = run(["cmd", "package", "path",
                  "--user", USER_ID, package])
    if not result or result.returncode != 0:
        return None

    paths = [
        line.strip().replace("package:", "", 1)
        for line in result.stdout.splitlines()
        if line.strip().startswith("package:")
    ]

    return next((p for p in paths if p.endswith("/base.apk")),
                paths[0] if paths else None)

def extract_label(package):
    """Resolve a display label when possible; package ID is a safe fallback."""
    path = apk_path(package)
    if not path or not shutil.which("aapt2"):
        return {"name": package, "package": package}

    result = run(["aapt2", "dump", "badging", path], timeout=20)
    if not result or result.returncode != 0:
        return {"name": package, "package": package}

    labels = re.findall(
        r"^application-label(?:-[^:]+)?:'([^']*)'",
        result.stdout,
        re.MULTILINE
    )

    label = labels[0].strip() if labels else package
    return {"name": label, "package": package}

def save_cache(apps):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    temp = CACHE.with_suffix(".tmp")
    temp.write_text(json.dumps(apps, ensure_ascii=False))
    temp.replace(CACHE)

def load_cache():
    try:
        data = json.loads(CACHE.read_text())
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def discover_apps(refresh=False):
    if not refresh:
        cached = load_cache()
        if cached:
            return cached

    packages = installed_packages()
    if not packages:
        return load_cache()

    from concurrent.futures import ThreadPoolExecutor, as_completed

    apps = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(extract_label, p) for p in packages]
        for future in as_completed(futures):
            try:
                app = future.result()
                if app:
                    apps.append(app)
            except Exception:
                continue

    apps.sort(key=lambda a: a["name"].lower())
    save_cache(apps)
    return apps

def list_apps(args):
    query = (args.get("query") or "").strip()
    apps = discover_apps(refresh=bool(args.get("refresh")))

    if query:
        q = normalize(query)
        apps = [
            a for a in apps
            if q in normalize(a["name"])
            or q in normalize(a["package"])
        ]

    if not apps:
        return {"count": 0, "apps": [], "error": "No installed-app list is available. Check that Shizuku is running, rish is authorised for Termux, then refresh the app list."}
    return {"count": len(apps), "apps": apps[:100]}

def resolve_app(query):
    q = normalize(query)

    if not q:
        return None

    if re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+",
                    query.strip()):
        return query.strip()

    apps = discover_apps()

    exact = [a for a in apps if normalize(a["name"]) == q]
    if len(exact) == 1:
        return exact[0]["package"]
    if len(exact) > 1:
        return {"choices": exact[:10]}

    partial = [
        a for a in apps
        if q in normalize(a["name"])
        or q in normalize(a["package"])
    ]

    if len(partial) == 1:
        return partial[0]["package"]
    if len(partial) > 1:
        return {"choices": partial[:10]}

    scored = sorted(
        (
            (SequenceMatcher(None, q, normalize(a["name"])).ratio(), a)
            for a in apps
        ),
        key=lambda item: item[0],
        reverse=True
    )

    if scored and scored[0][0] >= 0.78:
        best_score = scored[0][0]
        close = [
            a for score, a in scored
            if score >= max(0.78, best_score - 0.05)
        ]
        if len(close) == 1:
            return close[0]["package"]
        return {"choices": close[:10]}

    return None

def launch_app(args):
    query = (args.get("app") or "").strip()
    if not query:
        return {"ok": False, "error": "Specify an app name."}

    package = resolve_app(query)

    if isinstance(package, dict):
        return {
            "ok": False,
            "error": "Multiple possible apps. Please choose one.",
            **package
        }

    if not package:
        return {
            "ok": False,
            "error": f"Couldn't find installed app: {query}"
        }

    resolved = run([
        "cmd", "package", "resolve-activity", "--brief",
        "--user", USER_ID,
        "-a", "android.intent.action.MAIN",
        "-c", "android.intent.category.LAUNCHER",
        "-p", package
    ])

    if not resolved or resolved.returncode != 0:
        return {
            "ok": False,
            "package": package,
            "error": resolved.stderr.strip() if resolved
                     else "Activity resolution failed."
        }

    component = next(
        (
            line.strip() for line in reversed(
                resolved.stdout.splitlines()
            )
            if "/" in line and not line.strip().startswith("priority=")
        ),
        None
    )

    if not component or component.startswith("No activity"):
        return {
            "ok": False,
            "package": package,
            "error": "No launcher activity is available."
        }

    result = run([
        "am", "start", "--user", USER_ID,
        "-W", "-n", component
    ])

    output = ""
    if result:
        output = (result.stdout or "") + (result.stderr or "")

    if result and result.returncode == 0 and "Error:" not in output:
        return {
            "ok": True,
            "app": query,
            "package": package,
            "activity": component,
            "output": output.strip()
        }

    return {
        "ok": False,
        "package": package,
        "activity": component,
        "error": output.strip() or "Android launch failed."
    }

SCHEMAS = [
    {"type": "function", "function": {
        "name": "launch_app",
        "description": "Find and launch an installed Android app by its display name or package ID.",
        "parameters": {
            "type": "object",
            "properties": {"app": {"type": "string"}},
            "required": ["app"]
        }
    }},
    {"type": "function", "function": {
        "name": "list_apps",
        "description": "Search installed Android apps by display name or package ID.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}}
        }
    }}
]

TOOLS = {
    "launch_app": launch_app,
    "list_apps": list_apps
}
