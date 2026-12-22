# /// script
# requires-python = ">=3.13"
# dependencies = ["fastapi", "uvicorn", "httpx"]
# ///
"""Local server for "which book is this verse from?".

Run with ``uv run serve.py`` and open http://127.0.0.1:8000. The server owns the
answers: the page learns a verse's location only after the round is resolved.
"""

import argparse
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

import corpus
import rules

ROOT = Path(__file__).parent
DB_PATH = ROOT / "guesses.db"
HINT_COST = 0.2
CHAPTER_BONUS = 0.5
REVIEW_RATE = 0.3
"""Chance that a round is drawn from answers involved in recent misses."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS guesses (
    at TEXT DEFAULT CURRENT_TIMESTAMP,
    ref TEXT NOT NULL,
    book TEXT NOT NULL,
    guess TEXT,
    correct INTEGER NOT NULL,
    hints INTEGER NOT NULL,
    score REAL NOT NULL,
    mode TEXT NOT NULL DEFAULT 'book',
    player TEXT NOT NULL DEFAULT 'David' COLLATE NOCASE
)
"""
ADDED_COLUMNS = {
    "mode": "TEXT NOT NULL DEFAULT 'book'",
    "player": "TEXT NOT NULL DEFAULT 'David' COLLATE NOCASE",
}
"""Columns newer than the first schema; old rows take the default."""


Mode = Literal["book", "parasha"]
Player = Annotated[str, Query(min_length=1, max_length=40, pattern=r"\S")]


@dataclass
class Round:
    """Mutable state of one unresolved round."""

    player: str
    mode: Mode
    name: str
    verse: corpus.Verse
    hints: list[dict[str, str]] = field(default_factory=list)
    pending: list[str] = field(default_factory=lambda: ["where", "neighbor", "rashi"])


class Guess(BaseModel):
    answer: str


app = FastAPI()
rounds: dict[str, Round] = {}


@app.get("/")
def page() -> FileResponse:
    return FileResponse(ROOT / "index.html")


@app.get("/api/round")
def new_round(player: Player, mode: Mode = "book") -> dict:
    player = player.strip()
    name, verse = rules.draw(deck(mode), review(player, mode), REVIEW_RATE)
    round_id = uuid.uuid4().hex
    rounds[round_id] = Round(player, mode, name, verse)
    return view(round_id)


@app.post("/api/round/{round_id}/hint")
def hint(round_id: str) -> dict:
    """Reveal the next hint; unavailable hints are skipped at no charge."""
    current = pending_round(round_id)
    while current.pending:
        kind = current.pending.pop(0)
        if kind == "where" and current.mode == "book":
            text = rules.section(current.verse.book)
            current.hints.append({"label": "Section", "note": text})
        elif kind == "where":
            current.hints.append({"label": "Chumash", "note": current.verse.book})
        elif kind == "neighbor":
            cards = deck(current.mode)
            label, other = rules.neighbor(cards, current.name, current.verse)
            verse = rules.texts(cards, other)
            current.hints.append({"label": label, "verse": verse})
        elif text := corpus.rashi(current.verse):
            current.hints.append(
                {"label": "Rashi on this verse", "verse": {"he": text, "en": None}}
            )
        else:
            continue
        break
    return view(round_id)


@app.post("/api/round/{round_id}/guess")
def guess(round_id: str, body: Guess) -> dict:
    if pending_round(round_id).mode == "parasha":
        name = rules.parse_parasha(body.answer)
        if name is None:
            raise HTTPException(422, "No parasha recognized. Try e.g. 'Noach'.")
        return resolve(round_id, rules.Answer(name))
    parsed = rules.parse(body.answer)
    if parsed is None:
        raise HTTPException(422, "No book recognized. Try e.g. 'Shmuel' or 'Isaiah 6'.")
    return resolve(round_id, parsed)


@app.post("/api/round/{round_id}/give-up")
def give_up(round_id: str) -> dict:
    return resolve(round_id, None)


