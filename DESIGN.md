# Sefaria Games — Design & Engineering Guide

## Goals & Principles

- **Capabilities first, UI/UX deferred.** Prove game mechanics and backend contracts before investing in visual polish or a frontend build toolchain.
- **Multi-game, multi-turn by default.** Every game is an independent plugin behind one uniform lifecycle; single-shot games are just a 1-turn special case.
- **Async-native, transport-agnostic engine (WebSocket-ready).** MVP runs over HTTP on a single async process, and every Sefaria I/O boundary and game lifecycle hook is async and transport-agnostic so real-time WebSocket rooms drop in without rewriting games.
- **Public-hosting ready & non-commercial.** Real user accounts (UUIDs + hashed passwords), non-commercial Sefaria license compliance, lazy/rate-limited caching, and bounded in-memory state are built in from day one.

---

## Architecture Overview

Strict layer boundaries are enforced structurally via a **`uv` workspace** with coarse layers. Each layer is its own package whose `pyproject.toml` declares only the dependencies it is allowed to see:

```text
sefaria-games/
├── pyproject.toml              # uv workspace root, dev tools (pytest, ruff, ty)
├── data/                       # gitignored runtime corpora & SQLite DBs
├── packages/
│   ├── sefaria/                # Async Sefaria client, lazy cache, QPM limiter, catalogs
│   │   └── pyproject.toml      # deps: httpx, sqlalchemy
│   ├── engine/                 # Game contract, registry, session store, SQLite storage
│   │   └── pyproject.toml      # deps: sefaria-games-sefaria, sqlalchemy
│   ├── games/                  # Self-contained game plugins (where_from, ...)
│   │   └── pyproject.toml      # deps: sefaria-games-engine, sefaria-games-sefaria
│   └── server/                 # FastAPI app, auth, CLI entrypoint, barebones web harness
│       └── pyproject.toml      # deps: fastapi, uvicorn, argon2-cffi, itsdangerous, engine, sefaria, games
└── tests/
```

Dependency DAG (strictly acyclic):

```text
sefaria ◀── engine ◀── games ◀── server
   ▲                      ▲         │
   └──────────────────────┴─────────┘
```

- `sefaria` knows nothing about games, sessions, auth, or HTTP servers.
- `engine` knows nothing about FastAPI, HTTP/WebSockets, or any concrete game.
- `games` cannot import `fastapi`, `uvicorn`, or `server`. Sibling games under `packages/games/` must never import from one another (enforced by an AST test in `tests/`).
- `server` is the thin async transport & auth shell wiring HTTP (and later WebSockets) to `engine` and `games`.

### Deployment & Concurrency Model
- **Single-process async server (v1).** One Python event loop handles HTTP + future WebSockets, the in-memory `SessionStore`, the QPM rate limiter, and SQLite WAL cleanly without multi-worker split-brain.
- **Async everything at I/O edges.** `sefaria` uses `httpx.AsyncClient`, async singleflight deduplication, and an async QPM token bucket (bounded wait / fail-fast—never blocking the event loop). Blocking SQLite calls are kept short or offloaded via `asyncio.to_thread`.

### 1. Player Identity & Auth (`server` + `engine`)
- Players register with a **username** and **password**.
- Passwords are **hashed** (Argon2id via `argon2-cffi`), never stored in plaintext.
- Each player has a permanent **`UUID` (`player_id`)**. The server authenticates requests (signed `HttpOnly` session cookie / token) and passes **only `player_id: UUID`** down into `engine` and `games`.
- Game plugins never see usernames, passwords, cookies, or auth headers, and there is no public player-enumeration endpoint.

### 2. Game Plugin Contract (`engine`)
Every game lives in its own subpackage under `packages/games/` and exposes a frozen `Game` specification record (functions + manifest—no stateful game classes):

