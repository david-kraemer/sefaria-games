"""Lazy SQLite TTL cache for Sefaria API responses and attribution metadata."""

import asyncio
import dataclasses
import json
import time
from pathlib import Path
from typing import Any

import sqlalchemy
import sqlalchemy.dialects.sqlite
import sqlalchemy.event
from sqlalchemy import Engine

from .license import Attribution, attribution_from_dict, attribution_to_dict

__all__ = [
    "CacheEntry",
    "CacheHandle",
    "cache_close",
    "cache_delete",
    "cache_get",
    "cache_open",
    "cache_put",
]


@dataclasses.dataclass(frozen=True)
class CacheEntry:
    """A cached Sefaria payload with its attribution and expiry metadata."""

    key: str
    payload: Any
    attribution: Attribution | None
    fetched_at: float
    expires_at: float


@dataclasses.dataclass
class CacheHandle:
    """Thin I/O handle for the async-offloaded SQLite Sefaria cache."""

    path: Path
    engine: Engine
    lock: asyncio.Lock


def cache_open(path: Path) -> CacheHandle:
    """Open (or create) the SQLite cache database in WAL mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = sqlalchemy.create_engine(
        sqlalchemy.URL.create("sqlite", database=str(path)),
        connect_args={"check_same_thread": False},
    )
    sqlalchemy.event.listen(engine, "connect", _configure_sqlite_connection)
    _METADATA.create_all(engine, checkfirst=True)
    return CacheHandle(path=path, engine=engine, lock=asyncio.Lock())


def cache_close(handle: CacheHandle) -> None:
    """Dispose the underlying SQLAlchemy engine and close pooled connections."""
    handle.engine.dispose()


async def cache_get(
    handle: CacheHandle,
    key: str,
    *,
    now: float | None = None,
) -> CacheEntry | None:
    """Fetch a non-expired entry from the cache, returning None on miss or expiry."""
    ts = time.time() if now is None else now
    async with handle.lock:
        return await asyncio.to_thread(_get_sync, handle.engine, key, ts)


async def cache_put(
    handle: CacheHandle,
    key: str,
    payload: Any,
    *,
    ttl_seconds: float,
    attribution: Attribution | None = None,
    now: float | None = None,
) -> CacheEntry:
    """Store or replace a cached entry with an explicit TTL."""
    ts = time.time() if now is None else now
    entry = CacheEntry(
        key=key,
        payload=payload,
        attribution=attribution,
        fetched_at=ts,
        expires_at=ts + ttl_seconds,
    )
    async with handle.lock:
        await asyncio.to_thread(_put_sync, handle.engine, entry)
    return entry


async def cache_delete(handle: CacheHandle, key: str) -> None:
    """Delete a specific key from the cache."""
    async with handle.lock:
        await asyncio.to_thread(_delete_sync, handle.engine, key)


_METADATA = sqlalchemy.MetaData()

_CACHE_TABLE = sqlalchemy.Table(
    "sefaria_cache",
    _METADATA,
    sqlalchemy.Column("key", sqlalchemy.Text, primary_key=True),
    sqlalchemy.Column("payload_json", sqlalchemy.Text, nullable=False),
    sqlalchemy.Column("attribution_json", sqlalchemy.Text, nullable=True),
    sqlalchemy.Column("fetched_at", sqlalchemy.Float, nullable=False),
    sqlalchemy.Column("expires_at", sqlalchemy.Float, nullable=False),
)


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def _get_sync(engine: Engine, key: str, now: float) -> CacheEntry | None:
    stmt = sqlalchemy.select(
        _CACHE_TABLE.c.payload_json,
        _CACHE_TABLE.c.attribution_json,
        _CACHE_TABLE.c.fetched_at,
        _CACHE_TABLE.c.expires_at,
    ).where(_CACHE_TABLE.c.key == key)
    with engine.begin() as conn:
        row = conn.execute(stmt).one_or_none()
        if row is None:
            return None
        payload_json, attribution_json, fetched_at, expires_at = row
        if expires_at <= now:
            conn.execute(sqlalchemy.delete(_CACHE_TABLE).where(_CACHE_TABLE.c.key == key))
            return None
    attribution = (
        attribution_from_dict(json.loads(attribution_json))
        if attribution_json is not None
        else None
    )
    return CacheEntry(
        key=key,
        payload=json.loads(payload_json),
        attribution=attribution,
        fetched_at=fetched_at,
        expires_at=expires_at,
    )


def _put_sync(engine: Engine, entry: CacheEntry) -> None:
    payload_json = json.dumps(entry.payload, ensure_ascii=False)
    attribution_json = (
        json.dumps(attribution_to_dict(entry.attribution), ensure_ascii=False)
        if entry.attribution is not None
        else None
    )
    insert_stmt = sqlalchemy.dialects.sqlite.insert(_CACHE_TABLE).values(
        key=entry.key,
        payload_json=payload_json,
        attribution_json=attribution_json,
        fetched_at=entry.fetched_at,
        expires_at=entry.expires_at,
    )
    upsert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=[_CACHE_TABLE.c.key],
        set_={
            "payload_json": insert_stmt.excluded.payload_json,
            "attribution_json": insert_stmt.excluded.attribution_json,
            "fetched_at": insert_stmt.excluded.fetched_at,
            "expires_at": insert_stmt.excluded.expires_at,
        },
    )
    with engine.begin() as conn:
        conn.execute(upsert_stmt)


def _delete_sync(engine: Engine, key: str) -> None:
    with engine.begin() as conn:
        conn.execute(sqlalchemy.delete(_CACHE_TABLE).where(_CACHE_TABLE.c.key == key))
