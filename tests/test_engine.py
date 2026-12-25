"""Offline tests for engine storage migrations, session eviction, RNG, and lifecycle auth."""

import asyncio
import dataclasses
import random
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

import engine
import httpx
import pytest
import sefaria
import sqlalchemy
from engine import (
    ActionResult,
    Game,
    GameContext,
    GameError,
    GameManifest,
    GameOutcome,
    PlayerExistsError,
    StorageHandle,
)


def test_storage_migrations_are_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "engine.db"
    handle = engine.storage_open(db_path)
    try:
        with handle.engine.connect() as conn:
            mode = conn.execute(sqlalchemy.text("PRAGMA journal_mode")).scalar_one()
            assert mode.lower() == "wal"
            fk = conn.execute(sqlalchemy.text("PRAGMA foreign_keys")).scalar_one()
            assert fk == 1
        assert engine.storage_migrate(handle.engine) == ()
        metadata = sqlalchemy.MetaData()
        migrations = sqlalchemy.Table("schema_migrations", metadata, autoload_with=handle.engine)
        with handle.engine.connect() as conn:
            versions = list(conn.execute(sqlalchemy.select(migrations.c.version)).scalars().all())
        assert versions == [1]
    finally:
        engine.storage_close(handle)

    reopened = engine.storage_open(db_path)
    try:
        assert engine.storage_migrate(reopened.engine) == ()
    finally:
        engine.storage_close(reopened)


async def test_storage_players_and_results_isolation(tmp_path: Path) -> None:
    handle = engine.storage_open(tmp_path / "engine.db")
    try:
        alice = uuid.uuid4()
        bob = uuid.uuid4()
        await engine.storage_player_create(
            handle, player_id=alice, username="Alice", password_hash="hash-a"
        )
        await engine.storage_player_create(
            handle, player_id=bob, username="Bob", password_hash="hash-b"
        )
        with pytest.raises(PlayerExistsError):
            await engine.storage_player_create(
                handle, player_id=uuid.uuid4(), username="alice", password_hash="hash-dup"
            )

        await engine.storage_result_record(
            handle,
            game="dummy",
            mode="standard",
            seed="2026-01-01",
            outcome=GameOutcome(
                player_id=alice, won=True, score=1.5, turns=2, details={"book": "Job"}
            ),
        )
        await engine.storage_result_record(
            handle,
            game="dummy",
            mode="standard",
            seed=None,
            outcome=GameOutcome(
                player_id=bob, won=False, score=0.0, turns=1, details={"book": "Ruth"}
            ),
        )

        alice_rows = await engine.storage_results_query(handle, player_id=alice, game="dummy")
        assert len(alice_rows) == 1
        assert alice_rows[0].details == {"book": "Job"}

        deleted = await engine.storage_results_delete(handle, player_id=alice)
        assert deleted == 1
        assert await engine.storage_results_query(handle, player_id=alice, game="dummy") == ()
        assert len(await engine.storage_results_query(handle, player_id=bob, game="dummy")) == 1

        # Deleting a player cascades to their results via ON DELETE CASCADE.
        metadata = sqlalchemy.MetaData()
        players = sqlalchemy.Table("players", metadata, autoload_with=handle.engine)
        with handle.engine.begin() as conn:
            conn.execute(sqlalchemy.delete(players).where(players.c.id == str(bob)))
        assert await engine.storage_results_query(handle, player_id=bob, game="dummy") == ()
    finally:
        engine.storage_close(handle)


def test_session_store_ttl_and_cap_eviction() -> None:
    now = 100.0
    store = engine.session_store_create(max_sessions=2, ttl_seconds=30.0, clock=lambda: now)
    p = (uuid.uuid4(),)

    s1 = engine.session_create(store, game_id="g", mode="m", seed=None, players=p, state="a")
    now = 105.0
    s2 = engine.session_create(store, game_id="g", mode="m", seed=None, players=p, state="b")
    # Refresh s1 so s2 becomes the oldest entry before hitting cap.
    now = 110.0
    engine.session_update(store, s1.id, state="a2")
    s3 = engine.session_create(store, game_id="g", mode="m", seed=None, players=p, state="c")

    assert engine.session_get(store, s2.id) is None
    assert engine.session_get(store, s1.id) is not None
    assert engine.session_get(store, s3.id) is not None

    # Advance past TTL -> both expire.
    now = 141.0
    assert engine.session_get(store, s1.id) is None
    assert engine.session_evict(store) == 1
    assert store.sessions == {}


