"""Coffre chiffré pour les secrets locaux (cookies Bandcamp). Cf. spec §17."""
import json
import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
SECRETS_DIR = BACKEND_DIR / "secrets"
KEY_PATH = SECRETS_DIR / "fernet.key"

def _fernet():
    from cryptography.fernet import Fernet
    SECRETS_DIR.mkdir(exist_ok=True)
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
        os.chmod(KEY_PATH, 0o600)
    return Fernet(KEY_PATH.read_bytes())

def save_json(name: str, obj) -> Path:
    SECRETS_DIR.mkdir(exist_ok=True)
    p = SECRETS_DIR / name
    p.write_bytes(_fernet().encrypt(json.dumps(obj).encode()))
    os.chmod(p, 0o600)
    return p

def load_json(name: str):
    p = SECRETS_DIR / name
    if not p.exists():
        return None
    return json.loads(_fernet().decrypt(p.read_bytes()).decode())
