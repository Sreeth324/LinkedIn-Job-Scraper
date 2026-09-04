"""
auth/credentials.py
Handles local encrypted storage of LinkedIn credentials using Fernet symmetric encryption.
The key is generated once and stored in auth/secret.key.
Credentials are never transmitted anywhere outside the local machine.
"""

import os
import json
import base64
from cryptography.fernet import Fernet
import config


def _load_or_create_key() -> bytes:
    """Load existing key or generate a new one."""
    if os.path.exists(config.KEY_PATH):
        with open(config.KEY_PATH, "rb") as f:
            return f.read()
    key = Fernet.generate_key()
    with open(config.KEY_PATH, "wb") as f:
        f.write(key)
    return key


def _get_fernet() -> Fernet:
    return Fernet(_load_or_create_key())


def save_credentials(email: str, password: str) -> None:
    """Encrypt and save LinkedIn credentials to disk."""
    fernet = _get_fernet()
    payload = json.dumps({"email": email, "password": password}).encode()
    token = fernet.encrypt(payload)
    with open(config.CRED_PATH, "wb") as f:
        f.write(token)


def load_credentials() -> dict | None:
    """Load and decrypt LinkedIn credentials. Returns None if not found."""
    if not os.path.exists(config.CRED_PATH):
        return None
    fernet = _get_fernet()
    with open(config.CRED_PATH, "rb") as f:
        token = f.read()
    try:
        payload = fernet.decrypt(token)
        return json.loads(payload.decode())
    except Exception:
        return None


def credentials_exist() -> bool:
    """Check if saved credentials exist."""
    return os.path.exists(config.CRED_PATH) and os.path.exists(config.KEY_PATH)


def delete_credentials() -> None:
    """Remove saved credentials and key from disk."""
    for path in [config.CRED_PATH, config.KEY_PATH]:
        if os.path.exists(path):
            os.remove(path)
