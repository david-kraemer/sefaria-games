"""SQLite WAL persistence with idempotent migrations for players and game results."""

import asyncio
import dataclasses
import json
import sqlite3
from pathlib import Path
from uuid import UUID

from .types import GameOutcome, PlayerExistsError, PlayerRecord, StoredResult

__all__ = [
    "StorageHandle",
    "storage_close",
    "storage_migrate",
    "storage_open",
    "storage_player_create",
    "storage_player_get_by_id",
    "storage_player_get_by_username",
    "storage_result_record",
    "storage_results_delete",
    "storage_results_query",
]

_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        1,
        (
            """
            CREATE TABLE IF NOT EXISTS players (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                played_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                player_id TEXT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
                game TEXT NOT NULL,
                mode TEXT NOT NULL,
                seed TEXT,
                won INTEGER NOT NULL,
                score REAL NOT NULL,
                turns INTEGER NOT NULL,
                details TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_results_player_game_mode
            ON results (player_id, game, mode, id DESC)
            """,
        ),
    ),
)


@dataclasses.dataclass
class StorageHandle:
    """Thin I/O handle wrapping the SQLite connection and async serialization lock."""

    path: Path
    conn: sqlite3.Connection
    lock: asyncio.Lock


def storage_open(path: Path) -> StorageHandle:
    """Open the SQLite database in WAL mode and apply pending schema migrations."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    storage_migrate(conn)
    return StorageHandle(path=path, conn=conn, lock=asyncio.Lock())


def storage_close(handle: StorageHandle) -> None:
    """Close the underlying SQLite connection."""
    handle.conn.close()


def storage_migrate(conn: sqlite3.Connection) -> tuple[int, ...]:
    """Apply all pending migrations idempotently and return newly applied versions."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    newly_applied: list[int] = []
    for version, statements in _MIGRATIONS:
        if version in applied:
            continue
        with conn:
            for statement in statements:
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
        newly_applied.append(version)
    return tuple(newly_applied)


async def storage_player_create(
    handle: StorageHandle,
    *,
    player_id: UUID,
    username: str,
    password_hash: str,
) -> PlayerRecord:
    """Insert a new player record, raising PlayerExistsError if username collides."""
    async with handle.lock:
        return await asyncio.to_thread(
            _player_create_sync,
            handle.conn,
            player_id,
            username,
            password_hash,
        )


async def storage_player_get_by_username(
    handle: StorageHandle,
    username: str,
) -> PlayerRecord | None:
    """Look up a player by case-insensitive username."""
    async with handle.lock:
        return await asyncio.to_thread(_player_get_by_username_sync, handle.conn, username)


async def storage_player_get_by_id(
    handle: StorageHandle,
    player_id: UUID,
) -> PlayerRecord | None:
    """Look up a player by permanent UUID."""
    async with handle.lock:
        return await asyncio.to_thread(_player_get_by_id_sync, handle.conn, player_id)


async def storage_result_record(
    handle: StorageHandle,
    *,
    game: str,
    mode: str,
    seed: str | None,
    outcome: GameOutcome,
) -> StoredResult:
    """Persist a single finished game outcome in the shared ``results`` table."""
    async with handle.lock:
        return await asyncio.to_thread(
            _result_record_sync,
            handle.conn,
            game,
            mode,
            seed,
            outcome,
        )


async def storage_results_query(
    handle: StorageHandle,
    *,
    player_id: UUID,
    game: str,
    mode: str | None = None,
    limit: int | None = None,
) -> tuple[StoredResult, ...]:
    """Fetch stored results for a player and game, newest first."""
    async with handle.lock:
        return await asyncio.to_thread(
            _results_query_sync,
            handle.conn,
            player_id,
            game,
            mode,
            limit,
        )


