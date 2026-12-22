"""Offline domain tests for the where_from game plugin."""

import random
import uuid
from pathlib import Path

import engine
import games
import games.where_from.deck as wf_deck
import games.where_from.parse as wf_parse
import games.where_from.parshiot as wf_parshiot
import httpx
import pytest
import sefaria
from engine import GameContext, GameError, GameOutcome
from games.where_from.parse import BookAnswer

RAW = {
    "I Samuel": [["אָלֶף בֵּית גִּימֶל דָּלֶת", "הֵא זַיִן חֵית"]],
    "II Samuel": [["אָלֶף בֵּית גִּימֶל", "טֵית כָּף לָמֶד"]],
    "Psalms": [["מֵם נוּן סָמֶךְ עַיִן פֵּא צָדִי קוֹף", "רֵישׁ שִׁין תָּו"]],
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Shmuel", BookAnswer("Samuel")),
        ("II Kings 4", BookAnswer("Kings", 2, 4)),
        ("shmuel b 12", BookAnswer("Samuel", 2, 12)),
        ("שמואל ב יב", BookAnswer("Samuel", 2, 12)),
        ("תהלים כג", BookAnswer("Psalms", None, 23)),
        ("Song of Songs 2", BookAnswer("Song of Songs", None, 2)),
        ("שיר השירים", BookAnswer("Song of Songs")),
        ("job", BookAnswer("Job")),
        ("joel", BookAnswer("Joel")),
        ("banana", None),
        ("job or joel", None),
    ],
)
def test_book_parse(text: str, expected: BookAnswer | None) -> None:
    assert wf_parse.book_parse(text) == expected


def test_every_canonical_book_parses_to_its_family() -> None:
    for book in sefaria.CHAPTERS:
        family = wf_parse.book_family(book)
        parsed = wf_parse.book_parse(family)
        assert parsed is not None
        assert parsed.book == family


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("parashat ki tisa", "Ki Tisa"),
        ("פרשת לך־לך", "Lech Lecha"),
        ("Behaalotcha", "Beha'alotcha"),
        ("shoftim", "Shoftim"),
        ("bo", "Bo"),
        ("genesis", None),
    ],
)
def test_parasha_parse(text: str, expected: str | None) -> None:
    assert wf_parse.parasha_parse(text) == expected


def test_parshiot_partition_the_torah() -> None:
    raw = {
        book: [["א ב ג"] * 60 for _ in range(sefaria.CHAPTERS[book])]
        for book in sefaria.TANAKH_SECTIONS["Torah"]
    }
    library = sefaria.library_index(raw)
    units = wf_deck.parasha_units(library)
    assert len(units) == len(wf_parshiot.PARSHIOT) == 54
    assert sum(len(v) for v in units.values()) == sum(len(v) for v in library.verses.values())


def test_uniqueness_ignores_plene_spelling_and_split_part() -> None:
    library = sefaria.library_index(RAW | {"Job": [["אלף בת גמל דלת"]]})
    deck = wf_deck.deck_build(library, "book")
    first = library.verses["I Samuel"][0]
    second = library.verses["II Samuel"][1]
    assert not wf_deck.deck_is_unique(deck, "Samuel", first)
    assert wf_deck.deck_is_unique(deck, "Samuel", second)


def test_identical_english_gloss_is_rejected() -> None:
    library = sefaria.library_index(RAW, {"I Samuel": [["Same."]], "Psalms": [["Same!"]]})
    deck = wf_deck.deck_build(library, "book")
    verse = library.verses["I Samuel"][0]
    assert not wf_deck.deck_is_unique(deck, "Samuel", verse)
    assert wf_deck.deck_texts(deck, verse).en == "Same."


def test_review_miss_weighting_prefers_missed_units() -> None:
    library = sefaria.library_index(RAW)
    deck = wf_deck.deck_build(library, "book")
    rng = random.Random(42)
    for _ in range(20):
        unit_name, _ = wf_deck.deck_draw(deck, rng=rng, review=("Psalms",), review_rate=1.0)
        assert unit_name == "Psalms"


