"""Game plugin specification record and callable contract protocols."""

import dataclasses
from typing import Any, Protocol
from uuid import UUID

from .context import GameContext
from .storage import StorageHandle
from .types import ActionResult, GameManifest

__all__ = [
    "Game",
    "GameActFn",
    "GamePublicViewFn",
    "GameStartFn",
    "GameStatsFn",
]


class GameStartFn[S](Protocol):
    async def __call__(
        self,
        ctx: GameContext,
        *,
        players: tuple[UUID, ...],
        mode: str,
        seed: str | None = None,
    ) -> S: ...


class GameActFn[S](Protocol):
    async def __call__(
        self,
        ctx: GameContext,
        state: S,
        *,
        player: UUID,
        action: str,
        payload: dict[str, Any],
    ) -> tuple[S, ActionResult]: ...


class GamePublicViewFn[S](Protocol):
    def __call__(
        self,
        ctx: GameContext,
        state: S,
        *,
        viewer: UUID,
    ) -> dict[str, Any]: ...


class GameStatsFn(Protocol):
    async def __call__(
        self,
        storage: StorageHandle,
        *,
        player_id: UUID,
        mode: str,
    ) -> dict[str, Any]: ...


@dataclasses.dataclass(frozen=True)
class Game[S]:
    """Declarative specification record for a self-contained game plugin."""

    manifest: GameManifest
    start: GameStartFn[S]
    act: GameActFn[S]
    public_view: GamePublicViewFn[S]
    stats: GameStatsFn
