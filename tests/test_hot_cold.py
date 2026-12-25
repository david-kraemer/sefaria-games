"""Offline domain tests for the hot_cold (Hot-or-Cold Tanakh) game plugin."""

import dataclasses
import json
import uuid
from pathlib import Path
from typing import Any

import engine
import games
import games.hot_cold.scroll as hc_scroll
import httpx
import pytest
import sefaria
from engine import GameContext, GameError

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

LEAKED_GUESS_KEYS = {"distance", "direction", "same_division"}


def test_scroll_positions_divisions_heat_trend_and_mode_validation() -> None:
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

    # Divisions are frozen records partitioning the full scroll contiguously with bilingual labels.
    book_divs = hc_scroll.scroll_divisions_meta("book")
    assert all(isinstance(d, hc_scroll.ScrollDivision) for d in book_divs)
    assert [d.name for d in book_divs] == ["Torah", "Nevi'im", "Ketuvim"]
    assert [d.label.he for d in book_divs] == ["תורה", "נביאים", "כתובים"]
    assert sum(d.count for d in book_divs) == 36
    with pytest.raises(dataclasses.FrozenInstanceError):
        bad_div: Any = book_divs[0]
        bad_div.count = 99

    parasha_divs = hc_scroll.scroll_divisions_meta("parasha")
    assert [d.name for d in parasha_divs] == [
        "Genesis",
        "Exodus",
        "Leviticus",
        "Numbers",
        "Deuteronomy",
    ]
    assert [d.label.he for d in parasha_divs] == ["בראשית", "שמות", "ויקרא", "במדבר", "דברים"]
    assert sum(d.count for d in parasha_divs) == 54

    # Heat tiers are monotonic with distance and cover every tier.
    heat_rank = {"exact": 0, "burning": 1, "hot": 2, "warm": 3, "cold": 4, "freezing": 5}
    for total in (36, 54):
        tiers = [hc_scroll.scroll_heat(d, total) for d in range(total)]
        ranks = [heat_rank[t] for t in tiers]
        assert ranks == sorted(ranks)
        assert set(tiers) == set(heat_rank)

    # Trend compares unsigned distances without revealing numbers.
    assert hc_scroll.scroll_trend(5, None) is None
    assert hc_scroll.scroll_trend(0, 5) is None
    assert hc_scroll.scroll_trend(2, 5) == "warmer"
    assert hc_scroll.scroll_trend(8, 5) == "colder"
    assert hc_scroll.scroll_trend(5, 5) == "same"

    # Unknown scroll mode fails fast instead of silently falling back to "book".
    bad_mode: Any = "talmud"
    with pytest.raises(ValueError, match="Unsupported scroll mode"):
        hc_scroll.scroll_order(bad_mode)
    with pytest.raises(ValueError, match="Unsupported scroll mode"):
        hc_scroll.scroll_division(bad_mode, "Genesis")
    with pytest.raises(ValueError, match="Unsupported scroll mode"):
        hc_scroll.scroll_feedback_text(bad_mode, heat="warm")


