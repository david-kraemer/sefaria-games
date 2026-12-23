"""Hot-or-Cold Tanakh (Scroll Deduction) game plugin conforming to the engine Game contract."""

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
from sefaria import Attribution, BilingualText, BookAnswer, Verse

from .scroll import (
    scroll_division,
    scroll_divisions_meta,
    scroll_feedback_text,
    scroll_heat,
    scroll_order,
    scroll_position,
)

__all__ = [
    "HOT_COLD_CHAPTER_BONUS",
    "HOT_COLD_MANIFEST",
    "HOT_COLD_MAX_ATTEMPTS",
    "HotColdGuess",
    "HotColdResolution",
    "HotColdState",
    "hot_cold_act",
    "hot_cold_game",
    "hot_cold_public_view",
    "hot_cold_start",
    "hot_cold_stats",
]

HOT_COLD_MAX_ATTEMPTS = 6
HOT_COLD_CHAPTER_BONUS = 0.5

HOT_COLD_MANIFEST = GameManifest(
    id="hot_cold",
    title="Hot-or-Cold Tanakh",
    description=(
        "Locate a verse on the Tanakh or Torah scroll using directional hot-or-cold feedback."
    ),
    modes=("book", "parasha"),
    languages=("he", "en"),
    supports_daily=True,
    min_players=1,
    max_players=1,
)


@dataclasses.dataclass(frozen=True)
class HotColdGuess:
    """One plotted guess on the canonical scroll with directional and heat feedback."""

    unit: str
    index: int
    total_units: int
    position: float
    division: str
    direction: str
    distance: int
    same_division: bool
    heat: str
    feedback: str


@dataclasses.dataclass(frozen=True)
class HotColdResolution:
    """Immutable outcome details attached once the round is resolved."""

    won: bool
    chapter_bonus: bool
    score: float
    attempts: int
    gave_up: bool


@dataclasses.dataclass(frozen=True)
class HotColdState:
    """Immutable state for one round of Hot-or-Cold Tanakh."""

    player: UUID
    mode: str
    unit_name: str
    verse: Verse
    verse_texts: BilingualText
    max_attempts: int = HOT_COLD_MAX_ATTEMPTS
    guesses: tuple[HotColdGuess, ...] = ()
    turns: int = 0
    resolution: HotColdResolution | None = None
    attributions: tuple[Attribution, ...] = ()


def hot_cold_game() -> Game[HotColdState]:
    """Return the declarative Game specification for Hot-or-Cold Tanakh."""
    return Game(
        manifest=HOT_COLD_MANIFEST,
        start=hot_cold_start,
        act=hot_cold_act,
        public_view=hot_cold_public_view,
        stats=hot_cold_stats,
    )


async def hot_cold_start(
    ctx: GameContext,
    *,
    players: tuple[UUID, ...],
    mode: str,
    seed: str | None = None,
) -> HotColdState:
    """Draw a unique verse and build the initial hidden state."""
    if len(players) != 1:
        raise GameError("Hot-or-Cold Tanakh is a single-player game.", status_code=422)
    if mode not in HOT_COLD_MANIFEST.modes:
        raise GameError(f"Unsupported mode {mode!r}.", status_code=422)

    library = await engine.ctx_library(ctx)
    deck = sefaria.deck_build(library, mode)
    rng = (
        engine.ctx_rng(seed, namespace=f"hot_cold:{mode}") if seed is not None else random.Random()
    )
    unit_name, verse = sefaria.deck_draw(deck, rng=rng)
    attributions = tuple(
        attr
        for attr in (library.hebrew_attribution, library.english_attribution)
        if attr is not None
    )
    return HotColdState(
        player=players[0],
        mode=mode,
        unit_name=unit_name,
        verse=verse,
        verse_texts=sefaria.deck_texts(deck, verse),
        attributions=attributions,
    )