- `manifest: GameManifest` — Static metadata (`id`, `title`, `description`, `modes`, `languages`, `supports_daily`, `min_players`, `max_players`) exposed via `GET /api/games`.
- `async def start(ctx, *, players: tuple[UUID, ...], mode: str, seed: str | None = None) -> State` — Returns an immutable initial state for `1..N` players. When `seed` is provided, games must use `ctx_rng(seed, namespace=...)` and ignore player-specific history so every player on the same seed sees the exact same puzzle.
- `async def act(ctx, state, *, player: UUID, action: str, payload: dict[str, Any]) -> tuple[State, ActionResult]` — Validates `player` membership and `action`, returns a *new* immutable state plus `{finished, events, outcomes}`, and raises `GameError` for domain/validation failures.
- `public_view(ctx, state, *, viewer: UUID) -> dict[str, Any]` — Pure projection returning only what `viewer` is allowed to see. The server owns all secret answers and hidden hands; answers never leak before resolution.
- `async def stats(storage, *, player_id: UUID, mode: str) -> dict[str, Any]` — Async aggregation over the shared `results` table (SQLite work offloaded via `asyncio.to_thread`).
- **Lazy corpus access (`GameContext`):** Corpus-wide games (e.g., `where_from`) load local corpora lazily on first demand through `ctx_library(ctx)` (backed by `GameContext.library_loader` via `asyncio.to_thread`). If the corpus is not yet synced, the server returns HTTP `503` instructing the operator to run `uv run sefaria-games sync-tanakh`.

**Why this stays WebSocket-ready:** Because `Session.players` is a `tuple[UUID, ...]`, state transitions are pure `state -> (new_state, result)` coroutines, `act()` takes `player: UUID`, `public_view()` takes `viewer: UUID`, and `act()` emits structured `events`, a future WebSocket room can drive the exact same game functions and broadcast per-viewer snapshots without touching any game code.

### 3. HTTP API Surface (`server`)
`app_create(...)` accepts optional dependency overrides for isolated testing:

