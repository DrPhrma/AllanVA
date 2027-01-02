"""User-reviewed email draft composition via Android's mailto intent.

This module never reads inboxes, attaches files or sends mail. It only opens
the installed mail app with a prefilled draft after an approval-gated tool call.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from urllib.parse import quote


_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def _addresses(value, field):
    if value in (None, ""):
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        items = [str(part).strip() for part in value]
    else:
        raise ValueError(field + " must be a comma-separated list of email addresses.")
    if len(items) > 5 or any(not item or len(item) > 254 or not _EMAIL.fullmatch(item) for item in items):
        raise ValueError(field + " contains an invalid address or more than five recipients.")
    return items


def compose_email_draft(args: dict) -> dict:
    try:
        recipients = _addresses(args.get("to"), "to")
        cc = _addresses(args.get("cc"), "cc")
        subject = str(args.get("subject") or "")
        body = str(args.get("body") or "")
        if not recipients:
            raise ValueError("At least one valid recipient is required.")
        if len(subject) > 200 or any(ord(ch) < 32 or ord(ch) == 127 for ch in subject):
            raise ValueError("Subject must be at most 200 characters and contain no control characters.")
        if len(body) > 8000:
            raise ValueError("Email body exceeds the 8000 character limit.")
        if any((ord(ch) < 32 and ch not in "\t\n\r") or ord(ch) == 127 for ch in body):
            raise ValueError("Email body contains unsupported control characters.")
        uri = "mailto:" + ",".join(quote(address, safe="@.") for address in recipients)
        params = []
        if cc:
            params.append("cc=" + quote(",".join(cc), safe="@.,"))
        if subject:
            params.append("subject=" + quote(subject, safe=""))
        if body:
            params.append("body=" + quote(body, safe=""))
        if params:
            uri += "?" + "&".join(params)
        opener = shutil.which("termux-open")
        if opener:
            command = [opener, uri]
        else:
            am = shutil.which("am")
            if not am:
                return {"ok": False, "error": "termux-open and Android am are unavailable."}
            command = [am, "start", "-a", "android.intent.action.SENDTO", "-d", uri]
        proc = subprocess.run(command, capture_output=True, text=True,
                              errors="replace", timeout=15, shell=False)
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or proc.stdout or "Could not open mail composer.")[:300]}
        return {"ok": True, "opened": True, "recipient_count": len(recipients),
                "cc_count": len(cc), "subject_characters": len(subject),
                "body_characters": len(body),
                "note": "A draft was opened in the installed mail app. Review it and press Send yourself; AllanVA did not send or store the message."}
    except (ValueError, subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "error": str(exc)[:300]}


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "compose_email_draft",
        "description": "Open the installed Android mail app with a prefilled email draft. This never reads inboxes, sends mail or attaches files. The user must review and send manually. Requires approval.",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                "cc": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to"],
        },
    },
}]
TOOLS = {"compose_email_draft": compose_email_draft}
