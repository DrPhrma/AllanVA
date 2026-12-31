"""Safe, resumable document downloads into user-visible Termux storage.

Only common document formats are accepted. Executables, APKs, archives and
media downloads are intentionally excluded. Every redirect is revalidated.
"""
from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import shutil
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests

from nexus import crawler, phone, webfiles

MAX_BYTES = 80 * 1024 * 1024
CHUNK = 64 * 1024
MIME_EXT = {
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/csv": ".csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
    "application/vnd.oasis.opendocument.presentation": ".odp",
}
ALLOWED_EXT = set(MIME_EXT.values())


class DownloadError(ValueError):
    pass


def _folder(raw: str | None) -> Path:
    roots = [Path(phone.SHARED).expanduser(), Path(crawler.BASE).expanduser()]
    if raw and str(raw).strip():
        target = Path(str(raw)).expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
    else:
        shared = Path(phone.SHARED).expanduser()
        target = shared / "Download" / "AllanVA" if shared.exists() else Path(crawler.BASE) / "AllanVA"
    raw_target = Path(os.path.abspath(str(target)))
    allowed = False
    for root in roots:
        raw_root = Path(os.path.abspath(str(root)))
        root_real = root.resolve()
        candidates = (raw_root, root_real)
        for candidate in candidates:
            try:
                relative = raw_target.relative_to(candidate)
            except ValueError:
                continue
            probe = candidate
            for part in relative.parts:
                probe = probe / part
                if probe.exists() and probe.is_symlink():
                    raise DownloadError("Download folder cannot traverse a symbolic link.")
            allowed = True
            break
        if allowed:
            break
    if not allowed:
        raise DownloadError("Download folder must be inside shared phone storage or the NEXUS downloads folder.")
    resolved = raw_target.resolve()
    resolved.mkdir(mode=0o700, parents=True, exist_ok=True)
    return resolved


def _filename(response, final_url: str, requested: str = "") -> str:
    name = str(requested or "").strip()
    if not name:
        header = response.headers.get("content-disposition", "")
        match = re.search(r"filename\*=(?:UTF-8'')?([^;]+)|filename=\"?([^\";]+)", header, re.I)
        if match:
            name = (match.group(1) or match.group(2) or "").strip().strip('"')
        if not name:
            name = Path(urlparse(final_url).path).name
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip(" .")
    if not name:
        raise DownloadError("Could not determine a safe document filename.")
    ext = Path(name).suffix.lower()
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    mime_ext = MIME_EXT.get(content_type)
    if not ext and mime_ext:
        name += mime_ext
        ext = mime_ext
    if ext not in ALLOWED_EXT:
        raise DownloadError("Only PDF, text, CSV, DOCX, XLSX, PPTX, ODT, ODS and ODP files can be downloaded.")
    if mime_ext and ext != mime_ext:
        raise DownloadError("The filename extension does not match the server's document content type.")
    if content_type and content_type not in MIME_EXT and content_type != "application/octet-stream":
        raise DownloadError("The server did not return a supported document content type.")
    return name[:160]


