"""SQLite WAL persistence with idempotent migrations for players and game results."""

import asyncio
import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import sqlalchemy
import sqlalchemy.event
import sqlalchemy.exc
from sqlalchemy import Connection, Engine, RowMapping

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


@dataclasses.dataclass
class StorageHandle:
    """Thin I/O handle wrapping the SQLAlchemy engine and async serialization lock."""

    path: Path
    engine: Engine
    lock: asyncio.Lock


def storage_open(path: Path) -> StorageHandle:
    """Open the SQLite database in WAL mode and apply pending schema migrations."""
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = sqlalchemy.create_engine(
        sqlalchemy.URL.create("sqlite", database=str(path)),
        connect_args={"check_same_thread": False},
    )
    sqlalchemy.event.listen(engine, "connect", _configure_sqlite_connection)
    storage_migrate(engine)
    return StorageHandle(path=path, engine=engine, lock=asyncio.Lock())


def storage_close(handle: StorageHandle) -> None:
    """Dispose the underlying SQLAlchemy engine and close pooled connections."""
    handle.engine.dispose()


def storage_migrate(engine: Engine) -> tuple[int, ...]:
    """Apply all pending migrations idempotently and return newly applied versions."""
    with engine.begin() as conn:
        _SCHEMA_MIGRATIONS_TABLE.create(conn, checkfirst=True)
    with engine.connect() as conn:
        applied = set(
            conn.execute(sqlalchemy.select(_SCHEMA_MIGRATIONS_TABLE.c.version)).scalars().all()
        )
    newly_applied: list[int] = []
    for version, migrate_step in _MIGRATIONS:
        if version in applied:
            continue
        with engine.begin() as conn:
            migrate_step(conn)
            conn.execute(sqlalchemy.insert(_SCHEMA_MIGRATIONS_TABLE).values(version=version))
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
            handle.engine,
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
        return await asyncio.to_thread(_player_get_by_username_sync, handle.engine, username)


async def storage_player_get_by_id(
    handle: StorageHandle,
    player_id: UUID,
) -> PlayerRecord | None:
    """Look up a player by permanent UUID."""
    async with handle.lock:
        return await asyncio.to_thread(_player_get_by_id_sync, handle.engine, player_id)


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
            handle.engine,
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
            handle.engine,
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
        return await asyncio.to_thread(_results_delete_sync, handle.engine, player_id, game)


_METADATA = sqlalchemy.MetaData()

_SCHEMA_MIGRATIONS_TABLE = sqlalchemy.Table(
    "schema_migrations",
    _METADATA,
    sqlalchemy.Column("version", sqlalchemy.Integer, primary_key=True),
    sqlalchemy.Column(
        "applied_at",
        sqlalchemy.Text,
        nullable=False,
        server_default=sqlalchemy.func.current_timestamp(),
    ),
)

_PLAYERS_TABLE = sqlalchemy.Table(
    "players",
    _METADATA,
    sqlalchemy.Column("id", sqlalchemy.Text, primary_key=True),
    sqlalchemy.Column(
        "username",
        sqlalchemy.Text(collation="NOCASE"),
        nullable=False,
        unique=True,
    ),
    sqlalchemy.Column("password_hash", sqlalchemy.Text, nullable=False),
    sqlalchemy.Column(
        "created_at",
        sqlalchemy.Text,
        nullable=False,
        server_default=sqlalchemy.func.current_timestamp(),
    ),
)

_RESULTS_TABLE = sqlalchemy.Table(
    "results",
    _METADATA,
    sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, autoincrement=True),
    sqlalchemy.Column(
        "played_at",
        sqlalchemy.Text,
        nullable=False,
        server_default=sqlalchemy.func.current_timestamp(),
    ),
    sqlalchemy.Column(
        "player_id",
        sqlalchemy.Text,
        sqlalchemy.ForeignKey("players.id", ondelete="CASCADE"),
        nullable=False,
    ),
    sqlalchemy.Column("game", sqlalchemy.Text, nullable=False),
    sqlalchemy.Column("mode", sqlalchemy.Text, nullable=False),
    sqlalchemy.Column("seed", sqlalchemy.Text, nullable=True),
    sqlalchemy.Column("won", sqlalchemy.Integer, nullable=False),
    sqlalchemy.Column("score", sqlalchemy.Float, nullable=False),
    sqlalchemy.Column("turns", sqlalchemy.Integer, nullable=False),
    sqlalchemy.Column("details", sqlalchemy.Text, nullable=False, server_default="{}"),
    sqlite_autoincrement=True,
)

_IDX_RESULTS_PLAYER_GAME_MODE = sqlalchemy.Index(
    "idx_results_player_game_mode",
    _RESULTS_TABLE.c.player_id,
    _RESULTS_TABLE.c.game,
    _RESULTS_TABLE.c.mode,
    _RESULTS_TABLE.c.id.desc(),
)

