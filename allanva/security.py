"""Encrypted local credential vault. The vault passphrase is never persisted."""
from __future__ import annotations
import base64, json, os
from pathlib import Path
from getpass import getpass
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

APP_DIR = Path(os.environ.get("ALLANVA_HOME", Path.home() / ".allanva"))
VAULT = APP_DIR / "vault.bin"
SALT_FILE = APP_DIR / "vault.salt"

def _derive(passphrase: str, salt: bytes) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))

def load_vault(session: dict | None = None) -> dict:
    APP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(APP_DIR, 0o700)
    if not VAULT.exists():
        print("AllanVA needs a local vault passphrase. It encrypts your API keys on this device.")
        while True:
            p1 = getpass("Create vault passphrase (not your AI API key): ")
            p2 = getpass("Repeat passphrase: ")
            if len(p1) < 12:
                print("Use at least 12 characters.")
            elif p1 != p2:
                print("Passphrases did not match.")
            else:
                break
        if session is not None:
            session["passphrase"] = p1
        salt = os.urandom(16)
        SALT_FILE.write_bytes(salt)
        os.chmod(SALT_FILE, 0o600)
        VAULT.write_bytes(Fernet(_derive(p1, salt)).encrypt(b"{}"))
        os.chmod(VAULT, 0o600)
        return {}
    if not SALT_FILE.exists():
        raise RuntimeError("Vault salt is missing. Refusing to overwrite or reset encrypted credentials.")
    password = getpass("Vault passphrase: ")
    if session is not None:
        session["passphrase"] = password
    try:
        data = Fernet(_derive(password, SALT_FILE.read_bytes())).decrypt(VAULT.read_bytes())
        return json.loads(data.decode("utf-8"))
    except (InvalidToken, ValueError, json.JSONDecodeError):
        raise RuntimeError("Could not unlock vault. Check the passphrase. No files were changed.")

def save_vault(data: dict, passphrase: str | None = None) -> None:
    # The active session passphrase is intentionally not cached globally.
    if passphrase is None:
        passphrase = getpass("Vault passphrase to save changes: ")
    if not isinstance(data, dict):
        raise ValueError("Vault data must be an object.")
    if not SALT_FILE.exists() or not VAULT.exists():
        raise RuntimeError("Vault files are missing. Refusing to create or replace credentials.")
    salt = SALT_FILE.read_bytes()
    cipher = Fernet(_derive(passphrase, salt))
    # Verify the existing vault before replacing it. A typo must never lock
    # the user out by silently encrypting their data with a new passphrase.
    try:
        cipher.decrypt(VAULT.read_bytes())
    except InvalidToken as exc:
        raise RuntimeError("Incorrect vault passphrase. Existing credentials were not changed.") from exc
    encrypted = cipher.encrypt(json.dumps(data).encode("utf-8"))
    tmp = VAULT.with_suffix(".tmp")
    tmp.write_bytes(encrypted)
    os.chmod(tmp, 0o600)
    tmp.replace(VAULT)
    os.chmod(VAULT, 0o600)
