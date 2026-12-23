"""Where is it from? game plugin conforming to the engine Game contract."""

import collections
import dataclasses
import random
from typing import Any
from uuid import UUID

import engine
import sefaria
from engine import (
    ActionResult,
    Game,
    GameContext,
    GameError,
    GameManifest,
    GameOutcome,
    StorageHandle,
)
from sefaria import Attribution, BilingualText, BookAnswer, Deck, Verse

__all__ = [
    "WHERE_FROM_CHAPTER_BONUS",
    "WHERE_FROM_HINT_COST",
    "WHERE_FROM_MANIFEST",
    "WHERE_FROM_REVIEW_RATE",
    "WhereFromHintCard",
    "WhereFromResolution",
    "WhereFromState",
    "where_from_act",
    "where_from_game",
    "where_from_public_view",
    "where_from_start",
    "where_from_stats",
]

WHERE_FROM_HINT_COST = 0.2
WHERE_FROM_CHAPTER_BONUS = 0.5
WHERE_FROM_REVIEW_RATE = 0.3

WHERE_FROM_MANIFEST = GameManifest(
    id="where_from",
    title="Where is it from?",
    description="Given a single verse, name its book (Tanakh) or its parasha (Torah).",
    modes=("book", "parasha"),
    languages=("he", "en"),
    supports_daily=True,
    min_players=1,
    max_players=1,
)


@dataclasses.dataclass(frozen=True)
class WhereFromHintCard:
    """One revealed progressive hint."""

    label: str
    note: str | None = None
    verse: BilingualText | None = None
    attribution: Attribution | None = None


@dataclasses.dataclass(frozen=True)
class WhereFromResolution:
    """Immutable outcome details attached once the round is resolved."""

    correct: bool
    chapter_bonus: bool
    score: float
    guess: str | None
    gave_up: bool


@dataclasses.dataclass(frozen=True)
class WhereFromState:
    """Immutable state for one round of Where is it from?."""

    player: UUID
    mode: str
    unit_name: str
    verse: Verse
    verse_texts: BilingualText
    hints: tuple[WhereFromHintCard, ...] = ()
    pending_hints: tuple[str, ...] = ("where", "neighbor", "rashi")
    turns: int = 0
    resolution: WhereFromResolution | None = None
    attributions: tuple[Attribution, ...] = ()


def where_from_game() -> Game[WhereFromState]:
    """Return the declarative Game specification for Where is it from?."""
    return Game(
        manifest=WHERE_FROM_MANIFEST,
        start=where_from_start,
        act=where_from_act,
        public_view=where_from_public_view,
        stats=where_from_stats,
    )


async def where_from_start(
    ctx: GameContext,
    *,
    players: tuple[UUID, ...],
    mode: str,
    seed: str | None = None,
) -> WhereFromState:
    """Draw a unique verse and build the initial hidden state."""
    if len(players) != 1:
        raise GameError("Where is it from? is a single-player game.", status_code=422)
    if mode not in WHERE_FROM_MANIFEST.modes:
        raise GameError(f"Unsupported mode {mode!r}.", status_code=422)

    library = await engine.ctx_library(ctx)
    deck = sefaria.deck_build(library, mode)

    if seed is not None:
        rng = engine.ctx_rng(seed, namespace=f"where_from:{mode}")
        review: tuple[str, ...] = ()
        review_rate = 0.0
    else:
        rng = random.Random()
        review = await _recent_miss_units(ctx.storage, player_id=players[0], mode=mode)
        review_rate = WHERE_FROM_REVIEW_RATE

    unit_name, verse = sefaria.deck_draw(deck, rng=rng, review=review, review_rate=review_rate)
    attributions = tuple(
        attr
        for attr in (library.hebrew_attribution, library.english_attribution)
        if attr is not None
    )
    return WhereFromState(
        player=players[0],
        mode=mode,
        unit_name=unit_name,
        verse=verse,
        verse_texts=sefaria.deck_texts(deck, verse),
        attributions=attributions,
    )


