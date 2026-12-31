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


SCHEMAS = [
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
         "create_music_playlist": create_music_playlist}
