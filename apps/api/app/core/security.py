"""Password hashing and opaque token helpers.

Passwords: Argon2id (memory-hard; resistant to GPU cracking). Parameters follow the
argon2-cffi defaults (RFC 9106 "low memory" profile). `needs_rehash` lets us transparently
upgrade hashes when parameters change.

Session/CSRF tokens: 256-bit random values. Only a SHA-256 hash is stored in the DB, so a
database leak does not leak usable session tokens (same idea as storing password hashes).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()  # argon2id by default

# Pre-computed hash used to equalise timing when the email does not exist,
# so response time does not reveal whether an account is registered.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalisation")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_match(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