@app.get("/api/stats")
def stats(player: Player, mode: Mode = "book") -> dict:
    where = (player.strip(), mode)
    with closing(database()) as db:
        played, correct, score = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(correct), 0), COALESCE(SUM(score), 0) "
            "FROM guesses WHERE player = ? AND mode = ?",
            where,
        ).fetchone()
        confusions = db.execute(
            "SELECT book, guess, COUNT(*) AS n FROM guesses "
            "WHERE player = ? AND mode = ? AND NOT correct AND guess IS NOT NULL "
            "GROUP BY book, guess ORDER BY n DESC, book LIMIT 8",
            where,
        ).fetchall()
    return {
        "played": played,
        "correct": correct,
        "score": round(score, 1),
        "confusions": [{"book": b, "guess": g, "count": n} for b, g, n in confusions],
    }


@app.get("/api/players")
def players() -> list[str]:
    with closing(database()) as db:
        rows = db.execute("SELECT DISTINCT player FROM guesses ORDER BY player")
        return [name for (name,) in rows]


@app.delete("/api/record")
def clear_record(player: Player, request: Request) -> dict:
    """Permanently delete one player's guesses, in both modes.

    Allowed only from the machine running the server, since names are not
    passwords. A reverse proxy on this machine would defeat the check.
    """
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Records can only be cleared on the host computer.")
    with closing(database()) as db, db:
        cursor = db.execute("DELETE FROM guesses WHERE player = ?", (player.strip(),))
    return {"deleted": cursor.rowcount}


def resolve(round_id: str, parsed: rules.Answer | None) -> dict:
    """Grade a round, log it and reveal the verse."""
    current = pending_round(round_id)
    del rounds[round_id]
    verse = current.verse
    correct = parsed is not None and parsed.book == current.name
    bonus = correct and current.mode == "book" and rules.chapter_matches(parsed, verse)
    score = 0.0
    if correct:
        score = max(0.0, 1 - HINT_COST * len(current.hints))
        score += CHAPTER_BONUS if bonus else 0.0
    with closing(database()) as db, db:
        db.execute(
            "INSERT INTO guesses (ref, book, guess, correct, hints, score, mode, player) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                verse.ref,
                current.name,
                parsed.book if parsed else None,
                correct,
                len(current.hints),
                score,
                current.mode,
                current.player,
            ),
        )
    return {
        "correct": correct,
        "chapter_bonus": bool(bonus),
        "score": round(score, 1),
        "ref": verse.ref,
        "parasha": current.name if current.mode == "parasha" else None,
        "verse": rules.texts(deck(current.mode), verse),
        "url": "https://www.sefaria.org/"
        + f"{verse.book}.{verse.chapter}.{verse.number}".replace(" ", "_"),
    }


def view(round_id: str) -> dict:
    """What the page may know about an unresolved round."""
    current = rounds[round_id]
    return {
        "id": round_id,
        "verse": rules.texts(deck(current.mode), current.verse),
        "hints": current.hints,
        "more_hints": bool(current.pending),
    }


def pending_round(round_id: str) -> Round:
    if round_id not in rounds:
        raise HTTPException(404, "Round not found; start a new one.")
    return rounds[round_id]


def review(player: str, mode: Mode) -> list[str]:
    """Answers on either side of the player's twenty latest misses in this mode."""
    with closing(database()) as db:
        misses = db.execute(
            "SELECT book, guess FROM guesses "
            "WHERE player = ? AND mode = ? AND NOT correct "
            "ORDER BY rowid DESC LIMIT 20",
            (player, mode),
        ).fetchall()
    return [name for pair in misses for name in pair if name]


def database() -> sqlite3.Connection:
    """Open the log, upgrading one with an older schema."""
    db = sqlite3.connect(DB_PATH)
    db.execute(SCHEMA)
    present = {row[1] for row in db.execute("PRAGMA table_info(guesses)")}
    for column, definition in ADDED_COLUMNS.items():
        if column not in present:
            db.execute(f"ALTER TABLE guesses ADD COLUMN {column} {definition}")
    return db


def deck(mode: Mode) -> rules.Deck:
    return rules.deck(library(), mode)


def library() -> corpus.Library:
    return corpus.library(ROOT / "tanakh.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Which verse? game server")
    parser.add_argument("--lan", action="store_true", help="accept other devices")
    args = parser.parse_args()
    library()  # download on first run, before accepting requests
    uvicorn.run(app, host="0.0.0.0" if args.lan else "127.0.0.1", port=8000)
