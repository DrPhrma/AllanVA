"""Encrypted, allow-listed backup and restore for AllanVA/NEXUS local state.

Run with AllanVA stopped so SQLite and session files are not changing:
    python -m nexus.backup create /path/to/allanva.avb
    python -m nexus.backup restore /path/to/allanva.avb

The backup password is independent of the vault password and is never saved.
"""
from __future__ import annotations

import argparse
import io
import os
import stat
import sqlite3
import tempfile
import zipfile
from getpass import getpass
from pathlib import Path, PurePosixPath

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
import base64

MAGIC = b"ALLANVA-BACKUP-1\n"
MAX_FILE = 32 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_BACKUP_BYTES = 192 * 1024 * 1024
MAX_ENTRIES = 10000
SKIP_SUFFIXES = (".sqlite3-wal", ".sqlite3-shm", ".tmp", ".lock")
SKIP_DIRS = {".cache", "__pycache__", "cache", "tmp", "temp"}


class BackupError(ValueError):
    """Raised when a backup cannot be safely created or restored."""


def _roots():
    home = Path.home()
    return {"allanva": home / ".allanva", "nexus": home / ".nexus"}


def _derive(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str) or len(password) < 12:
        raise BackupError("Backup password must be at least 12 characters.")
    kdf = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1)
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _safe_rel(name: str) -> PurePosixPath:
    rel = PurePosixPath(name)
    if rel.is_absolute() or len(rel.parts) < 2 or chr(92) in name or chr(0) in name or any(p in ("", ".", "..") for p in rel.parts):
        raise BackupError("Backup contains an unsafe path.")
    if rel.parts[0] not in ("allanva", "nexus"):
        raise BackupError("Backup contains a path outside the allowed data folders.")
    return rel


def _write_archive_file(archive, path: Path, rel: str) -> int:
    """Snapshot SQLite through its backup API so committed WAL pages are included."""
    with path.open("rb") as source_file:
        header = source_file.read(16)
    if header == b"SQLite format 3\x00":
        with tempfile.TemporaryDirectory(prefix="allanva-sqlite-backup-") as tmp:
            snapshot = Path(tmp) / "snapshot.sqlite3"
            source = sqlite3.connect(
                path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10
            )
            destination = sqlite3.connect(snapshot)
            try:
                source.backup(destination, pages=256, sleep=0.05)
                check = destination.execute("PRAGMA quick_check").fetchone()
                if not check or check[0] != "ok":
                    raise BackupError("SQLite integrity check failed for " + rel)
            except sqlite3.Error as exc:
                raise BackupError("Could not create a consistent SQLite snapshot for " + rel) from exc
            finally:
                destination.close()
                source.close()
            size = snapshot.stat().st_size
            if size > MAX_FILE:
                raise BackupError("Backup size limit exceeded for " + rel)
            archive.write(snapshot, rel)
            return size
    size = path.stat().st_size
    archive.write(path, rel)
    return size


def _collect(roots):
    payload = io.BytesIO()
    total = 0
    count = 0
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for label in ("allanva", "nexus"):
            root = Path(roots[label]).expanduser()
            if not root.exists():
                continue
            if root.is_symlink() or not root.is_dir():
                raise BackupError("Refusing to back up a non-directory or symlink: " + label)
            for current, dirs, files in os.walk(root, followlinks=False):
                current_path = Path(current)
                dirs[:] = sorted(
                    d for d in dirs
                    if d not in SKIP_DIRS and not (current_path / d).is_symlink()
                )
                for filename in sorted(files):
                    path = current_path / filename
                    if path.is_symlink() or not path.is_file():
                        continue
                    if filename.endswith(SKIP_SUFFIXES):
                        continue
                    rel = label + "/" + path.relative_to(root).as_posix()
                    _safe_rel(rel)
                    size = path.stat().st_size
                    if size > MAX_FILE or total + size > MAX_TOTAL:
                        raise BackupError("Backup size limit exceeded; no backup was written.")
                    written_size = _write_archive_file(archive, path, rel)
                    if written_size > MAX_FILE or total + written_size > MAX_TOTAL:
                        raise BackupError("Backup size limit exceeded; no backup was written.")
                    total += written_size
                    count += 1
                    if count > MAX_ENTRIES:
                        raise BackupError("Backup contains too many files.")
    if count == 0:
        raise BackupError("No local AllanVA/NEXUS files were found to back up.")
    return payload.getvalue(), count, total


def create_backup(output, roots=None, passphrase=None):
    roots = roots or _roots()
    if passphrase is None:
        password = getpass("New backup password (12+ characters): ")
        confirm = getpass("Repeat backup password: ")
        if password != confirm:
            raise BackupError("Backup passwords did not match. No backup was written.")
    else:
        password = passphrase
    salt = os.urandom(16)
    plain, count, total = _collect(roots)
    token = Fernet(_derive(password, salt)).encrypt(plain)
    data = MAGIC + salt + token
    target = Path(output).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise BackupError("Refusing to overwrite an existing backup file.")
    fd, temporary = tempfile.mkstemp(prefix=".allanva-backup-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return {"ok": True, "path": str(target), "files": count, "bytes": total,
            "encrypted": True, "note": "Store the backup password separately. AllanVA was not modified."}


