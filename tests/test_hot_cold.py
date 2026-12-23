"""Offline domain tests for the hot_cold (Hot-or-Cold Tanakh) game plugin."""

import json
import uuid
from pathlib import Path

import engine
import games
import games.hot_cold.scroll as hc_scroll
import httpx
import pytest
import sefaria
from engine import GameContext, GameError

RAW = {
    "Genesis": [["אָלֶף בֵּית גִּימֶל דָּלֶת", "הֵא וָו זַיִן חֵית"]],
    "I Samuel": [["טֵית יוֹד כָּף לָמֶד", "מֵם נוּן סָמֶךְ עַיִן"]],
    "II Samuel": [["פֵּא צָדִי קוֹף רֵישׁ", "שִׁין תָּו אָלֶף גִּימֶל"]],
    "Psalms": [["בֵּית דָּלֶת הֵא זַיִן", "חֵית טֵית כָּף סָמֶךְ"]],
}

RAW_PARASHA = {
    "Genesis": [
        ["אָלֶף בֵּית גִּימֶל"],
        [],
        [],
        [],
        [],
        [""] * 8 + ["דָּלֶת הֵא וָו זַיִן"],  # Gen 6:9 -> Noach
    ],
    "Exodus": [
        ["חֵית טֵית כָּף לָמֶד"],  # Ex 1:1 -> Shemot
    ],
}


def test_scroll_positions_divisions_and_heat_monotonicity() -> None:
    # Book mode spans all 36 canonical book families from Genesis (0.0) to Chronicles (1.0).
    start = hc_scroll.scroll_position("book", "Genesis")
    end = hc_scroll.scroll_position("book", "Chronicles")
    assert start.index == 0 and start.total_units == 36 and start.position == 0.0
    assert end.index == 35 and end.total_units == 36 and end.position == 1.0

    # Parasha mode spans all 54 canonical portions from Bereshit (0.0) to V'Zot HaBerachah (1.0).
    p_start = hc_scroll.scroll_position("parasha", "Bereshit")
    p_end = hc_scroll.scroll_position("parasha", "V'Zot HaBerachah")
    assert p_start.index == 0 and p_start.total_units == 54 and p_start.position == 0.0
    assert p_end.index == 53 and p_end.total_units == 54 and p_end.position == 1.0

    # Divisions partition the full scroll contiguously.
    book_divs = hc_scroll.scroll_divisions_meta("book")
    assert [d["name"] for d in book_divs] == ["Torah", "Nevi'im", "Ketuvim"]
    assert sum(d["count"] for d in book_divs) == 36

    parasha_divs = hc_scroll.scroll_divisions_meta("parasha")
    assert [d["name"] for d in parasha_divs] == [
        "Genesis",
        "Exodus",
        "Leviticus",
        "Numbers",
        "Deuteronomy",
    ]
    assert sum(d["count"] for d in parasha_divs) == 54

    # Heat tiers are monotonic with distance and cover every tier.
    heat_rank = {"exact": 0, "burning": 1, "hot": 2, "warm": 3, "cold": 4, "freezing": 5}
    for total in (36, 54):
        tiers = [hc_scroll.scroll_heat(d, total) for d in range(total)]
        ranks = [heat_rank[t] for t in tiers]
        assert ranks == sorted(ranks)
        assert set(tiers) == set(heat_rank)