_PLAYER_COLUMNS = (
    _PLAYERS_TABLE.c.id,
    _PLAYERS_TABLE.c.username,
    _PLAYERS_TABLE.c.password_hash,
    _PLAYERS_TABLE.c.created_at,
)

_RESULT_COLUMNS = (
    _RESULTS_TABLE.c.id,
    _RESULTS_TABLE.c.played_at,
    _RESULTS_TABLE.c.player_id,
    _RESULTS_TABLE.c.game,
    _RESULTS_TABLE.c.mode,
    _RESULTS_TABLE.c.seed,
    _RESULTS_TABLE.c.won,
    _RESULTS_TABLE.c.score,
    _RESULTS_TABLE.c.turns,
    _RESULTS_TABLE.c.details,
)


def _migrate_v1(conn: Connection) -> None:
    _METADATA.create_all(conn, tables=[_PLAYERS_TABLE, _RESULTS_TABLE], checkfirst=True)


_MIGRATIONS: tuple[tuple[int, Callable[[Connection], None]], ...] = ((1, _migrate_v1),)


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def _player_create_sync(
    engine: Engine,
    player_id: UUID,
    username: str,
    password_hash: str,
) -> PlayerRecord:
    stmt = (
        sqlalchemy.insert(_PLAYERS_TABLE)
        .values(id=str(player_id), username=username, password_hash=password_hash)
        .returning(*_PLAYER_COLUMNS)
    )
    try:
        with engine.begin() as conn:
            row = conn.execute(stmt).mappings().one()
    except sqlalchemy.exc.IntegrityError as exc:
        raise PlayerExistsError(username) from exc
    return _row_to_player(row)


def _player_get_by_username_sync(
    engine: Engine,
    username: str,
) -> PlayerRecord | None:
    stmt = sqlalchemy.select(*_PLAYER_COLUMNS).where(_PLAYERS_TABLE.c.username == username)
    with engine.connect() as conn:
        row = conn.execute(stmt).mappings().one_or_none()
    return _row_to_player(row) if row is not None else None


def _player_get_by_id_sync(
    engine: Engine,
    player_id: UUID,
) -> PlayerRecord | None:
    stmt = sqlalchemy.select(*_PLAYER_COLUMNS).where(_PLAYERS_TABLE.c.id == str(player_id))
    with engine.connect() as conn:
        row = conn.execute(stmt).mappings().one_or_none()
    return _row_to_player(row) if row is not None else None


def _row_to_player(row: RowMapping) -> PlayerRecord:
    return PlayerRecord(
        id=UUID(row["id"]),
        username=row["username"],
        password_hash=row["password_hash"],
        created_at=row["created_at"],
    )


def _result_record_sync(
    engine: Engine,
    game: str,
    mode: str,
    seed: str | None,
    outcome: GameOutcome,
) -> StoredResult:
    details_json = json.dumps(outcome.details, ensure_ascii=False)
    stmt = (
        sqlalchemy.insert(_RESULTS_TABLE)
        .values(
            player_id=str(outcome.player_id),
            game=game,
            mode=mode,
            seed=seed,
            won=int(outcome.won),
            score=outcome.score,
            turns=outcome.turns,
            details=details_json,
        )
        .returning(*_RESULT_COLUMNS)
    )
    with engine.begin() as conn:
        row = conn.execute(stmt).mappings().one()
    return _row_to_result(row)


def _results_query_sync(
    engine: Engine,
    player_id: UUID,
    game: str,
    mode: str | None,
    limit: int | None,
) -> tuple[StoredResult, ...]:
    stmt = sqlalchemy.select(*_RESULT_COLUMNS).where(
        _RESULTS_TABLE.c.player_id == str(player_id),
        _RESULTS_TABLE.c.game == game,
    )
    if mode is not None:
        stmt = stmt.where(_RESULTS_TABLE.c.mode == mode)
    stmt = stmt.order_by(_RESULTS_TABLE.c.id.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    with engine.connect() as conn:
        rows = conn.execute(stmt).mappings().all()
    return tuple(_row_to_result(row) for row in rows)


def _results_delete_sync(
    engine: Engine,
    player_id: UUID,
    game: str | None,
) -> int:
    stmt = sqlalchemy.delete(_RESULTS_TABLE).where(_RESULTS_TABLE.c.player_id == str(player_id))
    if game is not None:
        stmt = stmt.where(_RESULTS_TABLE.c.game == game)
    with engine.begin() as conn:
        result = conn.execute(stmt)
    return result.rowcount


def _row_to_result(row: RowMapping) -> StoredResult:
    return StoredResult(
        id=row["id"],
        played_at=row["played_at"],
        player_id=UUID(row["player_id"]),
        game=row["game"],
        mode=row["mode"],
        seed=row["seed"],
        won=bool(row["won"]),
        score=row["score"],
        turns=row["turns"],
        details=json.loads(row["details"]),
    )
