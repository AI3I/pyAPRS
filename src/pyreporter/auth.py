"""Authentication helpers for pyReporter."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets

_ITERATIONS = 260_000
_HASH_ALG = "sha256"
_SALT_BYTES = 16
_KEY_BYTES = 32
_PREFIX = "pbkdf2"


def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(
        _HASH_ALG,
        password.encode("utf-8"),
        salt,
        _ITERATIONS,
        dklen=_KEY_BYTES,
    )
    return f"{_PREFIX}:{_ITERATIONS}:{salt.hex()}:{dk.hex()}"


def is_password_hash(value: str) -> bool:
    return value.startswith(f"{_PREFIX}:")


def verify_password(password: str, stored: str) -> bool:
    if not is_password_hash(stored):
        return False
    try:
        _, iters_str, salt_hex, dk_hex = stored.split(":", 3)
        iters = int(iters_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except (TypeError, ValueError):
        return False
    candidate = hashlib.pbkdf2_hmac(
        _HASH_ALG,
        password.encode("utf-8"),
        salt,
        iters,
        dklen=len(expected),
    )
    return hmac.compare_digest(candidate, expected)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def generate_admin_password() -> str:
    word_a = secrets.choice([
        "alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
        "golf", "hotel", "india", "juliet", "kilo", "lima",
    ])
    word_b = secrets.choice([
        "mike", "november", "oscar", "papa", "quebec", "romeo",
        "sierra", "tango", "uniform", "victor", "whiskey", "xray",
    ])
    digits = secrets.randbelow(9000) + 1000
    return f"{word_a}-{word_b}-{digits}"