async def test_multi_turn_convergence_chapter_bonus_secrecy_and_validation(
    tmp_path: Path,
) -> None:
    library = sefaria.library_index({"I Samuel": [["טֵית יוֹד כָּף לָמֶד", "מֵם נוּן סָמֶךְ עַיִן"]]})
    storage = engine.storage_open(tmp_path / "hc.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        player = uuid.uuid4()
        await engine.storage_player_create(
            storage, player_id=player, username="seeker", password_hash="h"
        )
        registry = engine.registry_create(games.hot_cold_game())
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage, library=library)

        session, view = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book", seed="s1"
        )
        # Strict secrecy: unresolved view never leaks target book, ref, or resolution.
        assert view["finished"] is False
        assert "resolution" not in view
        assert view["attempts_used"] == 0
        assert view["attempts_remaining"] == games.HOT_COLD_MAX_ATTEMPTS
        serialized = json.dumps(view)
        assert "Samuel" not in serialized
        assert "I Samuel 1:" not in serialized

        # Invalid guess raises 422 without consuming an attempt.
        with pytest.raises(GameError) as bad_err:
            await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=session.id,
                player=player,
                action="guess",
                payload={"answer": "not-a-book"},
            )
        assert bad_err.value.status_code == 422
        assert (
            engine.game_session_view(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=session.id,
                viewer=player,
            )["attempts_used"]
            == 0
        )

        # Guess 1: Genesis (idx 0) vs target Samuel (idx 7) -> 7 books later, different division.
        res1, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "Genesis"},
        )
        assert not res1.finished
        assert view["attempts_used"] == 1
        assert view["attempts_remaining"] == games.HOT_COLD_MAX_ATTEMPTS - 1
        g1 = view["guesses"][0]
        assert g1["unit"] == "Genesis"
        assert g1["direction"] == "later"
        assert g1["distance"] == 7
        assert g1["same_division"] is False
        assert g1["heat"] == "warm"
        assert "7 books later" in g1["feedback"]
        assert "Nevi'im" not in g1["feedback"]  # never leaks target division when different

        # Duplicate guess (via Hebrew alias) raises 422 without consuming an attempt.
        with pytest.raises(GameError) as dup_err:
            await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=session.id,
                player=player,
                action="guess",
                payload={"answer": "בראשית"},
            )
        assert dup_err.value.status_code == 422
        assert (
            engine.game_session_view(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=session.id,
                viewer=player,
            )["attempts_used"]
            == 1
        )

        # Guess 2: Jeremiah (index 10) vs target Samuel (index 7) -> 3 books earlier, same division.
        res2, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "Jeremiah"},
        )
        assert not res2.finished
        g2 = view["guesses"][1]
        assert g2["direction"] == "earlier"
        assert g2["distance"] == 3
        assert g2["same_division"] is True
        assert g2["heat"] == "hot"
        assert g2["feedback"] == "3 books earlier, same division — Nevi'im"

        # Guess 3: Exact split book + chapter wins with chapter bonus.
        res3, final_view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "I Samuel 1"},
        )
        assert res3.finished
        resolution = final_view["resolution"]
        assert resolution["won"] is True
        assert resolution["chapter_bonus"] is True
        assert resolution["attempts"] == 3
        assert resolution["score"] == pytest.approx(0.7 + games.HOT_COLD_CHAPTER_BONUS)
        assert resolution["unit"] == "Samuel"
        assert resolution["index"] == 7
        assert resolution["division"] == "Nevi'im"
        assert resolution["ref"].startswith("I Samuel 1:")
        assert resolution["url"].startswith("https://www.sefaria.org/I_Samuel.1.")
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