async def storage_results_delete(
    handle: StorageHandle,
    *,
    player_id: UUID,
    game: str | None = None,
) -> int:
    """Delete stored results belonging to ``player_id`` (optionally scoped to one game)."""
    async with handle.lock:
        return await asyncio.to_thread(_results_delete_sync, handle.conn, player_id, game)


def _player_create_sync(
    conn: sqlite3.Connection,
    player_id: UUID,
    username: str,
    password_hash: str,
) -> PlayerRecord:
    try:
        with conn:
            conn.execute(
                "INSERT INTO players (id, username, password_hash) VALUES (?, ?, ?)",
                (str(player_id), username, password_hash),
            )
    except sqlite3.IntegrityError as exc:
        raise PlayerExistsError(username) from exc
    record = _player_get_by_id_sync(conn, player_id)
    if record is None:
        raise RuntimeError("Inserted player could not be loaded")
    return record


def _player_get_by_username_sync(
    conn: sqlite3.Connection,
    username: str,
) -> PlayerRecord | None:
    row = conn.execute(
        "SELECT id, username, password_hash, created_at FROM players WHERE username = ?",
        (username,),
    ).fetchone()
    return _row_to_player(row) if row is not None else None


def _player_get_by_id_sync(
    conn: sqlite3.Connection,
    player_id: UUID,
) -> PlayerRecord | None:
    row = conn.execute(
        "SELECT id, username, password_hash, created_at FROM players WHERE id = ?",
        (str(player_id),),
    ).fetchone()
    return _row_to_player(row) if row is not None else None


def _row_to_player(row: tuple[str, str, str, str]) -> PlayerRecord:
    raw_id, username, password_hash, created_at = row
    return PlayerRecord(
        id=UUID(raw_id),
        username=username,
        password_hash=password_hash,
        created_at=created_at,
    )


def _result_record_sync(
    conn: sqlite3.Connection,
    game: str,
    mode: str,
    seed: str | None,
    outcome: GameOutcome,
) -> StoredResult:
    details_json = json.dumps(outcome.details, ensure_ascii=False)
    with conn:
        cursor = conn.execute(
            "INSERT INTO results (player_id, game, mode, seed, won, score, turns, details) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(outcome.player_id),
                game,
                mode,
                seed,
                int(outcome.won),
                outcome.score,
                outcome.turns,
                details_json,
            ),
        )
        row_id = cursor.lastrowid
    row = conn.execute(
        "SELECT id, played_at, player_id, game, mode, seed, won, score, turns, details "
        "FROM results WHERE id = ?",
        (row_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError("Inserted result could not be loaded")
    return _row_to_result(row)


def _results_query_sync(
    conn: sqlite3.Connection,
    player_id: UUID,
    game: str,
    mode: str | None,
    limit: int | None,
) -> tuple[StoredResult, ...]:
    sql = (
        "SELECT id, played_at, player_id, game, mode, seed, won, score, turns, details "
        "FROM results WHERE player_id = ? AND game = ?"
    )
    params: list[str | int] = [str(player_id), game]
    if mode is not None:
        sql += " AND mode = ?"
        params.append(mode)
    sql += " ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return tuple(_row_to_result(row) for row in rows)


def _results_delete_sync(
    conn: sqlite3.Connection,
    player_id: UUID,
    game: str | None,
) -> int:
    with conn:
        if game is None:
            cursor = conn.execute(
                "DELETE FROM results WHERE player_id = ?",
                (str(player_id),),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM results WHERE player_id = ? AND game = ?",
                (str(player_id), game),
            )
    return cursor.rowcount


def _row_to_result(
    row: tuple[int, str, str, str, str, str | None, int, float, int, str],
) -> StoredResult:
    row_id, played_at, raw_player_id, game, mode, seed, won, score, turns, details_json = row
    return StoredResult(
        id=row_id,
        played_at=played_at,
        player_id=UUID(raw_player_id),
        game=game,
        mode=mode,
        seed=seed,
        won=bool(won),
        score=score,
        turns=turns,
        details=json.loads(details_json),
    )
