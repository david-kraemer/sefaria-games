"""Immutable registry mapping game IDs to Game plugin specifications."""

import dataclasses
from typing import Any

from .contract import Game
from .types import GameManifest

__all__ = [
    "GameRegistry",
    "registry_create",
    "registry_get",
    "registry_list",
    "registry_register",
]


@dataclasses.dataclass(frozen=True)
class GameRegistry:
    """Immutable catalog of registered game plugins."""

    entries: tuple[tuple[str, Game[Any]], ...]


def registry_create(*games: Game[Any]) -> GameRegistry:
    """Create a GameRegistry from an initial sequence of game specifications."""
    registry = GameRegistry(entries=())
    for game in games:
        registry = registry_register(registry, game)
    return registry


def registry_register(registry: GameRegistry, game: Game[Any]) -> GameRegistry:
    """Return a new GameRegistry with ``game`` registered under its manifest ID."""
    game_id = game.manifest.id
    if registry_get(registry, game_id) is not None:
        raise ValueError(f"Game {game_id!r} is already registered")
    return GameRegistry(entries=(*registry.entries, (game_id, game)))


def registry_get(registry: GameRegistry, game_id: str) -> Game[Any] | None:
    """Look up a registered Game by ID."""
    for registered_id, game in registry.entries:
        if registered_id == game_id:
            return game
    return None


def registry_list(registry: GameRegistry) -> tuple[GameManifest, ...]:
    """Return manifests for all registered games in registration order."""
    return tuple(game.manifest for _, game in registry.entries)