- **Auth:** `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
- **Catalog:** `GET /api/games` — Registered game manifests
- **Sessions:**
  - `POST /api/games/{game_id}/sessions` — Start a session (`{mode?, seed?}`) for the authenticated player
  - `GET /api/games/{game_id}/sessions/{session_id}` — Current `public_view` snapshot for the authenticated viewer
  - `POST /api/games/{game_id}/sessions/{session_id}/action` — Apply `{action, payload}`; persists `outcomes` and closes the session when `finished` is true
- **Stats:** `GET /api/games/{game_id}/stats?mode=...` — Authenticated player's game-specific stats
- **Account data:** `DELETE /api/me/record` — Authenticated player deletes their own results

### 4. Persistence (`engine` & `sefaria`)
- All relational persistence (both `data/sefaria_games.db` in `engine` and `data/cache.db` in `sefaria`) uses **SQLAlchemy Core** over SQLite in WAL mode:
  - Declarative `MetaData` / `Table` / `Column` / `Index` definitions are the single source of truth for schema and column types.
  - All queries are expressed as immutable SQLAlchemy Core expression objects (`select`, `insert`, `update`, `delete`, `sqlalchemy.dialects.sqlite.insert` for upserts) rather than literal SQL strings (`sqlalchemy.text` is reserved strictly for SQLite connection `PRAGMA` statements where no Core expression exists).
  - **No ORM:** `sqlalchemy.orm` (mutable mapped classes, `Session`, `DeclarativeBase`) is forbidden; rows are mapped explicitly into `@dataclass(frozen=True)` records.
- Core tables in `data/sefaria_games.db`:
  - `players`: `id` (UUID text PK), `username` (unique, `COLLATE NOCASE`), `password_hash`, `created_at`.
  - `results`: universal envelope (`id`, `played_at`, `player_id` FK, `game`, `mode`, `seed`, `won`, `score`, `turns`) plus `details` (JSON) for game-specific telemetry.
- Schema upgrades are tracked idempotently in `schema_migrations`.
- Active sessions live in a bounded, TTL-evicted store so abandoned sessions cannot exhaust memory under public traffic.

### 5. Frontend Boundary (`server/web`)
- Minimal, zero-build ES module harness (`index.html`, `shell.js`, `games/<game_id>.js`) sufficient to exercise auth and backend game capabilities.
- Each game module exports `mount(container, ctx)` and returns optional lifecycle hooks (`onLangChange`, `onAuthChange`, `unmount`).
- All UI/UX styling and frontend framework decisions are intentionally deferred; the `/api/...` contract is frontend-agnostic.

---

## Software Engineering Rules

### 1. Declarative Core & Immutable Records
- **Prefer stateless functions and immutable data.** Model domain state, configs, results, and manifests as `@dataclass(frozen=True)` (or `NamedTuple` / `TypedDict`) using immutable fields (`tuple`, `frozenset`) instead of mutable lists/dicts where practical.
- **Avoid stateful classes.** Do not wrap behavior in OOP classes that mutate `self`. State transitions return new records (e.g., via `dataclasses.replace`).
- **Isolate mutation at the edge.** Only genuine external resources (SQLite connections, `httpx.AsyncClient`, bounded session maps, rate-limiter state) hold mutable state, encapsulated in small, explicit handles passed into module functions.

### 2. Naming & Module Structure
- **Object-oriented C naming (`prefix_verb`).** Functions carry their domain noun as a prefix (`deck_build`, `deck_draw`, `deck_neighbor`, `session_create`, `storage_record`, `book_parse`, `parasha_parse`). Every token self-identifies at the call site and never collides when re-exported.
- **Newspaper API.** Order every module top-down: public types and high-level entrypoints at the top, followed by lower-level implementation helpers in decreasing order of abstraction. A reader should understand what a module does by reading its first screen.
- **Explicit `__all__` and linear `__init__.py`.**
  - Every module defines `__all__` as the single source of truth for its public surface.
  - Every `__init__.py` is strictly a linear sequence of `from .mod import *` lines (no logic, no duplicate hand-maintained export lists).
  - Inside `packages/games/`, each game subpackage's `__init__.py` re-exports only its game-prefixed public API (e.g., `from .game import *` with `where_from_*` / `WhereFrom*` / `WHERE_FROM_*` names), leaving internal helpers in sibling submodules so `packages/games/src/games/__init__.py` stays collision-free as games grow.
  - Configure `ruff` with `per-file-ignores = {"**/__init__.py" = ["F403"]}` so wildcard imports are allowed *only* in `__init__.py`.

### 3. Import Discipline
- **Types** may be imported directly from any module:
  ```python
  from pathlib import Path
  from uuid import UUID
  from sefaria import Library, Verse
  ```
- **Our own submodules** are imported directly by symbol (never `from . import deck` followed by `deck.build(...)`):
  ```python
  from .deck import Deck, deck_build, deck_draw
  ```
- **Everything else** (stdlib functions/decorators/constants such as `@dataclasses.dataclass` and `@functools.cache`, third-party libraries, and functions from other workspace packages) imports the entire namespace:
  ```python
  import dataclasses
  import functools
  import httpx
  import sqlalchemy
  import sefaria
  ```

### 4. Python 3.14 Typing, Tooling & Reuse
- **Python 3.14 everywhere** (`requires-python = ">=3.14"`).
  - Type all public and internal signatures using 3.14 standards: PEP 649 native deferred annotations (no `from __future__ import annotations`), PEP 695 `type` aliases and generic syntax (`def fn[T](...)`), union pipes (`X | Y`), and lowercase builtin generics (`list`, `dict`, `tuple`).
- **Static checks are mandatory:**
  - `uv run ty check` (type checking; pin `ty` in `uv.lock`)
  - `uv run ruff check` and `uv run ruff format --check` (linting & formatting)
- **Don't reinvent wheels.** Use the standard library and well-established libraries (`fastapi`, `httpx`, `sqlalchemy` Core, `argon2-cffi`, `itsdangerous`, `pydantic`, etc.) rather than custom crypto, parsers, query builders, or HTTP plumbing.
- **SQLAlchemy Core only (no literal SQL, no ORM).** Express all table schemas and queries using SQLAlchemy Core objects (`MetaData`, `Table`, `select`, `insert`, `update`, `delete`). Do not write raw SQL strings (except SQLite connection `PRAGMA` setup) and never import `sqlalchemy.orm` or execute raw `sqlite3` SQL directly (enforced by boundary tests).

### 5. Strict Boundary Enforcement
- Package boundaries are enforced by the `uv` workspace dependency graph (`sefaria` → `engine` → `games` → `server`), not convention alone.
- Sibling games under `packages/games/` must never import from one another, enforced by an AST invariant test in `tests/`.
- Promote a helper from a specific game into `sefaria` or `engine` only when a second game genuinely needs it.

### 6. Minimal, High-Value Testing
- **No test beats a cargo-culted test.** Do not write tests that merely reassert type annotations, dataclass construction, trivial getters, or framework wiring—`ty` covers structural contracts.
- Every test must guard a real invariant, tricky edge case, or failure boundary:
  - Hebrew/English normalization, ketiv/qere/footnote stripping, and reference parsing
  - Uniqueness guarantees and seeded determinism
  - Answer secrecy (unresolved `public_view` never leaks hidden targets), auth/password hashing, and participant authorization
  - Sibling-game import isolation (AST boundary test)
  - Migration idempotency, session TTL/cap eviction, lazy cache hits, QPM rate limiting, and license filtering
- Tests run completely offline with injected/mocked transports—never hitting live Sefaria APIs.

### 7. Sefaria Stewardship: Licensing, Lazy Caching & Rate Budget
- **Non-commercial license compliance:**
  - This project is strictly non-commercial. Never commit downloaded Sefaria corpora to git (`data/` is gitignored).
  - Record version title, license, and source/attribution metadata alongside cached texts, and always expose attribution + canonical Sefaria URLs to clients.
  - Allow redistributable non-commercial licenses (`Public Domain`, `CC0`, `CC-BY`, `CC-BY-NC`, including versioned and `-SA` variants such as `CC-BY 4.0` or `CC-BY-NC-SA 4.0`); fail closed on `Copyrighted`, `-ND` (NoDerivs), empty, or unrecognized licenses.
- **API keys:** Support an optional `SEFARIA_API_KEY` environment variable sent via Sefaria's `x-api-key` header.
- **Lazy cache first, deliberate persistence tiers:**
  - Do not run large bulk downloads on server startup. Start with a lazy SQLite cache (`data/cache.db`), and classify datasets intentionally as features grow:
    1. **Eagerly persisted / bulk** (explicit offline/CLI sync or `Sefaria-Export` for corpus-wide indexing)
    2. **Lazily cached with TTL** (on-demand texts, commentaries, links, lexicon, topics, index metadata)
    3. **Never cached / short-TTL** (dynamic or ephemeral data)
- **Amortized QPM budget (good citizenship):**
  - Enforce an amortized queries-per-minute (QPM) budget on upstream Sefaria calls via an async token bucket (honoring any Sefaria-published limit or a conservative good-citizen cap, with exponential backoff on `429`/`5xx` and bounded wait).
  - Deduplicate concurrent cache misses via async singleflight so traffic spikes never multiply upstream calls.

### 8. Git Hygiene
- **Feature branches & PR review:** All work happens on a dedicated branch off `main` (e.g., `sefgames-2/hot-cold-tanakh`, `docs/...`), never committed directly to `main`, and is merged only after review via a Pull Request.
- **Small, atomic commits** over large dumps. Each commit should do one coherent thing and leave `ty`, `ruff`, and `pytest` green.
- Update `DESIGN.md` whenever an architectural contract or rule changes.
