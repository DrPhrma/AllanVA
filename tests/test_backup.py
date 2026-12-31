import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus.backup import BackupError, create_backup, restore_backup, _read_archive


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.roots = {"allanva": self.base / "allanva", "nexus": self.base / "nexus"}
        self.roots["allanva"].mkdir()
        self.roots["nexus"].mkdir()
        (self.roots["allanva"] / "vault.bin").write_bytes(b"encrypted vault bytes")
        (self.roots["nexus"] / "history.sqlite3").write_bytes(b"local history")
        self.backup = self.base / "state.avb"

    def tearDown(self):
        self.tmp.cleanup()

    def test_encrypted_backup_round_trip_restores_files(self):
        created = create_backup(self.backup, self.roots, "a-long-test-password")
        self.assertTrue(created["encrypted"])
        raw = self.backup.read_bytes()
        self.assertNotIn(b"encrypted vault bytes", raw)
        (self.roots["allanva"] / "vault.bin").write_bytes(b"changed")
        restored = restore_backup(self.backup, self.roots, "a-long-test-password")
        self.assertEqual(restored["files_restored"], 2)
        self.assertEqual((self.roots["allanva"] / "vault.bin").read_bytes(), b"encrypted vault bytes")
        self.assertEqual((self.roots["nexus"] / "history.sqlite3").read_bytes(), b"local history")

    def test_wrong_password_changes_nothing(self):
        create_backup(self.backup, self.roots, "a-long-test-password")
        original = (self.roots["allanva"] / "vault.bin").read_bytes()
        with self.assertRaises(BackupError):
            restore_backup(self.backup, self.roots, "wrong-password")
        self.assertEqual((self.roots["allanva"] / "vault.bin").read_bytes(), original)

    def test_backup_excludes_symlinks_and_sqlite_wal_files(self):
        (self.roots["allanva"] / "state.sqlite3-wal").write_bytes(b"wal")
        outside = self.base / "outside.txt"
        outside.write_text("outside")
        (self.roots["allanva"] / "linked.txt").symlink_to(outside)
        create_backup(self.backup, self.roots, "a-long-test-password")
        plain = __import__("nexus.backup", fromlist=["_decode_backup"])._decode_backup(
            self.backup, "a-long-test-password")
        files, _ = _read_archive(plain)
        self.assertNotIn("allanva/linked.txt", files)
        self.assertNotIn("allanva/state.sqlite3-wal", files)

    def test_short_password_is_rejected(self):
        with self.assertRaises(BackupError):
            create_backup(self.backup, self.roots, "short")

    def test_restore_rejects_path_traversal(self):
        import io
        import zipfile
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("../escape.txt", b"bad")
        with self.assertRaises(BackupError):
            _read_archive(data.getvalue())


    def test_sqlite_backup_snapshot_includes_committed_wal_data(self):
        import sqlite3
        from nexus.backup import _decode_backup
        db_path = self.roots["nexus"] / "live.sqlite3"
        connection = sqlite3.connect(db_path)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("CREATE TABLE records (value TEXT)")
            connection.execute("INSERT INTO records VALUES ('committed-in-wal')")
            connection.commit()
            self.assertTrue(Path(str(db_path) + "-wal").exists())
            create_backup(self.backup, self.roots, "a-long-test-password")
            plain = _decode_backup(self.backup, "a-long-test-password")
            files, _ = _read_archive(plain)
            with tempfile.NamedTemporaryFile(suffix=".sqlite3") as snapshot:
                snapshot.write(files["nexus/live.sqlite3"])
                snapshot.flush()
                copy = sqlite3.connect(snapshot.name)
                try:
                    value = copy.execute("SELECT value FROM records").fetchone()[0]
                finally:
                    copy.close()
            self.assertEqual(value, "committed-in-wal")
        finally:
            connection.close()


    def test_restore_rejects_oversized_backup_input_before_reading(self):
        from nexus import backup as backup_module
        self.backup.write_bytes(b"x" * 20)
        with patch.object(backup_module, "MAX_BACKUP_BYTES", 10):
            with self.assertRaisesRegex(BackupError, "192 MiB"):
                restore_backup(self.backup, self.roots, "a-long-test-password")

    def test_restore_refuses_existing_file_too_large_for_rollback(self):
        create_backup(self.backup, self.roots, "a-long-test-password")
        target = self.roots["allanva"] / "vault.bin"
        with target.open("wb") as handle:
            handle.truncate(32 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(BackupError, "rollback size limit"):
            restore_backup(self.backup, self.roots, "a-long-test-password")


if __name__ == "__main__":
    unittest.main()