async def test_multi_turn_heat_trend_secrecy_chapter_bonus_and_validation(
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

        # Guess 1: Genesis (idx 0) vs target Samuel (idx 7) -> warm, no trend yet, no numeric leak.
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
        assert g1["unit_label"] == {"he": "בראשית", "en": "Genesis"}
        assert g1["heat"] == "warm"
        assert g1["heat_label"] == {"he": "חמים", "en": "Warm"}
        assert g1["trend"] is None
        assert g1["feedback"] == "Warm — in the neighborhood"
        assert g1["feedback_bilingual"] == {
            "he": "חמים — באזור",
            "en": "Warm — in the neighborhood",
        }
        assert LEAKED_GUESS_KEYS.isdisjoint(g1)
        assert LEAKED_GUESS_KEYS.isdisjoint(res1.events[0])
        assert not any(ch.isdigit() for ch in g1["feedback"])
        assert "Nevi'im" not in g1["feedback"]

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

        # Guess 2: Judges (idx 6, dist 1 from Samuel idx 7) -> burning + warmer.
        res2, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "Judges"},
        )
        assert not res2.finished
        g2 = view["guesses"][1]
        assert g2["heat"] == "burning"
        assert g2["heat_label"] == {"he": "לוהט", "en": "Burning"}
        assert g2["trend"] == "warmer"
        assert g2["feedback"] == "Burning — warmer"
        assert g2["feedback_bilingual"] == {"he": "לוהט — חם יותר", "en": "Burning — warmer"}
        assert LEAKED_GUESS_KEYS.isdisjoint(g2)
        assert LEAKED_GUESS_KEYS.isdisjoint(res2.events[0])

        # Guess 3: Kings (idx 8, dist 1 from Samuel idx 7) -> burning + same distance.
        res3, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "Kings"},
        )
        assert not res3.finished
        g3 = view["guesses"][2]
        assert g3["heat"] == "burning"
        assert g3["trend"] == "same"
        assert g3["feedback"] == "Burning — same distance"
        assert g3["feedback_bilingual"]["he"] == "לוהט — אותו מרחק"

        # Guess 4: Psalms (idx 24, dist 17 from Samuel idx 7) -> cold + colder.
        res4, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "Psalms"},
        )
        assert not res4.finished
        g4 = view["guesses"][3]
        assert g4["heat"] == "cold"
        assert g4["trend"] == "colder"
        assert g4["feedback"] == "Cold — colder"
        assert g4["feedback_bilingual"]["he"] == "קר — קר יותר"
        assert LEAKED_GUESS_KEYS.isdisjoint(g4)

        # Guess 5: Exact split book + chapter wins with chapter bonus and emits both events.
        res5, final_view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="hot_cold",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "I Samuel 1"},
        )
        assert res5.finished
        assert [e["type"] for e in res5.events] == ["guess_recorded", "resolved"]
        assert LEAKED_GUESS_KEYS.isdisjoint(res5.events[0])
        g5 = final_view["guesses"][4]
        assert g5["heat"] == "exact"
        assert g5["heat_label"] == {"he": "מדויק", "en": "Exact"}
        assert g5["trend"] is None
        assert g5["feedback"] == "Exact book and chapter!"
        assert g5["feedback_bilingual"]["he"] == "ספר ופרק מדויקים!"
        assert LEAKED_GUESS_KEYS.isdisjoint(g5)
        resolution = final_view["resolution"]
        assert resolution["won"] is True
        assert resolution["chapter_bonus"] is True
        assert resolution["attempts"] == 5
        assert resolution["score"] == pytest.approx(0.4 + games.HOT_COLD_CHAPTER_BONUS)
        assert resolution["unit"] == "Samuel"
        assert resolution["unit_label"] == {"he": "שמואל", "en": "Samuel"}
        assert resolution["index"] == 7
        assert resolution["division"] == "Nevi'im"
        assert resolution["division_label"] == {"he": "נביאים", "en": "Nevi'im"}
        assert resolution["ref"].startswith("I Samuel 1:")
        assert resolution["ref_he"].startswith("שמואל א 1:")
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

        # Round 1: Exhaust all 6 attempts with wrong books -> loss (emits guess_recorded+resolved).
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
                assert [e["type"] for e in result.events] == ["guess_recorded", "resolved"]
                assert view["resolution"]["won"] is False
                assert view["resolution"]["gave_up"] is False
                assert view["resolution"]["attempts"] == games.HOT_COLD_MAX_ATTEMPTS
                assert view["resolution"]["score"] == 0.0
                assert view["resolution"]["unit"] == "Psalms"

        # Round 2: Win in 1 guess (score 1.0, exact book feedback).
        s2, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        res2, view2 = await engine.game_session_act(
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
        assert view2["guesses"][0]["feedback"] == "Exact book!"

        # Round 3: Win on 6th attempt (score 0.25).
        s3, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
        )
        for guess in ("Proverbs", "Job", "Ruth", "Esther", "Daniel", "Psalms"):
            res3, view3 = await engine.game_session_act(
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
        assert view3["resolution"]["won"] is True
        assert view3["resolution"]["attempts"] == 6
        assert view3["resolution"]["score"] == pytest.approx(0.25)

        # Round 4: Immediate 0-guess give_up -> loss.
        s4, _ = await engine.game_session_start(
            registry, store, ctx, game_id="hot_cold", players=(player,), mode="book"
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
        assert [e["type"] for e in res4.events] == ["resolved"]
        assert view4["resolution"]["won"] is False
        assert view4["resolution"]["gave_up"] is True
        assert view4["resolution"]["attempts"] == 0

        stats = await games.hot_cold_stats(storage, player_id=player, mode="book")
        assert stats["played"] == 4
        assert stats["won"] == 2
        assert stats["score"] == pytest.approx(1.25)
        assert stats["average_turns"] == pytest.approx(3.5)
        assert stats["distribution"] == {"1": 1, "2": 0, "3": 0, "4": 0, "5": 0, "6": 1}

        parasha_stats = await games.hot_cold_stats(storage, player_id=player, mode="parasha")
        assert parasha_stats["played"] == 0
        assert parasha_stats["average_turns"] is None
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


async def test_authorization_split_book_edges_and_finished_guards(tmp_path: Path) -> None:
    storage = engine.storage_open(tmp_path / "edges.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        owner = uuid.uuid4()
        intruder = uuid.uuid4()

        # Cross-part duplicate rejection ("I Samuel" then "II Samuel") when target is Psalms.
        psalms_lib = sefaria.library_index({"Psalms": [["בֵּית דָּלֶת הֵא זַיִן"]]})
        ctx = GameContext(sefaria=client, storage=storage, library=psalms_lib)
        state = await games.hot_cold_start(ctx, players=(owner,), mode="book")

        # Non-participant gets 403.
        with pytest.raises(GameError) as auth_err:
            await games.hot_cold_act(
                ctx, state, player=intruder, action="guess", payload={"answer": "Genesis"}
            )
        assert auth_err.value.status_code == 403

        # Unknown action gets 422.
        with pytest.raises(GameError) as action_err:
            await games.hot_cold_act(ctx, state, player=owner, action="hint", payload={})
        assert action_err.value.status_code == 422

        # Guessing I Samuel then II Samuel rejects the duplicate family without consuming a turn.
        state, _ = await games.hot_cold_act(
            ctx, state, player=owner, action="guess", payload={"answer": "I Samuel"}
        )
        assert len(state.guesses) == 1
        with pytest.raises(GameError) as dup_part_err:
            await games.hot_cold_act(
                ctx, state, player=owner, action="guess", payload={"answer": "II Samuel"}
            )
        assert dup_part_err.value.status_code == 422
        assert len(state.guesses) == 1

        # Acting on an already-finished state gets 422.
        finished_state, _ = await games.hot_cold_act(
            ctx, state, player=owner, action="give_up", payload={}
        )
        with pytest.raises(GameError) as done_err:
            await games.hot_cold_act(
                ctx, finished_state, player=owner, action="guess", payload={"answer": "Psalms"}
            )
        assert done_err.value.status_code == 422

        # Split-book negative chapter_bonus: "II Samuel 1" and "Samuel 1" for I Samuel 1:1
        # both win on book family without awarding the chapter bonus.
        sam_lib = sefaria.library_index({"I Samuel": [["טֵית יוֹד כָּף לָמֶד"]]})
        sam_ctx = GameContext(sefaria=client, storage=storage, library=sam_lib)
        for answer in ("II Samuel 1", "Samuel 1"):
            s = await games.hot_cold_start(sam_ctx, players=(owner,), mode="book")
            done_s, res = await games.hot_cold_act(
                sam_ctx, s, player=owner, action="guess", payload={"answer": answer}
            )
            assert res.finished
            assert done_s.resolution is not None
            assert done_s.resolution.won is True
            assert done_s.resolution.chapter_bonus is False
            assert done_s.resolution.score == pytest.approx(1.0)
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

        # Exercise parasha-mode heat + trend when target is Noach (index 1, Genesis).
        noach_lib = sefaria.library_index(
            {"Genesis": [[], [], [], [], [], [""] * 8 + ["דָּלֶת הֵא וָו זַיִן"]]}
        )
        noach_ctx = GameContext(sefaria=client, storage=storage, library=noach_lib)
        state = await games.hot_cold_start(noach_ctx, players=(p1,), mode="parasha")
        assert state.unit_name == "Noach"

        # Guess Lech Lecha (index 2, dist 1) -> burning, initial cue (no trend).
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "Lech Lecha"}
        )
        assert not res.finished
        g1 = state.guesses[0]
        assert g1.heat == "burning"
        assert g1.trend is None
        assert g1.feedback == "Burning — very close"

        # Guess Shemot (index 12, dist 11) -> warm, colder than Lech Lecha.
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "Shemot"}
        )
        assert not res.finished
        g2 = state.guesses[1]
        assert g2.heat == "warm"
        assert g2.trend == "colder"
        assert g2.feedback == "Warm — colder"

        # Solve with Hebrew parasha name.
        state, res = await games.hot_cold_act(
            noach_ctx, state, player=p1, action="guess", payload={"answer": "פרשת נח"}
        )
        assert res.finished
        view = games.hot_cold_public_view(noach_ctx, state, viewer=p1)
        assert view["guesses"][2]["feedback"] == "Exact parasha!"
        assert view["guesses"][2]["feedback_bilingual"]["he"] == "פרשה מדויקת!"
        assert view["guesses"][2]["unit_label"] == {"he": "נח", "en": "Noach"}
        assert LEAKED_GUESS_KEYS.isdisjoint(view["guesses"][2])
        assert view["resolution"]["won"] is True
        assert view["resolution"]["parasha"] == "Noach"
        assert view["resolution"]["unit_label"] == {"he": "נח", "en": "Noach"}
        assert view["resolution"]["division_label"] == {"he": "בראשית", "en": "Genesis"}
        assert view["resolution"]["ref_he"] == "בראשית 6:9"
        assert view["resolution"]["chapter_bonus"] is False
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)
