"""Argon2id password hashing and signed HttpOnly session token utilities."""

import dataclasses
import functools
import os
import secrets
from uuid import UUID

import argon2
import argon2.exceptions
import itsdangerous
from engine import GameError

__all__ = [
    "AuthConfig",
    "SESSION_COOKIE",
    "auth_config_create",
    "auth_password_hash",
    "auth_password_verify",
    "auth_token_sign",
    "auth_token_verify",
    "auth_validate_password",
    "auth_validate_username",
]

SESSION_COOKIE = "sefaria_games_session"
_TOKEN_SALT = "sefaria-games-session-v1"
_MIN_USERNAME_LEN = 2
_MAX_USERNAME_LEN = 32
_MIN_PASSWORD_LEN = 8
_MAX_PASSWORD_LEN = 128


@dataclasses.dataclass(frozen=True)
class AuthConfig:
    """Configuration for signed session cookies."""

    secret_key: str
    cookie_name: str = SESSION_COOKIE
    max_age_seconds: int = 86400 * 14
    cookie_secure: bool = False


def auth_config_create(
    *,
    secret_key: str | None = None,
    cookie_secure: bool = False,
    max_age_seconds: int = 86400 * 14,
) -> AuthConfig:
    """Build an AuthConfig from explicit secret, env var, or random per-process key."""
    resolved_secret = secret_key or os.environ.get("SEFARIA_GAMES_SECRET")
    if not resolved_secret:
        resolved_secret = secrets.token_urlsafe(32)
    return AuthConfig(
        secret_key=resolved_secret,
        cookie_secure=cookie_secure,
        max_age_seconds=max_age_seconds,
    )


def auth_validate_username(raw: str) -> str:
    """Normalize and validate a registration username."""
    username = raw.strip()
    if not (_MIN_USERNAME_LEN <= len(username) <= _MAX_USERNAME_LEN):
        raise GameError(
            f"Username must be between {_MIN_USERNAME_LEN} and {_MAX_USERNAME_LEN} characters.",
            status_code=422,
        )
    if any(ord(ch) < 32 for ch in username):
        raise GameError("Username contains invalid control characters.", status_code=422)
    return username


def auth_validate_password(password: str) -> str:
    """Validate password length bounds."""
    if not (_MIN_PASSWORD_LEN <= len(password) <= _MAX_PASSWORD_LEN):
        raise GameError(
            f"Password must be between {_MIN_PASSWORD_LEN} and {_MAX_PASSWORD_LEN} characters.",
            status_code=422,
        )
    return password


def auth_password_hash(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _hasher().hash(password)


def auth_password_verify(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return bool(_hasher().verify(password_hash, password))
    except (
        argon2.exceptions.VerifyMismatchError,
        argon2.exceptions.VerificationError,
        argon2.exceptions.InvalidHashError,
    ):
        return False


def auth_token_sign(config: AuthConfig, player_id: UUID) -> str:
    """Sign a player's permanent UUID into a timed session cookie token."""
    serializer = _serializer(config)
    return serializer.dumps({"pid": str(player_id)})


def auth_token_verify(config: AuthConfig, token: str) -> UUID | None:
    """Verify and decode a signed session cookie token, returning None if invalid/expired."""
    serializer = _serializer(config)
    try:
        payload = serializer.loads(token, max_age=config.max_age_seconds)
    except itsdangerous.BadSignature:
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("pid"), str):
        return None
    try:
        return UUID(payload["pid"])
    except ValueError:
        return None


@functools.cache
def _hasher() -> argon2.PasswordHasher:
    return argon2.PasswordHasher()


def _serializer(config: AuthConfig) -> itsdangerous.URLSafeTimedSerializer:
    return itsdangerous.URLSafeTimedSerializer(config.secret_key, salt=_TOKEN_SALT)
