"""Consent-based Android connectivity status and settings shortcuts."""
import re
import shutil
import subprocess

_SETTINGS = {
    "wifi": "android.settings.WIFI_SETTINGS",
    "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
    "internet": "android.settings.panel.action.INTERNET_CONNECTIVITY",
}


def _rish(command: str, timeout: int = 10):
    if not shutil.which("rish"):
        return None, "rish is not installed. Set up Shizuku and its Termux integration first."
    try:
        result = subprocess.run(
            ["rish", "-c", command], capture_output=True, text=True,
            errors="replace", timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return None, "Shizuku command timed out. Check that its service is running."
    except OSError as exc:
        return None, "Could not start Shizuku bridge: " + type(exc).__name__
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Shizuku command was denied.").strip()
        return None, detail[:240]
    return result.stdout[:16000], None


def _state(text: str, patterns: tuple[str, ...]) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            value = match.group(1).lower()
            if value in {"true", "1", "enabled", "on"}:
                return "on"
            if value in {"false", "0", "disabled", "off"}:
                return "off"
    return "unknown"


def connectivity_status(_args: dict | None = None) -> dict:
    """Read Wi-Fi and Bluetooth service dumps through an explicitly authorised Shizuku bridge."""
    wifi, wifi_error = _rish("dumpsys wifi")
    bluetooth, bluetooth_error = _rish("dumpsys bluetooth_manager")
    if wifi is None and bluetooth is None:
        return {
            "ok": False, "error": wifi_error or bluetooth_error or "Connectivity status unavailable.",
            "next_step": "Start Shizuku, authorize Termux, then run /doctor and verify_shizuku_access."
        }

    wifi_state = _state(wifi or "", (
        r"Wi-Fi is (enabled|disabled)",
        r"mWifiEnabled\s*[=:]\s*(true|false)",
        r"wifiEnabled\s*[=:]\s*(true|false)",
    ))
    bluetooth_state = _state(bluetooth or "", (
        r"enabled:\s*(true|false)",
        r"mEnabled\s*[=:]\s*(true|false)",
        r"Bluetooth enabled:\s*(true|false)",
    ))
    return {
        "ok": True,
        "wifi": {"state": wifi_state, "available": wifi is not None,
                 "error": wifi_error},
        "bluetooth": {"state": bluetooth_state, "available": bluetooth is not None,
                      "error": bluetooth_error},
        "note": "Read-only service status. Unknown means this Android build exposes no recognised state line; it does not mean the radio is off."
    }


def open_connectivity_settings(args: dict) -> dict:
    """Open a standard Android settings page; the user makes any connectivity change."""
    target = str(args.get("target") or "").strip().lower()
    action = _SETTINGS.get(target)
    if not action:
        return {"ok": False, "error": "target must be wifi, bluetooth, or internet."}
    output, error = _rish("am start -a " + action, timeout=12)
    if error:
        return {"ok": False, "error": error,
                "next_step": "Check Shizuku is running and Termux is authorized."}
    return {"ok": True, "target": target, "action": action,
            "output": (output or "").strip()[-500:],
            "note": "Android settings opened. Review and make the change yourself."}


SCHEMAS = [
    {"type": "function", "function": {
        "name": "connectivity_status",
        "description": "Read Wi-Fi and Bluetooth status using authorised Shizuku dumpsys access. Read-only; reports unknown when the Android build does not expose a recognised state.",
        "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    }},
    {"type": "function", "function": {
        "name": "open_connectivity_settings",
        "description": "Open Android Wi-Fi, Bluetooth, or Internet settings so the user can review and change connectivity themselves. Requires approval.",
        "parameters": {"type": "object", "properties": {
            "target": {"type": "string", "enum": ["wifi", "bluetooth", "internet"]}
        }, "required": ["target"], "additionalProperties": False}
    }},
]

TOOLS = {
    "connectivity_status": connectivity_status,
    "open_connectivity_settings": open_connectivity_settings,
}