async def where_from_act(
    ctx: GameContext,
    state: WhereFromState,
    *,
    player: UUID,
    action: str,
    payload: dict[str, Any],
) -> tuple[WhereFromState, ActionResult]:
    """Process ``hint``, ``guess``, or ``give_up`` and return ``(new_state, result)``."""
    if player != state.player:
        raise GameError("You are not a participant in this session.", status_code=403)
    if state.resolution is not None:
        raise GameError("This round is already finished.", status_code=422)

    if action == "hint":
        return await _apply_hint(ctx, state)
    if action == "guess":
        return _apply_guess(state, payload)
    if action == "give_up":
        return _resolve(state, parsed=None, gave_up=True)
    raise GameError(f"Unknown action {action!r}.", status_code=422)


def where_from_public_view(
    ctx: GameContext,
    state: WhereFromState,
    *,
    viewer: UUID,
) -> dict[str, Any]:
    """Project only what ``viewer`` may see; hidden target never leaks before resolution."""
    view: dict[str, Any] = {
        "mode": state.mode,
        "finished": state.resolution is not None,
        "verse": _bilingual_to_dict(state.verse_texts),
        "hints": [_hint_to_dict(hint) for hint in state.hints],
        "more_hints": state.resolution is None and bool(state.pending_hints),
        "attributions": [sefaria.attribution_to_dict(attr) for attr in state.attributions],
    }
    if state.resolution is not None:
        res = state.resolution
        view["resolution"] = {
            "correct": res.correct,
            "chapter_bonus": res.chapter_bonus,
            "score": res.score,
            "ref": state.verse.ref,
            "parasha": state.unit_name if state.mode == "parasha" else None,
            "url": sefaria.sefaria_ref_url(
                state.verse.book,
                state.verse.chapter,
                state.verse.number,
            ),
        }
    return view


async def where_from_stats(
    storage: StorageHandle,
    *,
    player_id: UUID,
    mode: str,
) -> dict[str, Any]:
    """Aggregate accuracy, total score, and top confusions for ``player_id`` and ``mode``."""
    rows = await engine.storage_results_query(
        storage,
        player_id=player_id,
        game=WHERE_FROM_MANIFEST.id,
        mode=mode,
    )
    played = len(rows)
    correct = sum(1 for row in rows if row.won)
    total_score = sum(row.score for row in rows)
    confusion_counts: collections.Counter[tuple[str, str]] = collections.Counter()
    for row in rows:
        if row.won:
            continue
        book = row.details.get("book")
        guess = row.details.get("guess")
        if isinstance(book, str) and isinstance(guess, str) and guess:
            confusion_counts[(book, guess)] += 1

    top_confusions = sorted(
        confusion_counts.items(),
        key=lambda item: (-item[1], item[0][0], item[0][1]),
    )[:8]
    return {
        "played": played,
        "correct": correct,
        "score": round(total_score, 1),
        "confusions": [
            {"book": book, "guess": guess, "count": count}
            for (book, guess), count in top_confusions
        ],
    }


async def _apply_hint(
    ctx: GameContext,
    state: WhereFromState,
) -> tuple[WhereFromState, ActionResult]:
    pending = list(state.pending_hints)
    hints = list(state.hints)
    revealed: WhereFromHintCard | None = None

    while pending:
        kind = pending.pop(0)
        if kind == "where":
            if state.mode == "book":
                revealed = WhereFromHintCard(
                    label="Section", note=sefaria.book_section(state.verse.book)
                )
            else:
                revealed = WhereFromHintCard(label="Chumash", note=state.verse.book)
            break
        if kind == "neighbor":
            library = await engine.ctx_library(ctx)
            deck = sefaria.deck_build(library, state.mode)
            neighbor = _neighbor_verse(deck, state.unit_name, state.verse)
            if neighbor is None:
                continue
            label, other = neighbor
            revealed = WhereFromHintCard(label=label, verse=sefaria.deck_texts(deck, other))
            break
        if kind == "rashi":
            rashi = await sefaria.sefaria_rashi_fetch(ctx.sefaria, state.verse)
            if rashi is None:
                continue
            rashi_text, attr = rashi
            revealed = WhereFromHintCard(
                label="Rashi on this verse",
                verse=BilingualText(he=rashi_text, en=None),
                attribution=attr,
            )
            break

    events: tuple[dict[str, Any], ...] = ()
    if revealed is not None:
        hints.append(revealed)
        events = ({"type": "hint_revealed", "label": revealed.label},)

    new_state = dataclasses.replace(
        state,
        hints=tuple(hints),
        pending_hints=tuple(pending),
        turns=state.turns + 1,
    )
    return new_state, ActionResult(finished=False, events=events)


