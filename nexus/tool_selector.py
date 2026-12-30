import re

INTENTS = {
    "app_launch": (
        ("launch app", "launch an app", "launch an android app",
         "launch android app", "open app", "open an app",
         "start app", "start an app"),
        {"launch_app"},
    ),
    "file_search": (
        ("find files", "search files", "list files", "python files",
         "list python files"),
        {"search_files", "list_folder", "find_files", "file_info"},
    ),
    "file_read": (
        ("read file", "read text file", "read this text file",
         "read this file", "open file", "open text file", "inspect file"),
        {"read_text_file", "open_file", "inspect_file", "file_info"},
    ),
    "file_write": (
        ("write file", "create file", "rename file"),
        {"write_text_file", "batch_rename"},
    ),
    "app_search": (
        ("list installed apps", "find installed apps",
         "search installed apps", "which apps are installed"),
        {"list_apps"},
    ),
    "battery": (
        ("battery", "battery level", "battery health"),
        {"battery_status"},
    ),
    "clipboard": (
        ("clipboard", "copy to clipboard", "read clipboard",
         "set clipboard"),
        {"clipboard"},
    ),
    "device": (
        ("device capabilities", "device information",
         "phone capabilities", "termux capabilities"),
        {"device_capabilities"},
    ),
    "android_bridge": (
        ("adb", "shizuku", "android action"),
        {"android_action"},
    ),
    "code": (
        ("write code", "debug code", "run python", "python script",
         "terminal", "shell command", "github", "git", "repository"),
        {"run_shell", "run_python", "shell_history", "manage_git",
         "inspect_file", "check_json"},
    ),
    "photos": (
        ("photo", "photos", "picture", "gallery"),
        {"find_photos", "index_photos", "describe_photo"},
    ),
    "math": (
        ("calculate", "calculator", "equation", "percentage"),
        {"calculate_math"},
    ),
    "notes": (
        ("note", "notes"),
        {"manage_notes"},
    ),
    "planning": (
        ("routine", "schedule", "plan", "task", "briefing"),
        {"manage_plan", "manage_routine", "manage_sessions",
         "get_briefing", "manage_diagnostics_schedule"},
    ),
    "time": (
        ("what time", "current time", "local time", "time now", "timezone"),
        {"get_local_time"},
    ),
    "workspace": (
        ("workspace", "project folder", "project files"),
        {"list_workspace", "read_workspace_file", "write_workspace_file",
         "run_workspace_check"},
    ),
    "diagnostics": (
        ("diagnostics", "health check", "check termux", "system status",
         "device status", "doctor"),
        {"run_diagnostics", "get_termux_environment", "device_capabilities"},
    ),
    "voice": (
        ("voice input", "listen to me", "listen speech", "dictate",
         "speak aloud", "read aloud", "text to speech"),
        {"listen_speech", "speak_aloud", "speak_text"},
    ),
    "security": (
        ("security scan", "scan for secrets", "check for leaked keys",
         "check repository security", "secret scan", "vault permissions",
         "scan repository", "leaked keys", "secret leak"),
        {"run_security_scan"},
    ),
}

NON_APP_TARGETS = {
    "a", "an", "my", "this", "that", "the", "app",
    "timer", "stopwatch", "alarm", "notes", "note",
    "file", "folder", "directory", "pdf", "document",
    "terminal", "settings",
}

TEXT_FILE_EXTENSIONS = (
    "txt|py|md|json|csv|xml|yaml|yml|ini|log|html|css|js"
)


