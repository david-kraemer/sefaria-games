"""Execution context and deterministic seeded RNG utilities for game plugins."""

import dataclasses
import hashlib
import random
from collections.abc import Awaitable, Callable

from sefaria import Library, SefariaClient

from .storage import StorageHandle
from .types import GameError

__all__ = [
    "GameContext",
    "LibraryLoader",
    "ctx_library",
    "ctx_rng",
]

type LibraryLoader = Callable[[], Awaitable[Library]]


@dataclasses.dataclass(frozen=True)
class GameContext:
    """Shared transport-agnostic dependencies passed into every game lifecycle call."""

    sefaria: SefariaClient
    storage: StorageHandle
    library: Library | None = None
    library_loader: LibraryLoader | None = None


def ctx_rng(seed: str, *, namespace: str = "") -> random.Random:
    """Create a deterministic, cross-process reproducible RNG from seed and namespace."""
    digest = hashlib.sha256(f"{namespace}:{seed}".encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


async def ctx_library(ctx: GameContext) -> Library:
    """Return the Tanakh corpus library, lazily loading it when a loader is configured."""
    if ctx.library is not None:
        return ctx.library
    if ctx.library_loader is not None:
        return await ctx.library_loader()
    raise GameError(
        "Tanakh corpus is not available. Run `uv run sefaria-games sync-tanakh` first.",
        status_code=503,
    )
