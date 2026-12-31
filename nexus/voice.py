"""Voice input helper via Termux:API for NEXUS."""
import argparse
import json
import os
import shutil
import signal
import subprocess
from nexus import termux_api


def _stop_process(proc) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        pass
    try:
        proc.communicate(timeout=2)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        pass
    proc.communicate()


def listen_once(timeout: int = 25) -> dict:
    cmd = "termux-speech-to-text"
    if not shutil.which(cmd):
        return {
            "error": "'termux-speech-to-text' is not installed. Install the Termux:API Android app and run: pkg install termux-api"
        }
    lim = max(5, min(int(timeout or 25), 90))
    proc = None
    try:
        proc = subprocess.Popen(
            [cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", start_new_session=(os.name == "posix")
        )
        try:
            stdout, stderr = proc.communicate(timeout=lim)
        except subprocess.TimeoutExpired:
            _stop_process(proc)
            return {"error": f"Speech recognition timed out after {lim}s."}
        except KeyboardInterrupt:
            _stop_process(proc)
            raise
        proc = subprocess.CompletedProcess([cmd], proc.returncode, stdout, stderr)
    except OSError as e:
        return {"error": f"Failed to run '{cmd}': {e}"}

    if proc.returncode != 0:
        return {"error": (proc.stderr or proc.stdout or f"'{cmd}' exited with {proc.returncode}").strip()[:200]}

    transcript = " ".join((proc.stdout or "").split()).strip()
    if not transcript:
        return {"ok": False, "transcript": "", "note": "No speech captured."}
    return {"ok": True, "transcript": transcript}


def run_session(max_turns: int = 10, listen=listen_once, ask=None,
                speak=None) -> dict:
    """Run a bounded, foreground, turn-based voice session. Never listens in background."""
    try:
        turns = int(max_turns)
    except (TypeError, ValueError):
        return {"ok": False, "error": "max_turns must be an integer from 1 to 20."}
    if not 1 <= turns <= 20:
        return {"ok": False, "error": "max_turns must be from 1 to 20."}
    if not callable(ask) or not callable(speak):
        return {"ok": False, "error": "ask and speak callbacks are required."}
    completed = 0
    try:
        for _ in range(turns):
            captured = listen()
            if not captured.get("ok"):
                return {"ok": completed > 0, "turns": completed,
                        "stopped": "no_speech_or_listen_error",
                        "detail": captured}
            transcript = " ".join(str(captured.get("transcript") or "").split()).strip()
            if not transcript:
                return {"ok": completed > 0, "turns": completed,
                        "stopped": "empty_transcript"}
            if transcript.casefold() in {"stop listening", "end voice session", "goodbye"}:
                return {"ok": True, "turns": completed, "stopped": "user_requested"}
            response = ask(transcript)
            if not isinstance(response, str) or not response.strip():
                return {"ok": False, "turns": completed,
                        "stopped": "empty_assistant_response"}
            spoken = speak(response[:1000])
            if isinstance(spoken, dict) and spoken.get("error"):
                return {"ok": False, "turns": completed,
                        "stopped": "speech_output_error", "detail": spoken}
            completed += 1
    except KeyboardInterrupt:
        return {"ok": True, "turns": completed, "stopped": "user_interrupted"}
    return {"ok": True, "turns": completed, "stopped": "turn_limit_reached"}


SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "listen_speech",
            "description": "Capture a spoken phrase using Android speech-to-text via Termux:API and return the transcript.",
            "parameters": {
                "type": "object",
                "properties": {
                    "timeout": {"type": "integer", "description": "Listen timeout in seconds (5-90, default 25)"},
                },
            },
        },
    }
]

TOOLS = {
    "listen_speech": lambda a: listen_once(timeout=int(a.get("timeout") or 25)),
    "speak_aloud": lambda a: termux_api.speak(a.get("text") or ""),
}
SCHEMAS.append(
    {
        "type": "function",
        "function": {
            "name": "speak_aloud",
            "description": "Speak a short response aloud using Android TTS via Termux:API.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    }
)


def main() -> None:
    p = argparse.ArgumentParser(prog="nexus.voice")
    sub = p.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("listen"); ls.add_argument("--timeout", type=int, default=25)
    sp = sub.add_parser("say"); sp.add_argument("text")
    a = p.parse_args()
    if a.cmd == "listen":
        print(json.dumps(listen_once(a.timeout), indent=2, ensure_ascii=False))
    else:
        print(json.dumps(termux_api.speak(a.text), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
