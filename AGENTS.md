# Agent Instructions

Read [DESIGN.md](DESIGN.md) for the full architecture, contracts, and rationale. This file summarizes the operational rules that apply to every change.

## Verification Loop

Before finishing any change or making a commit, all checks must pass:

```bash
uv run ty check
uv run ruff check
uv run ruff format --check
uv run pytest
```

## Non-Negotiable Code Rules

- **Declarative & immutable:** Model domain data and state as `@dataclass(frozen=True)` (with `tuple`/`frozenset` fields where practical). Write stateless functions; state transitions return `(new_state, result)`. Do not introduce stateful OOP classes outside thin, explicit I/O resource handles.
- **Python 3.14 everywhere:** Type every function and record using 3.14 standards (PEP 649 deferred annotations — do **not** add `from __future__ import annotations`; use PEP 695 `type` aliases/generics, `X | Y`, lowercase builtins). Don't reinvent wheels when stdlib or an existing dependency solves the problem.
- **Naming & layout:**
  - Use OO-C `prefix_verb` names (`deck_build`, `deck_draw`, `session_create`, `book_parse`).
  - Follow **Newspaper API**: public types and high-level entrypoints at the top of each module, helpers below.
  - Define `__all__` in every module.
  - Keep every `__init__.py` strictly a linear sequence of `from .mod import *`.
- **Imports:**
  - Types may be imported directly from any module (`from pathlib import Path`, `from sefaria import Verse`).
  - Import symbols directly from our own submodules (`from .deck import Deck, deck_build`) — never `from . import deck`.
  - Import the entire namespace for everything else (`import httpx`, `import sqlalchemy`, `import sefaria`).
- **SQLAlchemy Core only:** Express all database schemas and queries with SQLAlchemy Core objects (`Table`, `select`, `insert`, `update`, `delete`) — no raw SQL query strings (except SQLite `PRAGMA` setup) and never import `sqlalchemy.orm`. Map rows into frozen dataclasses.

## Boundaries & Security

- Respect the `uv` workspace DAG: `sefaria` ◀ `engine` ◀ `games` ◀ `server`.
- Never import `fastapi`, `uvicorn`, or `server` inside `sefaria`, `engine`, or `games`.
- Sibling games under `packages/games/` must never import each other.
- Keep `sefaria` and transport/game I/O edges **async** (`httpx.AsyncClient`, non-blocking rate limiting/singleflight). Do not block the event loop.
- Pass only `player_id: UUID` into `engine` and `games` — never usernames, passwords, or auth headers. Never store plaintext passwords.
- Never commit `data/`, downloaded Sefaria texts, or SQLite files. Always preserve Sefaria license/attribution metadata and obey the amortized QPM budget.

## Testing, UI & Git Hygiene

- **Minimal, high-value tests only:** No test beats a cargo-culted test. Let `ty` verify structural/type guarantees; test real domain invariants, tricky parsing, secrecy, auth, caching/rate-limiting, migrations, and boundary rules. All tests must run completely offline.
- **Capabilities first:** Keep the web harness barebones and functional; defer visual polish and frontend framework choices unless explicitly asked.
- **Branches & PRs:** Never commit work directly to `main`. Always branch off `main` (e.g., `sefgames-<n>/<slug>`), keep commits small and atomic with all checks green on every commit, and open a PR for review. Update [DESIGN.md](DESIGN.md) when contracts or rules change.