async def hot_cold_act(
    ctx: GameContext,
    state: HotColdState,
    *,
    player: UUID,
    action: str,
    payload: dict[str, Any],
) -> tuple[HotColdState, ActionResult]:
    """Process ``guess`` or ``give_up`` and return ``(new_state, result)``."""
    if player != state.player:
        raise GameError("You are not a participant in this session.", status_code=403)
    if state.resolution is not None:
        raise GameError("This round is already finished.", status_code=422)

    if action == "guess":
        return _apply_guess(state, payload)
    if action == "give_up":
        return _resolve(state, guesses=state.guesses, won=False, chapter_bonus=False, gave_up=True)
    raise GameError(f"Unknown action {action!r}.", status_code=422)


def hot_cold_public_view(
    ctx: GameContext,
    state: HotColdState,
    *,
    viewer: UUID,
) -> dict[str, Any]:
    """Project only what ``viewer`` may see; hidden target never leaks before resolution."""
    total_units = len(scroll_order(state.mode))
    attempts_used = len(state.guesses)
    view: dict[str, Any] = {
        "mode": state.mode,
        "finished": state.resolution is not None,
        "verse": {"he": state.verse_texts.he, "en": state.verse_texts.en},
        "max_attempts": state.max_attempts,
        "attempts_used": attempts_used,
        "attempts_remaining": max(0, state.max_attempts - attempts_used),
        "total_units": total_units,
        "divisions": list(scroll_divisions_meta(state.mode)),
        "guesses": [_guess_to_dict(guess) for guess in state.guesses],
        "attributions": [sefaria.attribution_to_dict(attr) for attr in state.attributions],
    }
    if state.resolution is not None:
        res = state.resolution
        target_pos = scroll_position(state.mode, state.unit_name)
        view["resolution"] = {
            "won": res.won,
            "chapter_bonus": res.chapter_bonus,
            "score": res.score,
            "attempts": res.attempts,
            "gave_up": res.gave_up,
            "unit": state.unit_name,
            "index": target_pos.index,
            "total_units": target_pos.total_units,
            "position": target_pos.position,
            "division": scroll_division(state.mode, state.unit_name),
            "ref": state.verse.ref,
            "parasha": state.unit_name if state.mode == "parasha" else None,
            "url": sefaria.sefaria_ref_url(
                state.verse.book,
                state.verse.chapter,
                state.verse.number,
            ),
        }
    return view


async def hot_cold_stats(
    storage: StorageHandle,
    *,
    player_id: UUID,
    mode: str,
) -> dict[str, Any]:
    """Aggregate win rate, total score, average turns on wins, and guess-count distribution."""
    rows = await engine.storage_results_query(
        storage,
        player_id=player_id,
        game=HOT_COLD_MANIFEST.id,
        mode=mode,
    )
    played = len(rows)
    won_rows = [row for row in rows if row.won]
    total_score = sum(row.score for row in rows)
    distribution: dict[str, int] = {str(n): 0 for n in range(1, HOT_COLD_MAX_ATTEMPTS + 1)}
    win_turns: list[int] = []
    for row in won_rows:
        raw_attempts = row.details.get("attempts")
        attempts = raw_attempts if isinstance(raw_attempts, int) and raw_attempts > 0 else row.turns
        win_turns.append(attempts)
        key = str(attempts)
        if key in distribution:
            distribution[key] += 1

    average_turns = round(sum(win_turns) / len(win_turns), 2) if win_turns else None
    return {
        "played": played,
        "won": len(won_rows),
        "score": round(total_score, 2),
        "average_turns": average_turns,
        "distribution": distribution,
    }


