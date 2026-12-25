# Sefaria Games

An async, multi-game web platform built on Sefaria's library.

See [DESIGN.md](DESIGN.md) for the full architecture, contracts, and engineering rules.

## Quick Start

Requires Python 3.14+ and [`uv`](https://docs.astral.sh/uv/).

```bash
# Install workspace dependencies
uv sync

# (First time only, if data/tanakh.json is not already present)
# Explicitly download the Hebrew Tanakh and JPS 1985 English translation into data/
uv run sefaria-games sync-tanakh

# Start the local server at http://127.0.0.1:8000
uv run sefaria-games serve

# Auto-reload on edits across workspace packages (keeps session cookies valid across reloads)
uv run sefaria-games serve --reload

# Or accept connections on your local network
uv run sefaria-games serve --lan
```

Runtime files (downloaded corpora, lazy Sefaria cache `data/cache.db`, and SQLite database `data/sefaria_games.db`) live under `data/`, which is gitignored. Never commit downloaded Sefaria texts—for example, JPS 1985 is licensed CC-BY-NC and Sefaria texts must retain their license and attribution metadata.

Set `SEFARIA_GAMES_SECRET` in the environment to keep signed session cookies valid across server restarts.

## Workspace Layout

Strict acyclic layer boundaries enforced via `uv` workspace packages:

```text
packages/
├── sefaria/   # Async Sefaria client, lazy SQLite TTL cache, QPM rate limiter, license filter
├── engine/    # Game plugin contract, registry, bounded TTL session store, SQLite storage
├── games/     # Self-contained game plugins (where_from, hot_cold, ...)
└── server/    # FastAPI transport, Argon2id auth, CLI entrypoint, zero-build ES module harness
tests/         # Offline test suite (domain invariants, auth, caching, rate limiting, AST boundaries)
```

Dependency DAG: `sefaria` ◀ `engine` ◀ `games` ◀ `server`.

## Games

### Where is it from? (`where_from`)

Given a single verse, name its book (all Tanakh) or its parasha (Torah only).

- **Modes:** `book` (39 canonical books; I & II Samuel, Kings, and Chronicles each count as one book) and `parasha` (54 weekly Torah portions).
- **Languages:** Hebrew (`he`) and English JPS 1985 (`en`). Verses are drawn only if they are unique in both languages (ignoring vowels, cantillation, vav, and yod in Hebrew, and footnotes/punctuation in English).
- **Hints (`-0.2` each):** Section/Chumash → adjacent verse from the same unit → Rashi on the verse (fetched lazily and cached via Sefaria; skipped at no charge if unavailable).
- **Scoring:** `1.0` point for the right book/parasha (minus `0.2` per hint, floored at `0`), plus `+0.5` chapter bonus in `book` mode (for split books, specify the part, e.g. `II Kings 4` or `שמואל ב יב`).
- **Seeds & Review:** Supply an optional seed for a deterministic shared/daily puzzle; unseeded rounds revisit recent misses more frequently and track your top confusions per mode.

### Hot-or-Cold Tanakh (`hot_cold`)

Multi-turn scroll deduction: locate a verse on the canonical Tanakh or Torah timeline within 6 attempts.

- **Modes:** `book` (36 canonical Tanakh book families across Torah, Nevi'im, and Ketuvim) and `parasha` (54 weekly Torah portions across the five books of the Chumash).
- **Languages:** Hebrew (`he`) and English JPS 1985 (`en`), drawing only unique verses.
- **Feedback:** Each guess plots on the canonical scroll colored by a non-numeric heat tier (`freezing` → `burning` → `exact`) computed from unsigned scroll distance, plus a relative `warmer` / `colder` / `same distance` cue against your previous guess (never exposing numeric distance or direction). Unrecognized or duplicate guesses are rejected without consuming an attempt.
- **Scoring & Stats:** Fewer attempts earn higher scores (`1.0` down to `0.25`, plus `+0.5` for exact chapter in `book` mode). Tracks wins, score, average turns on wins, and guess-count distribution per mode. Supports deterministic `seed` rounds.

## Verification

All checks run completely offline:

```bash
uv run ty check
uv run ruff check
uv run ruff format --check
uv run pytest
```