def test_ctx_rng_is_deterministic_and_namespaced() -> None:
    seq1 = [engine.ctx_rng("2026-06-01", namespace="where_from:book").randint(0, 10_000)]
    seq2 = [engine.ctx_rng("2026-06-01", namespace="where_from:book").randint(0, 10_000)]
    seq_other = [engine.ctx_rng("2026-06-01", namespace="where_from:parasha").randint(0, 10_000)]
    assert seq1 == seq2
    assert seq1 != seq_other


@dataclasses.dataclass(frozen=True)
class _DummyState:
    secret: str
    done: bool = False


async def test_lifecycle_enforces_participant_auth_and_persists_outcome(tmp_path: Path) -> None:
    async def start(
        ctx: GameContext,
        *,
        players: tuple[UUID, ...],
        mode: str,
        seed: str | None = None,
    ) -> _DummyState:
        return _DummyState(secret="hidden")

    async def act(
        ctx: GameContext,
        state: _DummyState,
        *,
        player: UUID,
        action: str,
        payload: dict[str, Any],
    ) -> tuple[_DummyState, ActionResult]:
        done_state = dataclasses.replace(state, done=True)
        outcome = GameOutcome(player_id=player, won=True, score=1.0, turns=1, details={"ok": True})
        return done_state, ActionResult(finished=True, outcomes=(outcome,))

    def public_view(ctx: GameContext, state: _DummyState, *, viewer: UUID) -> dict[str, Any]:
        return {"revealed": state.secret} if state.done else {"revealed": None}

    async def stats(storage: StorageHandle, *, player_id: UUID, mode: str) -> dict[str, Any]:
        return {}

    dummy_game = Game(
        manifest=GameManifest(
            id="dummy",
            title="Dummy",
            description="Test game",
            modes=("default",),
            languages=("en",),
        ),
        start=start,
        act=act,
        public_view=public_view,
        stats=stats,
    )

    storage = engine.storage_open(tmp_path / "engine.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        p1 = uuid.uuid4()
        p2 = uuid.uuid4()
        await engine.storage_player_create(storage, player_id=p1, username="p1", password_hash="h")
        await engine.storage_player_create(storage, player_id=p2, username="p2", password_hash="h")

        registry = engine.registry_create(dummy_game)
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage)

        session, view = await engine.game_session_start(
            registry, store, ctx, game_id="dummy", players=(p1,)
        )
        assert view == {"revealed": None}

        # Non-participant cannot inspect or act on p1's session.
        with pytest.raises(GameError) as view_err:
            engine.game_session_view(
                registry, store, ctx, game_id="dummy", session_id=session.id, viewer=p2
            )
        assert view_err.value.status_code == 403

        with pytest.raises(GameError) as act_err:
            await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="dummy",
                session_id=session.id,
                player=p2,
                action="finish",
                payload={},
            )
        assert act_err.value.status_code == 403

        # Participant finishes session -> outcome persisted and session closed.
        result, final_view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="dummy",
            session_id=session.id,
            player=p1,
            action="finish",
            payload={},
        )
        assert result.finished
        assert final_view == {"revealed": "hidden"}
        assert engine.session_get(store, session.id) is None
        saved = await engine.storage_results_query(storage, player_id=p1, game="dummy")
        assert len(saved) == 1
        assert saved[0].won and saved[0].score == 1.0
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


SAMPLE_DECK_RAW = {
    "I Samuel": [["אָלֶף בֵּית גִּימֶל דָּלֶת", "הֵא זַיִן חֵית"]],
    "II Samuel": [["אָלֶף בֵּית גִּימֶל", "טֵית כָּף לָמֶד"]],
    "Psalms": [["מֵם נוּן סָמֶךְ עַיִן פֵּא צָדִי קוֹף", "רֵישׁ שִׁין תָּו"]],
}


