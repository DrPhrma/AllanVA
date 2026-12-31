"""Local audio discovery and M3U playlist creation for AllanVA.

Only scans user-shared storage. It never reads streaming-app databases or
private application data. Playlist writes require an interactive approval.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from nexus import fileops as fo, phone

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus",
                    ".wav", ".wma", ".aiff", ".ape"}
MAX_SCAN_FILES = 12000
MAX_RESULTS = 100
PLAYLIST_DIRNAME = "AllanVA Playlists"


def _text(value) -> str:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if value is None:
        return ""
    return str(value).strip()


def _tag_value(tags, names) -> str:
    if not tags:
        return ""
    for name in names:
        try:
            value = tags.get(name)
        except Exception:
            value = None
        text = _text(value)
        if text:
            return text
    return ""


def _metadata(path: str) -> dict:
    title = artist = album = genre = ""
    try:
        from mutagen import File as MutagenFile
        audio = MutagenFile(path, easy=True)
        tags = audio.tags if audio else None
        title = _tag_value(tags, ("title",))
        artist = _tag_value(tags, ("artist", "albumartist"))
        album = _tag_value(tags, ("album",))
        genre = _tag_value(tags, ("genre",))
    except Exception:
        pass
    stem = Path(path).stem
    if not title:
        title = re.sub(r"[_]+", " ", stem).strip()
    return {"path": path, "title": title[:180], "artist": artist[:120],
            "album": album[:160], "genre": genre[:100],
            "filename": os.path.basename(path)}


def scan_music() -> dict:
    root = os.path.realpath(phone.SHARED)
    if not os.path.isdir(root) or not os.access(root, os.R_OK):
        return {"ok": False, "error": "Phone shared storage is unavailable. Run termux-setup-storage and grant access."}
    preferred = ("Music", "Download", "Podcasts", "Audiobooks", "Recordings", "Alarms", "Ringtones")
    scan_roots = [os.path.join(root, name) for name in preferred
                  if os.path.isdir(os.path.join(root, name))]
    if not scan_roots:
        scan_roots = [root]
    tracks, seen, truncated = [], 0, False
    for scan_root in scan_roots:
        for current, dirs, files in os.walk(scan_root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and not os.path.islink(os.path.join(current, d))]
            for filename in files:
                if filename.startswith(".") or Path(filename).suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                path = os.path.join(current, filename)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                try:
                    if os.path.getsize(path) <= 0:
                        continue
                except OSError:
                    continue
                seen += 1
                if seen > MAX_SCAN_FILES:
                    truncated = True
                    break
                tracks.append(_metadata(path))
            if truncated:
                break
        if truncated:
            break
    tracks.sort(key=lambda t: (t["artist"].lower(), t["title"].lower()))
    return {"ok": True, "tracks": tracks, "count": len(tracks),
            "truncated": truncated,
            "metadata_note": "Tags are read when available; otherwise the filename is used. Only shared storage is scanned."}


def _matches(track: dict, query: str, field: str) -> bool:
    q = query.casefold().strip()
    if not q:
        return True
    fields = {
        "all": ("title", "artist", "album", "genre", "filename"),
        "title": ("title", "filename"), "artist": ("artist",),
        "album": ("album",), "genre": ("genre",),
    }
    return any(q in track.get(key, "").casefold() for key in fields[field])


def search_music(args: dict) -> dict:
    query = str(args.get("query") or "").strip()[:120]
    if not query:
        return {"ok": False, "error": "Enter a title, artist, album, or genre to search for."}
    field = str(args.get("field") or "all")
    if field not in {"all", "title", "artist", "album", "genre"}:
        return {"ok": False, "error": "field must be all, title, artist, album, or genre."}
    result = scan_music()
    if not result.get("ok"):
        return result
    matches = [t for t in result["tracks"] if _matches(t, query, field)]
    return {"ok": True, "query": query, "field": field,
            "found": len(matches), "results": matches[:MAX_RESULTS],
            "truncated": len(matches) > MAX_RESULTS or result["truncated"],
            "note": result["metadata_note"]}


def create_music_playlist(args: dict) -> dict:
    query = str(args.get("query") or "")[:120].strip()
    field = str(args.get("field") or "all")
    name = str(args.get("name") or "").strip()
    if not query or not name:
        return {"ok": False, "error": "A non-empty search query and playlist name are required."}
    if field not in {"all", "title", "artist", "album", "genre"}:
        return {"ok": False, "error": "field must be all, title, artist, album, or genre."}
    safe_name = re.sub(r'[\\/:*?"<>|]+', " ", name).strip(" .")[:70]
    if not safe_name:
        return {"ok": False, "error": "Playlist name is invalid."}
    result = scan_music()
    if not result.get("ok"):
        return result
    matches = [t for t in result["tracks"] if _matches(t, query, field)]
    if not matches:
        return {"ok": False, "error": "No matching local tracks were found. No playlist was created."}
    if len(matches) > 500:
        matches = matches[:500]
    shared = os.path.realpath(phone.SHARED)
    playlist_dir = os.path.join(shared, "Music", PLAYLIST_DIRNAME)
    target = os.path.join(playlist_dir, safe_name + ".m3u8")
    if os.path.exists(target):
        return {"ok": False, "error": "A playlist with that name already exists. Choose another name; existing playlists are never overwritten."}
    preview = [f'{t["artist"] + " - " if t["artist"] else ""}{t["title"]}' for t in matches[:8]]
    stop = fo._gate(
        "AllanVA wants to CREATE a local M3U8 playlist. No tracks will be moved or changed:",
        [f"Playlist: {safe_name}", f"Matching tracks: {len(matches)}",
         f"Destination: {target}", *preview],
    )
    if stop:
        return stop
    try:
        os.makedirs(playlist_dir, exist_ok=True)
        with open(target, "x", encoding="utf-8", newline="\n") as handle:
            handle.write("#EXTM3U\n")
            for track in matches:
                label = (track["artist"] + " - " if track["artist"] else "") + track["title"]
                handle.write(f"#EXTINF:-1,{label}\n{track['path']}\n")
    except FileExistsError:
        return {"ok": False, "error": "A playlist with that name already exists. Nothing was overwritten."}
    except OSError as exc:
        return {"ok": False, "error": "Could not create playlist: " + str(exc)[:160]}
    return {"ok": True, "playlist": target, "tracks": len(matches),
            "format": "M3U8", "note": "Created a local playlist file. Whether a music app imports it depends on that app; this does not alter any streaming-service account playlist."}



def add_music_to_playlist(args: dict) -> dict:
    """Append matching local tracks to an existing AllanVA M3U8 playlist."""
    name = str(args.get("name") or "").strip()
    query = str(args.get("query") or "").strip()[:120]
    field = str(args.get("field") or "all")
    if not name or not query:
        return {"ok": False, "error": "An existing playlist name and track search query are required."}
    if field not in {"all", "title", "artist", "album", "genre"}:
        return {"ok": False, "error": "field must be all, title, artist, album, or genre."}
    safe_name = re.sub(r'[\\/:*?"<>|]+', " ", name).strip(" .")[:70]
    if not safe_name or safe_name != name:
        return {"ok": False, "error": "Use the exact playlist name without a file extension or path."}

    shared = os.path.realpath(phone.SHARED)
    folder, paths = _playlist_files()
    target = os.path.join(folder or "", safe_name + ".m3u8")
    if target not in paths or os.path.islink(target):
        return {"ok": False, "error": "That local AllanVA playlist was not found. List playlists first."}
    parsed = _read_playlist(target, shared)
    if not parsed.get("ok"):
        return parsed

    library = scan_music()
    if not library.get("ok"):
        return library
    matches = [track for track in library["tracks"] if _matches(track, query, field)]
    existing = {entry["path"] for entry in parsed["entries"]}
    additions = [track for track in matches if track["path"] not in existing][:500]
    if not additions:
        return {"ok": True, "playlist": target, "added": 0,
                "note": "No new matching tracks were found; the playlist was not changed."}

    preview = [f'{track["artist"] + " - " if track["artist"] else ""}{track["title"]}'
               for track in additions[:8]]
    stop = fo._gate(
        "AllanVA wants to APPEND tracks to an existing local M3U8 playlist. Existing entries will be preserved:",
        [f"Playlist: {safe_name}", f"New tracks: {len(additions)}",
         f"Destination: {target}", *preview],
    )
    if stop:
        return stop

    temp = target + ".allanva-tmp"
    try:
        if os.path.exists(temp) or os.path.islink(temp):
            return {"ok": False, "error": "A temporary playlist file already exists. Nothing was changed."}
        with open(temp, "x", encoding="utf-8", newline="\\n") as handle:
            handle.write("#EXTM3U\\n")
            for entry in parsed["entries"]:
                handle.write(f'#EXTINF:-1,{entry["title"]}\\n{entry["path"]}\\n')
            for track in additions:
                label = (track["artist"] + " - " if track["artist"] else "") + track["title"]
                handle.write(f"#EXTINF:-1,{label}\\n{track['path']}\\n")
        if os.path.islink(target) or not os.path.isfile(target):
            os.unlink(temp)
            return {"ok": False, "error": "Playlist changed during the operation. No replacement was made."}
        os.replace(temp, target)
    except OSError as exc:
        try:
            if os.path.exists(temp):
                os.unlink(temp)
        except OSError:
            pass
        return {"ok": False, "error": "Could not update playlist: " + type(exc).__name__}
    return {"ok": True, "playlist": target, "added": len(additions),
            "total_tracks": len(parsed["entries"]) + len(additions),
            "note": "Appended local tracks after approval. Streaming-service account playlists are not modified."}


def _playlist_files() -> tuple[str | None, list[str]]:
    shared = os.path.realpath(phone.SHARED)
    folder = os.path.join(shared, "Music", PLAYLIST_DIRNAME)
    if not os.path.isdir(folder) or os.path.islink(folder):
        return folder, []
    paths = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if (entry.name.lower().endswith(".m3u8") and entry.is_file(follow_symlinks=False)
                        and not entry.is_symlink()):
                    paths.append(entry.path)
    except OSError:
        return folder, []
    return folder, sorted(paths, key=lambda p: os.path.basename(p).casefold())[:200]


def _read_playlist(path: str, shared: str) -> dict:
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return {"ok": False, "error": "Playlist is not a regular file."}
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return {"ok": False, "error": "Playlist exceeds the 2 MiB read limit."}
        entries = []
        pending_title = ""
        with open(path, "r", encoding="utf-8-sig") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("#EXTINF:"):
                    pending_title = line.split(",", 1)[-1][:220]
                    continue
                if line.startswith("#"):
                    continue
                candidate = os.path.realpath(line if os.path.isabs(line)
                                             else os.path.join(os.path.dirname(path), line))
                try:
                    if os.path.commonpath((shared, candidate)) != shared:
                        continue
                except ValueError:
                    continue
                entries.append({"title": pending_title or os.path.basename(candidate),
                                "path": candidate,
                                "available": os.path.isfile(candidate)})
                pending_title = ""
                if len(entries) >= 1000:
                    break
        return {"ok": True, "entries": entries, "count": len(entries)}
    except (OSError, UnicodeError) as exc:
        return {"ok": False, "error": "Could not read playlist: " + type(exc).__name__}


def list_music_playlists(_args: dict | None = None) -> dict:
    """List local AllanVA M3U8 playlists without modifying them."""
    shared = os.path.realpath(phone.SHARED)
    folder, paths = _playlist_files()
    playlists = []
    for path in paths:
        parsed = _read_playlist(path, shared)
        if parsed.get("ok"):
            playlists.append({"name": os.path.basename(path)[:-5],
                              "path": path, "tracks": parsed["count"],
                              "missing_tracks": sum(not x["available"] for x in parsed["entries"])})
    return {"ok": True, "folder": folder, "count": len(playlists),
            "playlists": playlists,
            "note": "Only M3U8 files in Music/AllanVA Playlists are listed."}


def search_music_playlists(args: dict) -> dict:
    query = str(args.get("query") or "").strip()[:120]
    if not query:
        return {"ok": False, "error": "Enter a track title, artist, or playlist name to search."}
    needle = query.casefold()
    shared = os.path.realpath(phone.SHARED)
    folder, paths = _playlist_files()
    matches = []
    for path in paths:
        parsed = _read_playlist(path, shared)
        if not parsed.get("ok"):
            continue
        playlist_name = os.path.basename(path)[:-5]
        for entry in parsed["entries"]:
            if needle in playlist_name.casefold() or needle in entry["title"].casefold() or needle in os.path.basename(entry["path"]).casefold():
                matches.append({"playlist": playlist_name, **entry})
                if len(matches) >= 100:
                    break
        if len(matches) >= 100:
            break
    return {"ok": True, "query": query, "folder": folder,
            "found": len(matches), "results": matches,
            "note": "Search is limited to local M3U8 playlists created or stored in AllanVA Playlists."}


SCHEMAS = [
    {"type": "function", "function": {
        "name": "add_music_to_playlist",
        "description": "Append matching local audio tracks to an existing local M3U8 playlist after interactive approval. Preserves existing entries and avoids duplicate paths; does not edit streaming accounts.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "query": {"type": "string"},
            "field": {"type": "string", "enum": ["all", "title", "artist", "album", "genre"]}},
            "required": ["name", "query"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "list_music_playlists",
        "description": "List local M3U8 playlists in Music/AllanVA Playlists and report track counts. Read-only.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_music_playlists",
        "description": "Search track titles and playlist names in local M3U8 playlists. Does not access streaming accounts. Read-only.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "search_music",
        "description": "Search local audio files in shared phone storage by title, artist, album, genre, or any metadata. Does not access streaming app accounts or private data.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "field": {"type": "string", "enum": ["all", "title", "artist", "album", "genre"]}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "create_music_playlist",
        "description": "Create a local M3U8 playlist from matching audio files in shared phone storage. Requires interactive approval and never overwrites an existing playlist.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "field": {"type": "string", "enum": ["all", "title", "artist", "album", "genre"]},
            "name": {"type": "string"}},
            "required": ["query", "name"]}}},
]

TOOLS = {"search_music": search_music,
         "create_music_playlist": create_music_playlist,
         "list_music_playlists": list_music_playlists,
         "search_music_playlists": search_music_playlists,
         "add_music_to_playlist": add_music_to_playlist}
