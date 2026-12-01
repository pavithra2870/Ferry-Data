"""Approval tokens. The harness signs one only after a person approves; the target checks it.

The model never sees the secret, so it cannot approve its own work.
"""
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from .config import var_dir


def secret() -> bytes:
    if env := os.environ.get("FERRY_SECRET"):
        return env.encode()
    path: Path = var_dir() / "secret"
    try:
        with open(path, "x", encoding="ascii") as fh:
            fh.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text(encoding="ascii").strip().encode()


def sign(*parts: str) -> str:
    return hmac.new(secret(), "\x1f".join(parts).encode(), hashlib.sha256).hexdigest()


def check(token: str, *parts: str) -> bool:
    return hmac.compare_digest(token, sign(*parts))