def select_schemas(query, schemas):
    text = str(query or "").lower()
    selected = set()

    instructional_question = bool(
        re.match(
            r"^\s*(?:how|what|why|when|where|can|could|should|would)\b",
            text,
        )
    )

    def has(pattern):
        return bool(re.search(pattern, text))

    count_request = has(r"\b(?:count|how many)\b.*\bfiles?\b")
    instructional_folder_question = (
        instructional_question
        and has(r"\b(?:create|make)\s+(?:a\s+)?(?:new\s+)?folder\b")
    )

    # General file search.
    if has(
        r"\b(?:find|locate|search(?:\s+for)?)\s+"
        r"(?:(?:the|a|my)\s+)?files?\b"
    ):
        if has(r"\bsearch\b"):
            selected.add("search_files")
        else:
            selected.add("find_files")

    if has(r"\b(?:count|how many)\b.*\bfiles?\b"):
        selected.add("count_files")

    if has(r"\blargest files?\b"):
        selected.add("largest_files")

    # Combined file search and read.
    if (
        has(r"\b(?:find|search|locate)\b.*\bfiles?\b")
        and has(r"\bread\b")
    ):
        selected.update({
            "find_files", "search_files", "file_info", "read_text_file"
        })

    # File operations.
    if has(r"\b(?:create|make)\s+(?:a\s+)?(?:new\s+)?folder\b"):
        selected.add("make_folder")

    moving_notes = has(r"\b(?:move|transfer)\b.*\bnotes?\b")
    if has(r"\b(?:move|transfer)\b.*\b(?:files?|folders?|notes?)\b"):
        selected.add("move_paths")

    if has(r"\b(?:delete|remove|erase)\b.*\b(?:files?|folders?|duplicates?)\b"):
        selected.add("delete_paths")

    if has(r"\b(?:rename)\b.*\bfiles?\b"):
        selected.add("batch_rename")

    if has(r"\b(?:list|show|open)\b.*\bfolder\b"):
        selected.add("list_folder")

    if has(r"\bfind folder\b"):
        selected.add("find_folder")

    if has(r"\b(?:copy)\b.*\b(?:files?|folders?)\b"):
        selected.add("copy_paths")

    if has(r"\barchive\b.*\bfiles?\b"):
        selected.add("archive_files")

    if has(r"\bundo\b.*\b(?:file|move|delete|rename)\b"):
        selected.add("undo_file_action")

    # File extensions.
    file_match = re.search(
        r"\b[\w.-]+\.(" + TEXT_FILE_EXTENSIONS + r")\b",
        text,
    )
    if file_match:
        selected.update({
            "read_text_file", "open_file", "inspect_file", "file_info"
        })

    # PDF operations.
    if has(r"\bpdfs?\b"):
        selected.add("find_pdfs")

        if has(r"\b(?:read|extract)\b"):
            selected.add("read_pdf")

        if has(r"\bopen\b"):
            selected.add("open_pdf")

        if has(r"\bverify\b"):
            selected.add("verify_pdfs")

        if has(r"\bconvert\b"):
            selected.add("pdf_to_text")

    # Web operations.
    if has(
        r"\b(?:search|look up|find)\b.*"
        r"\b(?:web|internet|online|news)\b"
    ):
        selected.add("web_search")

    if has(
        r"\b(?:open|read|summari[sz]e|visit)\b.*"
        r"\b(?:website|webpage|url|link)\b"
    ):
        selected.add("read_webpage")

    if has(r"\bdiscover websites?\b"):
        selected.add("discover_sites")

    # Memory operations.
    if has(
        r"\b(?:remember that|save (?:this|that)|"
        r"store (?:this|that))\b"
    ):
        selected.add("save_memory")
    elif has(r"\bforget\b"):
        selected.add("forget_memory")
    elif has(
        r"\b(?:what do you remember|what have you remembered|"
        r"recall|search memory|memory)\b"
    ):
        selected.add("search_memory")

    # Package-name requests.
    if has(
        r"\b(?:package name|package id|package identifier|"
        r"application id)\b"
    ):
        selected.add("list_apps")

    # Existing intent groups, excluding intents handled above.
    for intent, (phrases, names) in INTENTS.items():
        if intent in {"file_read", "file_write"}:
            continue
        if intent == "file_search" and count_request:
            continue

        if any(
            re.search(r"\b" + re.escape(phrase) + r"\b", text)
            for phrase in phrases
        ):
            selected.update(names)

    # Resolve overlapping notes and file-operation intents.
    if moving_notes:
        selected.discard("manage_notes")

    # Do not execute instructional questions as commands.
    if instructional_question:
        selected.discard("launch_app")
    if instructional_folder_question:
        selected.discard("make_folder")

    # Natural app launching.
    app_match = re.search(
        r"\b(?:open|launch|start)\s+(?:the\s+)?"
        r"([a-z0-9][\w.-]*(?:\s+\d+)?)\b",
        text,
    )

    if app_match and not instructional_question and not file_match:
        target = app_match.group(1).split()[0].strip(".")
        if target not in NON_APP_TARGETS:
            selected.add("launch_app")

    return [
        schema for schema in schemas
        if schema.get("function", {}).get("name") in selected
    ]
