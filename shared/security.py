"""Password hashing helpers for TaskMate accounts."""

from __future__ import annotations

import hashlib
import hmac
import secrets


# PBKDF2 is available in Python's standard library. Increase the iteration
# count in a future security review if the deployment hardware permits it.
_ITERATIONS = 310_000
_HASH_NAME = "sha256"
_SALT_BYTES = 16


def hash_password(password: str) -> tuple[str, str]:
    """Return (salt_hex, password_hash_hex) for a non-empty password."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password must not be empty.")

    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        _HASH_NAME, password.encode("utf-8"), salt, _ITERATIONS
    )
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, expected_hash_hex: str) -> bool:
    """Check a password without storing or comparing plaintext passwords."""
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hash_hex)
    except (TypeError, ValueError):
        return False

    actual = hashlib.pbkdf2_hmac(
        _HASH_NAME, password.encode("utf-8"), salt, _ITERATIONS
    )
    return hmac.compare_digest(actual, expected)
