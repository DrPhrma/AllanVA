import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

from allanva import security


class VaultPassphraseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.salt_path = root / "vault.salt"
        self.vault_path = root / "vault.bin"
        self.salt = os.urandom(16)
        self.salt_path.write_bytes(self.salt)
        self.vault_path.write_bytes(
            Fernet(security._derive("correct horse battery", self.salt)).encrypt(
                b'{"existing":"value"}'
            )
        )
        self.patches = [
            patch.object(security, "SALT_FILE", self.salt_path),
            patch.object(security, "VAULT", self.vault_path),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_wrong_passphrase_does_not_replace_existing_vault(self):
        with self.assertRaisesRegex(RuntimeError, "Incorrect vault passphrase"):
            security.save_vault({"replacement": "data"}, "wrong passphrase")
        stored = Fernet(security._derive("correct horse battery", self.salt)).decrypt(
            self.vault_path.read_bytes()
        )
        self.assertEqual(json.loads(stored), {"existing": "value"})

    def test_correct_passphrase_updates_vault(self):
        security.save_vault({"updated": "value"}, "correct horse battery")
        stored = Fernet(security._derive("correct horse battery", self.salt)).decrypt(
            self.vault_path.read_bytes()
        )
        self.assertEqual(json.loads(stored), {"updated": "value"})



    def test_load_vault_returns_unlock_password_only_in_session_memory(self):
        session = {}
        with patch("allanva.security.getpass", return_value="correct horse battery"):
            data = security.load_vault(session)
        self.assertEqual(data, {"existing": "value"})
        self.assertEqual(session.get("passphrase"), "correct horse battery")

if __name__ == "__main__":
    unittest.main()