def _get(url: str, headers: dict):
    current = url
    for _ in range(6):
        if urlparse(current).scheme != "https":
            raise DownloadError("Every download redirect must remain HTTPS.")
        error = webfiles._public(current)
        if error:
            raise DownloadError(error)
        try:
            response = requests.get(
                current, headers={"User-Agent": webfiles.UA, **headers},
                stream=True, timeout=(10, 40), allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise DownloadError("Download request failed: " + type(exc).__name__) from exc
        if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
            next_url = urljoin(current, response.headers["Location"])
            response.close()
            current = next_url
            continue
        return response, current
    raise DownloadError("Too many redirects.")


def _safe_state(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _validate_document(path: Path, extension: str) -> None:
    """Check file signatures/containers, not just a server-supplied MIME header."""
    if extension == ".pdf":
        with path.open("rb") as handle:
            if not handle.read(8).startswith(b"%PDF-"):
                raise DownloadError("The downloaded file does not have a valid PDF signature.")
        return
    office = {
        ".docx": ("word/document.xml", None),
        ".xlsx": ("xl/workbook.xml", None),
        ".pptx": ("ppt/presentation.xml", None),
        ".odt": ("content.xml", "application/vnd.oasis.opendocument.text"),
        ".ods": ("content.xml", "application/vnd.oasis.opendocument.spreadsheet"),
        ".odp": ("content.xml", "application/vnd.oasis.opendocument.presentation"),
    }
    if extension in office:
        required, mimetype = office[extension]
        try:
            with zipfile.ZipFile(path, "r") as archive:
                infos = archive.infolist()
                if not infos or len(infos) > 10000:
                    raise DownloadError("Office document archive has an invalid entry count.")
                total = 0
                for info in infos:
                    total += info.file_size
                    if info.file_size > 50 * 1024 * 1024 or total > 100 * 1024 * 1024:
                        raise DownloadError("Office document archive exceeds safe expansion limits.")
                    if info.file_size and not info.compress_size:
                        raise DownloadError("Office document archive has an invalid compressed entry.")
                    if info.compress_size and info.file_size / info.compress_size > 200:
                        raise DownloadError("Office document archive compression ratio is unsafe.")
                names = {info.filename for info in infos}
                if required not in names:
                    raise DownloadError("Downloaded ZIP does not contain the expected office document content.")
                if extension in {".docx", ".xlsx", ".pptx"} and "[Content_Types].xml" not in names:
                    raise DownloadError("Downloaded ZIP is missing the OOXML content type manifest.")
                if mimetype:
                    info = archive.getinfo("mimetype") if "mimetype" in names else None
                    if not info or info.file_size > 256 or archive.read(info).decode("ascii", "replace") != mimetype:
                        raise DownloadError("OpenDocument file has an invalid mimetype declaration.")
        except (zipfile.BadZipFile, OSError, KeyError, RuntimeError, EOFError, zlib.error) as exc:
            raise DownloadError("Downloaded file is not a valid office document container.") from exc
        return
    if extension not in {".txt", ".md", ".csv"}:
        raise DownloadError("Unsupported document extension.")
    with path.open("rb") as handle:
        prefix = handle.read(4)
        if prefix.startswith(codecs.BOM_UTF8):
            encoding = "utf-8-sig"
        elif prefix.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            encoding = "utf-16"
        else:
            encoding = "utf-8"
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
        try:
            decoder.decode(prefix)
        except UnicodeDecodeError as exc:
            raise DownloadError("Downloaded text document is not valid UTF-8/UTF-16 text.") from exc
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            try:
                decoder.decode(chunk)
            except UnicodeDecodeError as exc:
                raise DownloadError("Downloaded text document is not valid UTF-8/UTF-16 text.") from exc
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            raise DownloadError("Downloaded text document has an incomplete character sequence.") from exc


def _commit_part(part: Path, target: Path, overwrite: bool) -> None:
    if overwrite:
        os.replace(part, target)
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(target, flags, 0o600)
    except FileExistsError as exc:
        raise DownloadError("Destination already exists. Set overwrite=true to replace it.") from exc
    try:
        with os.fdopen(fd, "wb") as output, part.open("rb") as source:
            shutil.copyfileobj(source, output, CHUNK)
            output.flush()
            os.fsync(output.fileno())
    except Exception:
        target.unlink(missing_ok=True)
        raise
    part.unlink(missing_ok=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_file(args: dict) -> dict:
    url = str(args.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return {"ok": False, "error": "Download URL must be a public HTTPS URL without embedded credentials."}
    try:
        folder = _folder(args.get("folder"))
        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        part = folder / (".allanva-" + url_hash[:24] + ".part")
        state_path = folder / (".allanva-" + url_hash[:24] + ".json")
        if part.is_symlink() or state_path.is_symlink():
            raise DownloadError("Refusing to follow a symlinked partial download.")
        state = _safe_state(state_path) if args.get("resume", True) else {}
        offset = part.stat().st_size if part.exists() and args.get("resume", True) else 0
        if state.get("url_hash") != url_hash:
            offset, state = 0, {}
        requested_name = str(args.get("filename") or state.get("filename") or "")
        headers = {}
        if offset:
            validator = state.get("etag") or state.get("last_modified")
            if validator:
                headers["Range"] = "bytes=%d-" % offset
                headers["If-Range"] = validator
            else:
                offset, state = 0, {}
        response, final_url = _get(url, headers)
        try:
            if response.status_code == 416:
                expected = state.get("expected_length")
                if expected and offset == int(expected):
                    name = _filename(response, final_url, requested_name or state.get("filename", ""))
                    target = folder / name
                    try:
                        _validate_document(part, Path(name).suffix.lower())
                    except DownloadError:
                        part.unlink(missing_ok=True)
                        state_path.unlink(missing_ok=True)
                        raise
                    _commit_part(part, target, bool(args.get("overwrite", False)))
                    state_path.unlink(missing_ok=True)
                    return {"ok": True, "saved_to": str(target), "bytes": offset,
                            "sha256": _sha256(target), "resumed": True,
                            "note": "The server confirmed the partial file was already complete."}
                raise DownloadError("The server rejected the resume range. The partial file was preserved.")
            if response.status_code not in (200, 206):
                raise DownloadError("Server returned HTTP %d." % response.status_code)
            name = _filename(response, final_url, requested_name)
            target = folder / name
            if target.exists() and not args.get("overwrite", False):
                raise DownloadError("Destination already exists. Set overwrite=true to replace it.")
            content_range = response.headers.get("content-range", "")
            if response.status_code == 206:
                match = re.match(r"bytes (\d+)-(\d+)/(\d+|\*)$", content_range)
                if not match or int(match.group(1)) != offset:
                    raise DownloadError("Server returned an invalid resume Content-Range.")
                old_validator = state.get("etag") or state.get("last_modified")
                new_validator = response.headers.get("etag") or response.headers.get("last-modified")
                if old_validator and new_validator != old_validator:
                    raise DownloadError("The remote document changed since the partial download. The partial file was preserved.")
                expected = int(match.group(3)) if match.group(3).isdigit() else None
                previous_expected = state.get("expected_length")
                if expected is not None and previous_expected and expected != int(previous_expected):
                    raise DownloadError("The remote document size changed during resume.")
                append = True
            else:
                offset = 0
                length = response.headers.get("content-length", "")
                expected = int(length) if length.isdigit() else None
                append = False
            if expected is not None and expected > MAX_BYTES:
                raise DownloadError("Document exceeds the 80 MiB download limit.")
            if offset > MAX_BYTES:
                raise DownloadError("Partial download already exceeds the 80 MiB limit.")
            metadata = {
                "url_hash": url_hash, "filename": name,
                "etag": response.headers.get("etag") or state.get("etag", ""),
                "last_modified": response.headers.get("last-modified") or state.get("last_modified", ""),
                "expected_length": expected,
                "content_type": response.headers.get("content-type", ""),
            }
            temp_state = state_path.with_suffix(".tmp")
            if temp_state.is_symlink():
                raise DownloadError("Refusing to write through a symlinked download state file.")
            temp_state.write_text(json.dumps(metadata), encoding="utf-8")
            os.chmod(temp_state, 0o600)
            os.replace(temp_state, state_path)
            os.chmod(state_path, 0o600)
            mode = "ab" if append else "wb"
            downloaded = offset
            with part.open(mode) as handle:
                os.chmod(part, 0o600)
                for chunk in response.iter_content(CHUNK):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > MAX_BYTES or (expected is not None and downloaded > expected):
                        part.unlink(missing_ok=True)
                        state_path.unlink(missing_ok=True)
                        raise DownloadError("Downloaded data exceeded the validated size limit.")
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            if expected is not None and downloaded != expected:
                return {"ok": False, "resumable": True, "downloaded_bytes": downloaded,
                        "expected_bytes": expected, "partial_file": str(part),
                        "error": "Download ended early. Run the same download again to resume."}
            try:
                _validate_document(part, Path(name).suffix.lower())
            except DownloadError:
                part.unlink(missing_ok=True)
                state_path.unlink(missing_ok=True)
                raise
            _commit_part(part, target, bool(args.get("overwrite", False)))
            state_path.unlink(missing_ok=True)
            return {"ok": True, "saved_to": str(target), "bytes": downloaded,
                    "sha256": _sha256(target), "resumed": bool(append),
                    "content_type": metadata["content_type"].split(";", 1)[0]}
        finally:
            response.close()
    except requests.RequestException as exc:
        return {"ok": False, "resumable": bool(locals().get("part") and part.exists()),
                "partial_file": str(part) if locals().get("part") and part.exists() else None,
                "error": "Network interrupted: " + type(exc).__name__}
    except (DownloadError, OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)[:300]}


SCHEMAS = [{
    "type": "function",
    "function": {
        "name": "download_file",
        "description": "Download a public HTTPS document into shared phone storage. Supports PDF, TXT, Markdown, CSV, DOCX, XLSX, PPTX, ODT, ODS and ODP only. Resumes partial downloads where the server supports HTTP Range. Executables, APKs, archives and media are blocked. Requires approval.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "folder": {"type": "string"},
                "filename": {"type": "string"},
                "resume": {"type": "boolean"},
                "overwrite": {"type": "boolean"},
            },
            "required": ["url"],
        },
    },
}]
TOOLS = {"download_file": download_file}
