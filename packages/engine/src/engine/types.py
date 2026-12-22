"""Core immutable domain records and error types for the game engine."""

import dataclasses
from typing import Any
from uuid import UUID

__all__ = [
    "ActionResult",
    "GameError",
    "GameManifest",
    "GameOutcome",
    "PlayerExistsError",
    "PlayerRecord",
    "StoredResult",
    "manifest_to_dict",
]


class GameError(Exception):
    """Domain or validation error raised by engine or game plugin logic."""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class PlayerExistsError(GameError):
    """Raised when registering a username that already exists (case-insensitively)."""

    def __init__(self, username: str) -> None:
        super().__init__(f"Username {username!r} is already taken.", status_code=409)


@dataclasses.dataclass(frozen=True)
class GameManifest:
    """Static metadata describing a registered game plugin."""

    id: str
    title: str
    description: str
    modes: tuple[str, ...]
    languages: tuple[str, ...]
    supports_daily: bool = False
    min_players: int = 1
    max_players: int = 1


@dataclasses.dataclass(frozen=True)
class GameOutcome:
    """Final per-player result persisted when a game session finishes."""

    player_id: UUID
    won: bool
    score: float
    turns: int
    details: dict[str, Any]


@dataclasses.dataclass(frozen=True)
class ActionResult:
    """Result returned by a game state transition."""

    finished: bool
    events: tuple[dict[str, Any], ...] = ()
    outcomes: tuple[GameOutcome, ...] = ()


@dataclasses.dataclass(frozen=True)
class PlayerRecord:
    """Persisted player identity record."""

    id: UUID
    username: str
    password_hash: str
    created_at: str


@dataclasses.dataclass(frozen=True)
class StoredResult:
    """A persisted row from the universal ``results`` table."""

    id: int
    played_at: str
    player_id: UUID
    game: str
    mode: str
    seed: str | None
    won: bool
    score: float
    turns: int
    details: dict[str, Any]


def manifest_to_dict(manifest: GameManifest) -> dict[str, Any]:
    """Serialize a GameManifest for HTTP/WebSocket catalog responses."""
    return {
        "id": manifest.id,
        "title": manifest.title,
        "description": manifest.description,
        "modes": list(manifest.modes),
        "languages": list(manifest.languages),
        "supports_daily": manifest.supports_daily,
        "min_players": manifest.min_players,
        "max_players": manifest.max_players,
    }
