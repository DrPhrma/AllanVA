import os
import shutil
import subprocess
from pathlib import Path

def _cmd_info(name: str) -> dict:
    path = shutil.which(name)
    return {"available": bool(path), "path": path}

def _probe_pm_packages() -> dict:
    if not shutil.which("pm"):
        return {"permitted": False, "reason": "pm command not found"}
    try:
        res = subprocess.run(
            ["pm", "list", "packages"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        if res.returncode == 0 and out:
            lines = [ln.replace("package:", "", 1).strip() for ln in out.splitlines() if ln.strip()]
            return {"permitted": True, "sample_count": len(lines)}
        return {"permitted": False, "reason": (err or out or f"exit={res.returncode}")[:200]}
    except Exception as e:
        return {"permitted": False, "reason": str(e)[:200]}

def detect_capabilities() -> dict:
    storage_roots = [
        Path.home() / "storage" / "shared",
        Path("/sdcard"),
    ]
    linked_storage = next((str(p) for p in storage_roots if p.exists() and os.access(p, os.R_OK)), None)

    termux_cmds = [
        "termux-open",
        "termux-share",
        "termux-notification",
        "termux-notification-list",
        "termux-battery-status",
        "termux-clipboard-get",
        "termux-clipboard-set",
        "termux-tts-speak",
        "termux-speech-to-text",
        "termux-volume",
        "termux-brightness",
        "termux-torch",
    ]
    cmds = {c: _cmd_info(c) for c in termux_cmds}
    bridges = {
        "adb": _cmd_info("adb"),
        "rish_shizuku": _cmd_info("rish"),
    }
    pm_status = _probe_pm_packages()
    shizuku_script = bridges['rish_shizuku']['available']

    has_termux_api = any(
        cmds[k]["available"]
        for k in ("termux-battery-status", "termux-clipboard-get", "termux-tts-speak", "termux-speech-to-text", "termux-notification", "termux-volume", "termux-brightness", "termux-torch")
    )
    has_bridge = bridges["adb"]["available"] or bridges["rish_shizuku"]["available"]

    if bridges["rish_shizuku"]["available"] and not pm_status.get("permitted"):
        tier = "shizuku_bridge_unverified"
    elif has_bridge and pm_status.get("permitted"):
        tier = "privileged_bridge"
    elif has_termux_api or linked_storage:
        tier = "termux_standard"
    else:
        tier = "base_cli"

    hints = []
    if not linked_storage:
        hints.append("Run termux-setup-storage and grant storage permission to access /sdcard folders.")
    if not has_termux_api:
        hints.append("Install Termux:API app and 'pkg install termux-api' for battery, clipboard, TTS, speech input, notifications, volume, brightness, and flashlight controls.")
    if not shizuku_script:
        hints.append("For advanced Android controls, install Shizuku, start its service using Wireless debugging or a supported root method, then enable its terminal-app integration and make the rish command available in Termux. Pairing and starting the service are separate steps.")
    elif not pm_status.get("permitted"):
        hints.append("The rish command is installed, but Android package-manager access has not been verified. Open Shizuku, confirm its service is running, authorize the terminal app if prompted, then run /doctor again.")
    if not pm_status.get("permitted") and not has_bridge:
        hints.append("Direct pm/am package queries are restricted on standard Android; configure Shizuku (rish) or Wireless ADB for advanced device control.")

    return {
        "tier": tier,
        "shared_storage": {"accessible": bool(linked_storage), "path": linked_storage},
        "termux_commands": cmds,
        "bridges": bridges,
        "shizuku": {
            "rish_installed": shizuku_script,
            "runtime_access_verified": None,
            "verification": "Run verify_shizuku_access explicitly to check the live Shizuku grant.",
            "note": "AllanVA does not pair or start Shizuku automatically. Pair/start it in the Shizuku app, then grant terminal-app access explicitly.",
        },
        "pm_packages": pm_status,
        "setup_hints": hints,
    }


def verify_shizuku_access(_args: dict | None = None) -> dict:
    """Explicitly test whether this Termux session is authorized by Shizuku."""
    if not shutil.which("rish"):
        return {"ok": False, "authorized": False, "error": "rish is not installed. Follow shizuku_setup_guide first."}
    try:
        result = subprocess.run(["rish", "-c", "id"], capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired:
        return {"ok": False, "authorized": False, "error": "Shizuku verification timed out. Check that its service is running."}
    except OSError as exc:
        return {"ok": False, "authorized": False, "error": "Could not start rish: " + type(exc).__name__}
    if result.returncode != 0:
        return {"ok": True, "authorized": False, "error": (result.stderr or result.stdout or "Shizuku did not authorize this terminal session.")[:240], "next_step": "Open Shizuku, start its service, and grant Termux access when Android asks. Then run this check again."}
    return {"ok": True, "authorized": True, "message": "Shizuku authorized the Termux shell. Only explicitly supported actions are available."}


def shizuku_setup_guide(_args: dict | None = None) -> dict:
    """Return safe, user-driven Shizuku pairing and Termux bridge instructions."""
    status = detect_capabilities()
    return {
        "status": status.get("shizuku", {}),
        "steps": [
            "Install Shizuku from its official distribution source and open it.",
            "On Android 11 or newer: enable Developer options, open Wireless debugging, and keep the phone on the same Wi-Fi network only if your Android pairing flow requires it.",
            "In Shizuku, choose Pairing. In Android Wireless debugging, choose Pair device with pairing code, then enter the displayed code in the Shizuku pairing notification.",
            "Return to Shizuku and tap Start. Pairing and starting are separate actions. Android may stop the service after a reboot, so check Shizuku again after restarting the phone.",
            "In Shizuku, open the terminal-app integration instructions and follow its own steps to install the rish script into Termux. Do not use an untrusted copy of rish.",
            "Return to Termux and run /doctor. AllanVA will report whether rish is present and whether read-only Android package access is working.",
            "When Android asks whether Termux may use Shizuku, review the request and grant it only if you intended to enable AllanVA's Android controls."
        ],
        "notes": [
            "On Android versions without Wireless debugging, Shizuku requires a supported root or computer-assisted ADB start method.",
            "Shizuku does not bypass every Android app sandbox or grant access to another app's private messages or account data.",
            "AllanVA does not pair, start, or grant Shizuku access silently."
        ]
    }

def _tool_device_capabilities(_args: dict) -> dict:
    return detect_capabilities()

SCHEMAS = [
    {"type": "function", "function": {"name": "verify_shizuku_access", "description": "Explicitly test whether the current Termux shell has been authorized by the running Shizuku service.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {
        "type": "function",
        "function": {
            "name": "shizuku_setup_guide",
            "description": "Show user-driven Shizuku pairing, service-start, Termux rish setup, and verification steps.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "device_capabilities",
            "description": "Detect Android/Termux capabilities, storage access, Termux:API availability, and ADB/Shizuku bridge status across any Android phone.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    }
]

TOOLS = {
    "device_capabilities": _tool_device_capabilities,
    "shizuku_setup_guide": shizuku_setup_guide,
    "verify_shizuku_access": verify_shizuku_access,
}