async def test_seeded_start_is_deterministic_regardless_of_player_history(tmp_path: Path) -> None:
    library = sefaria.library_index(RAW)
    storage = engine.storage_open(tmp_path / "game.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        p1, p2 = uuid.uuid4(), uuid.uuid4()
        await engine.storage_player_create(storage, player_id=p1, username="p1", password_hash="h")
        await engine.storage_player_create(storage, player_id=p2, username="p2", password_hash="h")
        # Give p1 heavy miss history on Psalms; p2 has none.
        for _ in range(10):
            await engine.storage_result_record(
                storage,
                game="where_from",
                mode="book",
                seed=None,
                outcome=GameOutcome(
                    player_id=p1,
                    won=False,
                    score=0.0,
                    turns=1,
                    details={"book": "Psalms", "guess": "Samuel"},
                ),
            )

        ctx = GameContext(sefaria=client, storage=storage, library=library)
        s1 = await games.where_from_start(ctx, players=(p1,), mode="book", seed="2026-05-10")
        s2 = await games.where_from_start(ctx, players=(p2,), mode="book", seed="2026-05-10")
        assert s1.verse == s2.verse
        assert s1.unit_name == s2.unit_name
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


async def test_secrecy_hints_chapter_bonus_and_confusions(tmp_path: Path) -> None:
    library = sefaria.library_index(RAW)
    storage = engine.storage_open(tmp_path / "game.db")
    client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    try:
        player = uuid.uuid4()
        await engine.storage_player_create(
            storage, player_id=player, username="scholar", password_hash="h"
        )
        registry = engine.registry_create(games.where_from_game())
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage, library=library)

        session, view = await engine.game_session_start(
            registry, store, ctx, game_id="where_from", players=(player,), mode="book", seed="s1"
        )
        # Unresolved view must never leak the answer or ref.
        assert view["finished"] is False
        assert "resolution" not in view
        assert set(view) == {"mode", "finished", "verse", "hints", "more_hints", "attributions"}

        # Exhaust hints: Section + neighbor; Rashi is 404 so skipped at no charge.
        while view["more_hints"]:
            _, view = await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="where_from",
                session_id=session.id,
                player=player,
                action="hint",
                payload={},
            )
        assert "Rashi on this verse" not in [h["label"] for h in view["hints"]]
        hint_count = len(view["hints"])

        # Invalid guess raises 422 without ending session.
        with pytest.raises(GameError) as err:
            await engine.game_session_act(
                registry,
                store,
                ctx,
                game_id="where_from",
                session_id=session.id,
                player=player,
                action="guess",
                payload={"answer": "???"},
            )
        assert err.value.status_code == 422

        # Exact split-book + chapter guess awards chapter bonus.
        live = engine.session_get(store, session.id)
        assert live is not None
        verse = live.state.verse
        exact_guess = f"{verse.book} {verse.chapter}"
        result, final_view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": exact_guess},
        )
        assert result.finished
        res = final_view["resolution"]
        assert res["correct"] is True
        assert res["chapter_bonus"] is True
        assert res["score"] == pytest.approx(round(max(0.0, 1.0 - 0.2 * hint_count) + 0.5, 1))
        assert res["ref"] == verse.ref
        assert res["url"].startswith("https://www.sefaria.org/")

        # Play a miss to check confusion stats.
        session2, _ = await engine.game_session_start(
            registry, store, ctx, game_id="where_from", players=(player,), mode="book", seed="s1"
        )
        live2 = engine.session_get(store, session2.id)
        assert live2 is not None
        wrong_book = "Job" if live2.state.unit_name != "Job" else "Ruth"
        await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session2.id,
            player=player,
            action="guess",
            payload={"answer": wrong_book},
        )

        book_stats = await games.where_from_stats(storage, player_id=player, mode="book")
        parasha_stats = await games.where_from_stats(storage, player_id=player, mode="parasha")
        assert book_stats["played"] == 2
        assert book_stats["correct"] == 1
        assert book_stats["confusions"] == [
            {"book": live2.state.unit_name, "guess": wrong_book, "count": 1}
        ]
        assert parasha_stats["played"] == 0
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)


async def test_parasha_mode_and_rashi_hint_attribution(tmp_path: Path) -> None:
    library = sefaria.library_index({"Genesis": [["אָלֶף בֵּית גִּימֶל", "דָּלֶת הֵא וָו"]]})
    storage = engine.storage_open(tmp_path / "parasha.db")

    def rashi_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "versions": [
                    {
                        "versionTitle": "Rashi on Torah",
                        "license": "CC-BY",
                        "text": ["<b>פֵּירוּשׁ רַשִׁ״י</b>"],
                    }
                ]
            },
        )

    client = sefaria.sefaria_client_create(transport=httpx.MockTransport(rashi_handler))
    try:
        player = uuid.uuid4()
        await engine.storage_player_create(
            storage, player_id=player, username="torah", password_hash="h"
        )
        registry = engine.registry_create(games.where_from_game())
        store = engine.session_store_create()
        ctx = GameContext(sefaria=client, storage=storage, library=library)

        session, view = await engine.game_session_start(
            registry, store, ctx, game_id="where_from", players=(player,), mode="parasha"
        )
        # Hint 1: Chumash
        _, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session.id,
            player=player,
            action="hint",
            payload={},
        )
        assert view["hints"][0] == {"label": "Chumash", "note": "Genesis"}
        # Hint 2: Neighbor, Hint 3: Rashi with attribution
        _, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session.id,
            player=player,
            action="hint",
            payload={},
        )
        _, view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session.id,
            player=player,
            action="hint",
            payload={},
        )
        assert view["hints"][2]["label"] == "Rashi on this verse"
        assert view["hints"][2]["attribution"]["license"] == "CC-BY"
        assert view["more_hints"] is False

        result, final_view = await engine.game_session_act(
            registry,
            store,
            ctx,
            game_id="where_from",
            session_id=session.id,
            player=player,
            action="guess",
            payload={"answer": "bereishit"},
        )
        assert result.finished
        assert final_view["resolution"]["correct"] is True
        assert final_view["resolution"]["parasha"] == "Bereshit"
        assert final_view["resolution"]["chapter_bonus"] is False
    finally:
        await sefaria.sefaria_client_close(client)
        engine.storage_close(storage)