def _apply_guess(
    state: WhereFromState,
    payload: dict[str, Any],
) -> tuple[WhereFromState, ActionResult]:
    raw_answer = payload.get("answer")
    if not isinstance(raw_answer, str) or not raw_answer.strip():
        raise GameError("Please enter an answer.", status_code=422)

    if state.mode == "parasha":
        parasha = sefaria.parasha_parse(raw_answer)
        if parasha is None:
            raise GameError("No parasha recognized. Try e.g. 'Noach'.", status_code=422)
        return _resolve(state, parsed=BookAnswer(book=parasha), gave_up=False)

    parsed = sefaria.book_parse(raw_answer)
    if parsed is None:
        raise GameError(
            "No book recognized. Try e.g. 'Shmuel' or 'Isaiah 6'.",
            status_code=422,
        )
    return _resolve(state, parsed=parsed, gave_up=False)


def _resolve(
    state: WhereFromState,
    *,
    parsed: BookAnswer | None,
    gave_up: bool,
) -> tuple[WhereFromState, ActionResult]:
    correct = parsed is not None and parsed.book == state.unit_name
    chapter_bonus = (
        correct
        and state.mode == "book"
        and parsed is not None
        and sefaria.book_chapter_matches(parsed, state.verse)
    )
    score = 0.0
    if correct:
        score = max(0.0, 1.0 - WHERE_FROM_HINT_COST * len(state.hints))
        if chapter_bonus:
            score += WHERE_FROM_CHAPTER_BONUS
    rounded_score = round(score, 1)

    resolution = WhereFromResolution(
        correct=correct,
        chapter_bonus=chapter_bonus,
        score=rounded_score,
        guess=parsed.book if parsed is not None else None,
        gave_up=gave_up,
    )
    turns = state.turns + 1
    new_state = dataclasses.replace(
        state,
        pending_hints=(),
        turns=turns,
        resolution=resolution,
    )
    outcome = GameOutcome(
        player_id=state.player,
        won=correct,
        score=rounded_score,
        turns=turns,
        details={
            "ref": state.verse.ref,
            "book": state.unit_name,
            "guess": resolution.guess,
            "hints": len(state.hints),
            "chapter_bonus": chapter_bonus,
            "gave_up": gave_up,
        },
    )
    event = {
        "type": "resolved",
        "correct": correct,
        "chapter_bonus": chapter_bonus,
        "score": rounded_score,
        "gave_up": gave_up,
    }
    return new_state, ActionResult(
        finished=True,
        events=(event,),
        outcomes=(outcome,),
    )


async def _recent_miss_units(
    storage: StorageHandle,
    *,
    player_id: UUID,
    mode: str,
) -> tuple[str, ...]:
    rows = await engine.storage_results_query(
        storage,
        player_id=player_id,
        game=WHERE_FROM_MANIFEST.id,
        mode=mode,
    )
    units: list[str] = []
    misses_seen = 0
    for row in rows:
        if row.won:
            continue
        misses_seen += 1
        for key in ("book", "guess"):
            val = row.details.get(key)
            if isinstance(val, str) and val:
                units.append(val)
        if misses_seen >= 20:
            break
    return tuple(units)


def _neighbor_verse(deck: Deck, unit_name: str, verse: Verse) -> tuple[str, Verse] | None:
    """Return an adjacent verse from the same unit so the hint cannot mislead."""
    verses = deck.units[unit_name]
    if len(verses) < 2:
        return None
    idx = verses.index(verse)
    if idx + 1 < len(verses):
        return "The following verse", verses[idx + 1]
    return "The preceding verse", verses[idx - 1]


def _bilingual_to_dict(text: BilingualText) -> dict[str, str | None]:
    return {"he": text.he, "en": text.en}


def _hint_to_dict(hint: WhereFromHintCard) -> dict[str, Any]:
    data: dict[str, Any] = {"label": hint.label}
    if hint.note is not None:
        data["note"] = hint.note
    if hint.verse is not None:
        data["verse"] = _bilingual_to_dict(hint.verse)
    if hint.attribution is not None:
        data["attribution"] = sefaria.attribution_to_dict(hint.attribution)
    return data
