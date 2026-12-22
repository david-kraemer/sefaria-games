"""Immutable Pydantic request schemas for HTTP API endpoints."""

from typing import Any

import pydantic
from pydantic import BaseModel

__all__ = [
    "AuthCredentials",
    "SessionActionBody",
    "SessionCreateBody",
]


class AuthCredentials(BaseModel):
    """Username and password payload for registration and login."""

    model_config = pydantic.ConfigDict(frozen=True)

    username: str
    password: str


class SessionCreateBody(BaseModel):
    """Optional mode and seed parameters when starting a game session."""

    model_config = pydantic.ConfigDict(frozen=True)

    mode: str | None = None
    seed: str | None = None


class SessionActionBody(BaseModel):
    """Action name and game-specific JSON payload for a session turn."""

    model_config = pydantic.ConfigDict(frozen=True)

    action: str
    payload: dict[str, Any] = pydantic.Field(default_factory=dict)