def _apply_guess(
    state: HotColdState,
    payload: dict[str, Any],
) -> tuple[HotColdState, ActionResult]:
    parsed = _parse_guess(state.mode, payload)
    if any(existing.unit == parsed.book for existing in state.guesses):
        raise GameError(f"You already guessed {parsed.book}.", status_code=422)

    guess_pos = scroll_position(state.mode, parsed.book)
    target_pos = scroll_position(state.mode, state.unit_name)
    diff = target_pos.index - guess_pos.index
    distance = abs(diff)
    direction = "exact" if diff == 0 else ("later" if diff > 0 else "earlier")
    division = scroll_division(state.mode, parsed.book)
    same_division = division == scroll_division(state.mode, state.unit_name)
    heat = scroll_heat(distance, guess_pos.total_units)
    chapter_bonus = (
        direction == "exact"
        and state.mode == "book"
        and sefaria.book_chapter_matches(parsed, state.verse)
    )
    feedback = scroll_feedback_text(
        state.mode,
        direction=direction,
        distance=distance,
        division=division,
        same_division=same_division,
        chapter_bonus=chapter_bonus,
    )
    guess = HotColdGuess(
        unit=parsed.book,
        index=guess_pos.index,
        total_units=guess_pos.total_units,
        position=guess_pos.position,
        division=division,
        direction=direction,
        distance=distance,
        same_division=same_division,
        heat=heat,
        feedback=feedback,
    )
    new_guesses = (*state.guesses, guess)

    if direction == "exact":
        return _resolve(
            state,
            guesses=new_guesses,
            won=True,
            chapter_bonus=chapter_bonus,
            gave_up=False,
        )
    if len(new_guesses) >= state.max_attempts:
        return _resolve(
            state,
            guesses=new_guesses,
            won=False,
            chapter_bonus=False,
            gave_up=False,
        )

    new_state = dataclasses.replace(
        state,
        guesses=new_guesses,
        turns=state.turns + 1,
    )
    event = {
        "type": "guess_recorded",
        "unit": guess.unit,
        "direction": guess.direction,
        "distance": guess.distance,
        "same_division": guess.same_division,
        "heat": guess.heat,
    }
    return new_state, ActionResult(finished=False, events=(event,))


def _parse_guess(mode: str, payload: dict[str, Any]) -> BookAnswer:
    raw_answer = payload.get("answer")
    if not isinstance(raw_answer, str) or not raw_answer.strip():
        raise GameError("Please enter an answer.", status_code=422)
    if mode == "parasha":
        parasha = sefaria.parasha_parse(raw_answer)
        if parasha is None:
            raise GameError("No parasha recognized. Try e.g. 'Noach'.", status_code=422)
        return BookAnswer(book=parasha)
    parsed = sefaria.book_parse(raw_answer)
    if parsed is None:
        raise GameError(
            "No book recognized. Try e.g. 'Shmuel' or 'Isaiah 6'.",
            status_code=422,
        )
    return parsed


def _resolve(
    state: HotColdState,
    *,
    guesses: tuple[HotColdGuess, ...],
    won: bool,
    chapter_bonus: bool,
    gave_up: bool,
) -> tuple[HotColdState, ActionResult]:
    attempts = len(guesses)
    score = _compute_score(won=won, attempts=attempts, chapter_bonus=chapter_bonus)
    turns = state.turns + 1
    resolution = HotColdResolution(
        won=won,
        chapter_bonus=chapter_bonus,
        score=score,
        attempts=attempts,
        gave_up=gave_up,
    )
    new_state = dataclasses.replace(
        state,
        guesses=guesses,
        turns=turns,
        resolution=resolution,
    )
    outcome = GameOutcome(
        player_id=state.player,
        won=won,
        score=score,
        turns=turns,
        details={
            "ref": state.verse.ref,
            "unit": state.unit_name,
            "attempts": attempts,
            "guesses": [g.unit for g in guesses],
            "chapter_bonus": chapter_bonus,
            "gave_up": gave_up,
        },
    )
    event = {
        "type": "resolved",
        "won": won,
        "chapter_bonus": chapter_bonus,
        "score": score,
        "attempts": attempts,
        "gave_up": gave_up,
    }
    return new_state, ActionResult(
        finished=True,
        events=(event,),
        outcomes=(outcome,),
    )


def _compute_score(*, won: bool, attempts: int, chapter_bonus: bool) -> float:
    if not won:
        return 0.0
    base = max(0.2, 1.0 - 0.15 * max(0, attempts - 1))
    bonus = HOT_COLD_CHAPTER_BONUS if chapter_bonus else 0.0
    return round(base + bonus, 2)


def _guess_to_dict(guess: HotColdGuess) -> dict[str, Any]:
    return {
        "unit": guess.unit,
        "index": guess.index,
        "total_units": guess.total_units,
        "position": guess.position,
        "division": guess.division,
        "direction": guess.direction,
        "distance": guess.distance,
        "same_division": guess.same_division,
        "heat": guess.heat,
        "feedback": guess.feedback,
    }
