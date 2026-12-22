"""Lazy SQLite TTL cache for Sefaria API responses and attribution metadata."""

import asyncio
import dataclasses
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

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

_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sefaria_cache (
    key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    attribution_json TEXT,
    fetched_at REAL NOT NULL,
    expires_at REAL NOT NULL
)
"""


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
    conn: sqlite3.Connection
    lock: asyncio.Lock


def cache_open(path: Path) -> CacheHandle:
    """Open (or create) the SQLite cache database in WAL mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(_CACHE_SCHEMA)
    conn.commit()
    return CacheHandle(path=path, conn=conn, lock=asyncio.Lock())


def cache_close(handle: CacheHandle) -> None:
    """Close the underlying SQLite connection."""
    handle.conn.close()


async def cache_get(
    handle: CacheHandle,
    key: str,
    *,
    now: float | None = None,
) -> CacheEntry | None:
    """Fetch a non-expired entry from the cache, returning None on miss or expiry."""
    ts = time.time() if now is None else now
    async with handle.lock:
        return await asyncio.to_thread(_get_sync, handle.conn, key, ts)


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
        await asyncio.to_thread(_put_sync, handle.conn, entry)
    return entry


async def cache_delete(handle: CacheHandle, key: str) -> None:
    """Delete a specific key from the cache."""
    async with handle.lock:
        await asyncio.to_thread(_delete_sync, handle.conn, key)


def _get_sync(conn: sqlite3.Connection, key: str, now: float) -> CacheEntry | None:
    row = conn.execute(
        "SELECT payload_json, attribution_json, fetched_at, expires_at "
        "FROM sefaria_cache WHERE key = ?",
        (key,),
    ).fetchone()
    if row is None:
        return None
    payload_json, attribution_json, fetched_at, expires_at = row
    if expires_at <= now:
        conn.execute("DELETE FROM sefaria_cache WHERE key = ?", (key,))
        conn.commit()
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


def _put_sync(conn: sqlite3.Connection, entry: CacheEntry) -> None:
    payload_json = json.dumps(entry.payload, ensure_ascii=False)
    attribution_json = (
        json.dumps(attribution_to_dict(entry.attribution), ensure_ascii=False)
        if entry.attribution is not None
        else None
    )
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO sefaria_cache "
            "(key, payload_json, attribution_json, fetched_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (entry.key, payload_json, attribution_json, entry.fetched_at, entry.expires_at),
        )


def _delete_sync(conn: sqlite3.Connection, key: str) -> None:
    with conn:
        conn.execute("DELETE FROM sefaria_cache WHERE key = ?", (key,))