async def test_exhausting_attempts_losses_give_up_and_stats(tmp_path: Path) -> None:
    library = sefaria.library_index({"Psalms": [["בֵּית דָּלֶת הֵא זַיִן"]]})
    storage = engine.storage_open(tmp_path / "stats.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        player = uuid.uuid4()
        await engine.storage_player_create(
            storage, player_id=player, username="reader", password_hash="h"
        )
        registry = engine.registry_create(games.hot_cold_game())
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage, library=library)

        # Round 1: Exhaust all 6 attempts with wrong books -> loss.
        s1, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        wrong_books = ("Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua")
        for idx, book in enumerate(wrong_books, 1):
            result, view = await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=s1.id,
                player=player,
                action="guess",
                payload={"answer": book},
            )
            if idx < games.HOT_COLD_MAX_ATTEMPTS:
                assert not result.finished
            else:
                assert result.finished
                assert view["resolution"]["won"] is False
                assert view["resolution"]["gave_up"] is False
                assert view["resolution"]["attempts"] == games.HOT_COLD_MAX_ATTEMPTS
                assert view["resolution"]["score"] == 0.0
                assert view["resolution"]["unit"] == "Psalms"

        # Round 2: Win in 1 guess (score 1.0).
        s2, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        res2, _ = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=s2.id,
            player=player,
            action="guess",
            payload={"answer": "Tehillim"},
        )
        assert res2.finished

        # Round 3: Win in 3 guesses (score 0.7).
        s3, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        for guess in ("Proverbs", "Job", "Psalms"):
            res3, _ = await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="hot_cold",
                session_id=s3.id,
                player=player,
                action="guess",
                payload={"answer": guess},
            )
        assert res3.finished

        # Round 4: Give up after 1 guess -> loss.
        s4, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=s4.id,
            player=player,
            action="guess",
            payload={"answer": "Ruth"},
        )
        res4, view4 = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=s4.id,
            player=player,
            action="give_up",
            payload={},
        )
        assert res4.finished
        assert view4["resolution"]["won"] is False
        assert view4["resolution"]["gave_up"] is True
        assert view4["resolution"]["attempts"] == 1

        stats = await games.hot_cold_stats(storage, player_id=player, mode="book")
        assert stats["played"] == 4
        assert stats["won"] == 2
        assert stats["score"] == pytest.approx(1.7)
        assert stats["average_turns"] == pytest.approx(2.0)
        assert stats["distribution"] == {"1": 1, "2": 0, "3": 1, "4": 0, "5": 0, "6": 0}

        parasha_stats = await games.hot_cold_stats(storage, player_id=player, mode="parasha")
        assert parasha_stats["played"] == 0
        assert parasha_stats["average_turns"] is None
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


async def test_parasha_mode_and_seeded_determinism(tmp_path: Path) -> None:
    library = sefaria.library_index(RAW_PARASHA)
    storage = engine.storage_open(tmp_path / "parasha.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        p1, p2 = uuid.uuid4(), uuid.uuid4()
        await engine.storage_player_create(storage, player_id=p1, username="p1", password_hash="h")
        await engine.storage_player_create(storage, player_id=p2, username="p2", password_hash="h")
        ctx = GameContext(sefaria=client, storage=storage, library=library)

        # Deterministic across players for the same seed.
        s1 = await games.hot_cold_start(ctx, players=(p1,), mode="parasha", seed="2026-06-01")
        s2 = await games.hot_cold_start(ctx, players=(p2,), mode="parasha", seed="2026-06-01")
        assert s1.verse == s2.verse
        assert s1.unit_name == s2.unit_name

        # Exercise parasha-mode feedback when target is Noach (index 1, Genesis).
        noach_lib = sefaria.library_index(
            {"Genesis": [[], [], [], [], [], [""] * 8 + ["דָּלֶת הֵא וָו זַיִן"]]}
        )
        noach_ctx = GameContext(sefaria=client, storage=storage, library=noach_lib)
        state = await games.hot_cold_start(noach_ctx, players=(p1,), mode="parasha")
        assert state.unit_name == "Noach"

        # Guess Vayera (index 3, Genesis) -> 2 parshiot earlier, same book — Genesis.
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "Vayera"}
        )
        assert not res.finished
        g1 = state.guesses[0]
        assert g1.direction == "earlier"
        assert g1.distance == 2
        assert g1.same_division is True
        assert g1.heat == "burning"
        assert g1.feedback == "2 parshiot earlier, same book — Genesis"

        # Guess Shemot (index 12, Exodus) -> 11 parshiot earlier, different book (not Exodus).
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "Shemot"}
        )
        assert not res.finished
        g2 = state.guesses[1]
        assert g2.direction == "earlier"
        assert g2.distance == 11
        assert g2.same_division is False
        assert g2.feedback == "11 parshiot earlier, different book (not Exodus)"

        # Solve with Hebrew parasha name.
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "פרשת נח"}
        )
        assert res.finished
        view = games.hot_cold_public_view(noach_ctx, state, viewer=p1)
        assert view["resolution"]["won"] is True
        assert view["resolution"]["parasha"] == "Noach"
        assert view["resolution"]["chapter_bonus"] is False
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)