def _decode_backup(path, passphrase):
    backup = Path(path).expanduser()
    if backup.is_symlink() or not backup.is_file():
        raise BackupError("Backup path must be a regular, non-symlink file.")
    if backup.stat().st_size > MAX_BACKUP_BYTES:
        raise BackupError("Encrypted backup exceeds the 192 MiB input limit.")
    data = backup.read_bytes()
    if not data.startswith(MAGIC) or len(data) <= len(MAGIC) + 16:
        raise BackupError("This is not a supported AllanVA encrypted backup.")
    salt = data[len(MAGIC):len(MAGIC) + 16]
    try:
        return Fernet(_derive(passphrase, salt)).decrypt(data[len(MAGIC) + 16:])
    except (InvalidToken, ValueError) as exc:
        raise BackupError("Incorrect backup password or damaged backup. No files were changed.") from exc


def _read_archive(plain):
    files = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(plain), "r") as archive:
            infos = archive.infolist()
            if not infos or len(infos) > MAX_ENTRIES:
                raise BackupError("Backup entry count is invalid.")
            for info in infos:
                rel = _safe_rel(info.filename)
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode) or info.is_dir():
                    raise BackupError("Backup contains a link or unexpected directory entry.")
                if rel.as_posix() in files:
                    raise BackupError("Backup contains duplicate paths.")
                if info.file_size > MAX_FILE or total + info.file_size > MAX_TOTAL:
                    raise BackupError("Backup exceeds the restore size limit.")
                if info.file_size and info.compress_size == 0:
                    raise BackupError("Backup contains an invalid compressed entry.")
                if info.compress_size and info.file_size / info.compress_size > 200:
                    raise BackupError("Backup compression ratio is unsafe.")
                content = archive.read(info)
                if len(content) != info.file_size:
                    raise BackupError("Backup entry size mismatch.")
                files[rel.as_posix()] = content
                total += len(content)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise BackupError("Backup archive is damaged. No files were changed.") from exc
    if not files:
        raise BackupError("Backup contains no files.")
    return files, total


def restore_backup(backup_path, roots=None, passphrase=None):
    roots = roots or _roots()
    password = passphrase if passphrase is not None else getpass("Backup password: ")
    plain = _decode_backup(backup_path, password)
    files, total = _read_archive(plain)

    # Validate every destination before writing anything.
    destinations = []
    rollback_total = 0
    for rel, content in files.items():
        parts = PurePosixPath(rel).parts
        root = Path(roots[parts[0]]).expanduser()
        if root.is_symlink():
            raise BackupError("Refusing to restore through a symlinked data directory.")
        target = root.joinpath(*parts[1:])
        parent = target.parent
        probe = parent
        while probe != root and root in probe.parents:
            if probe.exists() and probe.is_symlink():
                raise BackupError("Refusing to restore through a symlinked directory.")
            probe = probe.parent
        if target.exists() and (target.is_symlink() or not target.is_file()):
            raise BackupError("Refusing to overwrite a non-regular destination.")
        if target.exists():
            old_size = target.stat().st_size
            if old_size > MAX_FILE or rollback_total + old_size > MAX_TOTAL:
                raise BackupError("Existing destination data exceeds the safe rollback size limit.")
            rollback_total += old_size
        destinations.append((root, target, content))

    old = {}
    written = []
    try:
        for root, target, content in destinations:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if target.exists():
                old[target] = target.read_bytes()
            else:
                old[target] = None
            fd, temporary = tempfile.mkstemp(prefix=".allanva-restore-", dir=str(target.parent))
            try:
                with os.fdopen(fd, "wb") as handle:
                    os.fchmod(handle.fileno(), 0o600)
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
                os.chmod(target, 0o600)
                written.append(target)
            except Exception:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                raise
    except Exception:
        for target in reversed(written):
            previous = old[target]
            try:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    fd, temporary = tempfile.mkstemp(prefix=".allanva-rollback-", dir=str(target.parent))
                    with os.fdopen(fd, "wb") as handle:
                        os.fchmod(handle.fileno(), 0o600)
                        handle.write(previous)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary, target)
                    os.chmod(target, 0o600)
            except OSError:
                pass
        raise
    return {"ok": True, "files_restored": len(written), "bytes": total,
            "note": "Existing files not present in the backup were left untouched. Restart AllanVA to load restored state."}


def main():
    parser = argparse.ArgumentParser(prog="python -m nexus.backup")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create", help="create an encrypted local backup")
    create.add_argument("output")
    restore = sub.add_parser("restore", help="restore an encrypted local backup")
    restore.add_argument("backup")
    args = parser.parse_args()
    try:
        result = (create_backup(args.output) if args.action == "create"
                  else restore_backup(args.backup))
        print(result)
    except (BackupError, OSError) as exc:
        parser.exit(1, "Backup failed: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
