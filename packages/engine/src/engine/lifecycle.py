"""Transport-agnostic session lifecycle orchestration for HTTP and WebSockets."""

from typing import Any
from uuid import UUID

from .context import GameContext
from .contract import Game
from .registry import GameRegistry, registry_get
from .session import (
    Session,
    SessionStore,
    session_create,
    session_delete,
    session_get,
    session_lock,
    session_update,
)
from .storage import storage_result_record
from .types import ActionResult, GameError

__all__ = [
    "game_session_act",
    "game_session_start",
    "game_session_view",
]


async def game_session_start(
    registry: GameRegistry,
    store: SessionStore,
    ctx: GameContext,
    *,
    game_id: str,
    players: tuple[UUID, ...],
    mode: str | None = None,
    seed: str | None = None,
) -> tuple[Session, dict[str, Any]]:
    """Validate inputs, start a game, store the session, and return its initial view."""
    game = _require_game(registry, game_id)
    resolved_mode = game.manifest.modes[0] if mode is None else mode
    if resolved_mode not in game.manifest.modes:
        raise GameError(
            f"Unsupported mode {resolved_mode!r} for game {game_id!r}.",
            status_code=422,
        )
    if not (game.manifest.min_players <= len(players) <= game.manifest.max_players):
        raise GameError(
            f"Game {game_id!r} requires between {game.manifest.min_players} and "
            f"{game.manifest.max_players} players.",
            status_code=422,
        )
    state = await game.start(ctx, players=players, mode=resolved_mode, seed=seed)
    session = session_create(
        store,
        game_id=game_id,
        mode=resolved_mode,
        seed=seed,
        players=players,
        state=state,
    )
    view = game.public_view(ctx, state, viewer=players[0])
    return session, view


def game_session_view(
    registry: GameRegistry,
    store: SessionStore,
    ctx: GameContext,
    *,
    game_id: str,
    session_id: str,
    viewer: UUID,
) -> dict[str, Any]:
    """Return the viewer-filtered public projection of an active session."""
    game = _require_game(registry, game_id)
    session = _require_session(store, game_id=game_id, session_id=session_id, player=viewer)
    return game.public_view(ctx, session.state, viewer=viewer)


async def game_session_act(
    registry: GameRegistry,
    store: SessionStore,
    ctx: GameContext,
    *,
    game_id: str,
    session_id: str,
    player: UUID,
    action: str,
    payload: dict[str, Any],
) -> tuple[ActionResult, dict[str, Any]]:
    """Apply a player action, persist outcomes when finished, and return the new view."""
    game = _require_game(registry, game_id)
    _require_session(store, game_id=game_id, session_id=session_id, player=player)
    async with session_lock(store, session_id):
        session = _require_session(store, game_id=game_id, session_id=session_id, player=player)
        new_state, result = await game.act(
            ctx,
            session.state,
            player=player,
            action=action,
            payload=payload,
        )
        view = game.public_view(ctx, new_state, viewer=player)
        if result.finished:
            for outcome in result.outcomes:
                await storage_result_record(
                    ctx.storage,
                    game=session.game_id,
                    mode=session.mode,
                    seed=session.seed,
                    outcome=outcome,
                )
            session_delete(store, session_id)
        else:
            session_update(store, session_id, state=new_state, finished=False)
        return result, view


def _require_game(registry: GameRegistry, game_id: str) -> Game[Any]:
    game = registry_get(registry, game_id)
    if game is None:
        raise GameError(f"Unknown game {game_id!r}.", status_code=404)
    return game


def _require_session(
    store: SessionStore,
    *,
    game_id: str,
    session_id: str,
    player: UUID,
) -> Session:
    session = session_get(store, session_id, game_id=game_id)
    if session is None:
        raise GameError("Session not found; start a new one.", status_code=404)
    if player not in session.players:
        raise GameError("You are not a participant in this session.", status_code=403)
    return session