def test_deck_uniqueness_immutability_and_mode_validation() -> None:
    library = sefaria.library_index(SAMPLE_DECK_RAW | {"Job": [["אלף בת גמל דלת"]]})
    deck = engine.deck_build(library, "book")
    first = library.verses["I Samuel"][0]
    second = library.verses["II Samuel"][1]
    assert not engine.deck_is_unique(deck, "Samuel", first)
    assert engine.deck_is_unique(deck, "Samuel", second)

    # Cached Deck mappings are read-only MappingProxyType views.
    units_obj: Any = deck.units
    with pytest.raises(TypeError):
        units_obj["Bogus"] = ()

    with pytest.raises(ValueError, match="Unsupported deck mode"):
        engine.deck_build(library, "invalid-mode")


def test_deck_identical_english_gloss_is_rejected() -> None:
    library = sefaria.library_index(
        SAMPLE_DECK_RAW, {"I Samuel": [["Same."]], "Psalms": [["Same!"]]}
    )
    deck = engine.deck_build(library, "book")
    verse = library.verses["I Samuel"][0]
    assert not engine.deck_is_unique(deck, "Samuel", verse)
    assert engine.deck_texts(deck, verse).en == "Same."


def test_deck_review_miss_weighting_prefers_missed_units() -> None:
    library = sefaria.library_index(SAMPLE_DECK_RAW)
    deck = engine.deck_build(library, "book")
    rng = random.Random(42)
    for _ in range(20):
        unit_name, _ = engine.deck_draw(deck, rng=rng, review=("Psalms",), review_rate=1.0)
        assert unit_name == "Psalms"


async def test_concurrent_terminal_actions_cannot_double_record(tmp_path: Path) -> None:
    async def start(
        ctx: GameContext,
        *,
        players: tuple[UUID, ...],
        mode: str,
        seed: str | None = None,
    ) -> _DummyState:
        return _DummyState(secret="hidden")

    async def act(
        ctx: GameContext,
        state: _DummyState,
        *,
        player: UUID,
        action: str,
        payload: dict[str, Any],
    ) -> tuple[_DummyState, ActionResult]:
        await asyncio.sleep(0)
        done_state = dataclasses.replace(state, done=True)
        outcome = GameOutcome(player_id=player, won=True, score=1.0, turns=1, details={})
        return done_state, ActionResult(finished=True, outcomes=(outcome,))

    def public_view(ctx: GameContext, state: _DummyState, *, viewer: UUID) -> dict[str, Any]:
        return {"done": state.done}

    async def stats(storage: StorageHandle, *, player_id: UUID, mode: str) -> dict[str, Any]:
        return {}

    dummy_game = Game(
        manifest=GameManifest(
            id="dummy",
            title="Dummy",
            description="Test game",
            modes=("default",),
            languages=("en",),
        ),
        start=start,
        act=act,
        public_view=public_view,
        stats=stats,
    )

    storage = engine.storage_open(tmp_path / "race.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        player = uuid.uuid4()
        await engine.storage_player_create(
            storage, player_id=player, username="racer", password_hash="h"
        )
        registry = engine.registry_create(dummy_game)
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage)
        session, _ = await engine.game_session_start(
            registry, store, ctx, game_id="dummy", players=(player,)
        )

        results = await asyncio.gather(
            engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="dummy",
                session_id=session.id,
                player=player,
                action="finish",
                payload={},
            ),
            engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="dummy",
                session_id=session.id,
                player=player,
                action="finish",
                payload={},
            ),
            return_exceptions=True,
        )
        successes = [r for r in results if not isinstance(r, BaseException)]
        errors = [r for r in results if isinstance(r, GameError)]
        assert len(successes) == 1
        assert len(errors) == 1
        assert errors[0].status_code == 404
        assert store.locks == {}
        saved = await engine.storage_results_query(storage, player_id=player, game="dummy")
        assert len(saved) == 1
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)
