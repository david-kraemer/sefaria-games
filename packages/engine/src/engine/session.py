"""Bounded, TTL-evicted in-memory session store for active game sessions."""

import asyncio
import dataclasses
import time
import uuid
from collections.abc import Callable
from typing import Any
from uuid import UUID

__all__ = [
    "Session",
    "SessionStore",
    "session_create",
    "session_delete",
    "session_evict",
    "session_get",
    "session_lock",
    "session_store_create",
    "session_update",
]

type ClockFn = Callable[[], float]


@dataclasses.dataclass(frozen=True)
class Session:
    """Immutable snapshot of one active multi-player or single-player session."""

    id: str
    game_id: str
    mode: str
    seed: str | None
    players: tuple[UUID, ...]
    state: Any
    created_at: float
    updated_at: float
    finished: bool = False


@dataclasses.dataclass
class SessionStore:
    """Thin bounded, TTL-evicted in-memory session map handle."""

    sessions: dict[str, Session]
    max_sessions: int
    ttl_seconds: float
    clock: ClockFn
    locks: dict[str, asyncio.Lock] = dataclasses.field(default_factory=dict)


def session_store_create(
    *,
    max_sessions: int = 1000,
    ttl_seconds: float = 3600.0,
    clock: ClockFn | None = None,
) -> SessionStore:
    """Create a bounded, TTL-evicted in-memory session store."""
    if max_sessions <= 0:
        raise ValueError("max_sessions must be positive")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    return SessionStore(
        sessions={},
        max_sessions=max_sessions,
        ttl_seconds=ttl_seconds,
        clock=time.monotonic if clock is None else clock,
        locks={},
    )


def session_evict(store: SessionStore, *, now: float | None = None) -> int:
    """Evict expired sessions and trim oldest entries to stay within ``max_sessions``."""
    ts = store.clock() if now is None else now
    expired = [
        sid
        for sid, session in store.sessions.items()
        if ts - session.updated_at >= store.ttl_seconds
    ]
    for sid in expired:
        del store.sessions[sid]
        store.locks.pop(sid, None)

    evicted = len(expired)
    while len(store.sessions) > store.max_sessions:
        oldest_key = next(iter(store.sessions))
        del store.sessions[oldest_key]
        store.locks.pop(oldest_key, None)
        evicted += 1
    return evicted


def session_create(
    store: SessionStore,
    *,
    game_id: str,
    mode: str,
    seed: str | None,
    players: tuple[UUID, ...],
    state: Any,
    session_id: str | None = None,
) -> Session:
    """Insert a new session, evicting expired or oldest sessions when at capacity."""
    now = store.clock()
    session_evict(store, now=now)
    while len(store.sessions) >= store.max_sessions:
        oldest_key = next(iter(store.sessions))
        del store.sessions[oldest_key]
        store.locks.pop(oldest_key, None)
    sid = uuid.uuid4().hex if session_id is None else session_id
    session = Session(
        id=sid,
        game_id=game_id,
        mode=mode,
        seed=seed,
        players=players,
        state=state,
        created_at=now,
        updated_at=now,
        finished=False,
    )
    store.sessions[sid] = session
    return session


def session_get(
    store: SessionStore,
    session_id: str,
    *,
    game_id: str | None = None,
) -> Session | None:
    """Retrieve a live session if present, unexpired, and matching ``game_id``."""
    now = store.clock()
    session = store.sessions.get(session_id)
    if session is None:
        return None
    if now - session.updated_at >= store.ttl_seconds:
        del store.sessions[session_id]
        store.locks.pop(session_id, None)
        return None
    if game_id is not None and session.game_id != game_id:
        return None
    return session


def session_lock(store: SessionStore, session_id: str) -> asyncio.Lock:
    """Return the per-session asyncio lock used to serialize concurrent actions."""
    return store.locks.setdefault(session_id, asyncio.Lock())


def session_update(
    store: SessionStore,
    session_id: str,
    *,
    state: Any,
    finished: bool = False,
) -> Session:
    """Replace a session's state and refresh its LRU recency and timestamp."""
    current = store.sessions.get(session_id)
    if current is None:
        raise KeyError(f"Session {session_id!r} not found")
    updated = dataclasses.replace(
        current,
        state=state,
        updated_at=store.clock(),
        finished=finished,
    )
    del store.sessions[session_id]
    store.sessions[session_id] = updated
    return updated


def session_delete(store: SessionStore, session_id: str) -> Session | None:
    """Remove and return a session from the store."""
    store.locks.pop(session_id, None)
    return store.sessions.pop(session_id, None)
