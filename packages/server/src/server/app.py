"""FastAPI transport shell wiring auth and HTTP routes to engine and games."""

import asyncio
import contextlib
import dataclasses
import os
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from uuid import UUID

import engine
import fastapi
import fastapi.responses
import fastapi.staticfiles
import games
import sefaria
from engine import GameContext, GameError, GameRegistry, PlayerRecord, SessionStore, StorageHandle
from fastapi import FastAPI, Request, Response
from sefaria import CacheHandle, Library, SefariaClient

from .auth import (
    AuthConfig,
    auth_config_create,
    auth_password_hash,
    auth_password_verify,
    auth_token_sign,
    auth_token_verify,
    auth_validate_password,
    auth_validate_username,
)
from .schemas import AuthCredentials, SessionActionBody, SessionCreateBody

__all__ = [
    "AppRuntime",
    "app_create",
]

_WEB_DIR = Path(__file__).resolve().parent / "web"
_DEFAULT_DATA_DIR = Path("data")


@dataclasses.dataclass(frozen=True)
class AppRuntime:
    """Bundled runtime handles attached to the FastAPI application."""

    storage: StorageHandle
    sefaria: SefariaClient
    cache: CacheHandle | None
    sessions: SessionStore
    registry: GameRegistry
    auth: AuthConfig
    ctx: GameContext


def app_create(
    *,
    data_dir: Path | None = None,
    db_path: Path | None = None,
    cache_path: Path | None = None,
    storage: StorageHandle | None = None,
    sefaria_client: SefariaClient | None = None,
    library: Library | None = None,
    session_store: SessionStore | None = None,
    registry: GameRegistry | None = None,
    auth_config: AuthConfig | None = None,
) -> FastAPI:
    """Create the FastAPI application with optional dependency overrides for testing."""
    root_data = (
        Path(os.environ.get("SEFARIA_GAMES_DATA_DIR", str(_DEFAULT_DATA_DIR)))
        if data_dir is None
        else data_dir
    )
    owns_storage = storage is None
    resolved_storage = (
        storage
        if storage is not None
        else engine.storage_open(root_data / "sefaria_games.db" if db_path is None else db_path)
    )

    owns_cache = sefaria_client is None
    resolved_cache: CacheHandle | None = None
    if sefaria_client is None:
        resolved_cache = sefaria.cache_open(
            root_data / "cache.db" if cache_path is None else cache_path
        )
        resolved_sefaria = sefaria.sefaria_client_create(cache=resolved_cache)
    else:
        resolved_sefaria = sefaria_client
        resolved_cache = sefaria_client.cache

    resolved_sessions = (
        session_store if session_store is not None else engine.session_store_create()
    )
    resolved_registry = (
        registry
        if registry is not None
        else engine.registry_create(games.where_from_game(), games.hot_cold_game())
    )
    resolved_auth = auth_config if auth_config is not None else auth_config_create()
    library_loader = None if library is not None else _make_lazy_library_loader(root_data)

    ctx = GameContext(
        sefaria=resolved_sefaria,
        storage=resolved_storage,
        library=library,
        library_loader=library_loader,
    )
    runtime = AppRuntime(
        storage=resolved_storage,
        sefaria=resolved_sefaria,
        cache=resolved_cache,
        sessions=resolved_sessions,
        registry=resolved_registry,
        auth=resolved_auth,
        ctx=ctx,
    )
    dummy_hash = auth_password_hash("dummy-password-for-timing")

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        try:
            yield
        finally:
            if sefaria_client is None:
                await sefaria.sefaria_client_close(resolved_sefaria)
            if owns_cache and resolved_cache is not None:
                sefaria.cache_close(resolved_cache)
            if owns_storage:
                engine.storage_close(resolved_storage)

    app = FastAPI(title="Sefaria Games", lifespan=lifespan)
    app.state.runtime = runtime

    @app.exception_handler(GameError)
    async def handle_game_error(
        _request: Request, exc: GameError
    ) -> fastapi.responses.JSONResponse:
        return fastapi.responses.JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
        )

    if _WEB_DIR.exists():
        app.mount("/web", fastapi.staticfiles.StaticFiles(directory=_WEB_DIR), name="web")

        @app.get("/")
        async def index_page() -> fastapi.responses.FileResponse:
            return fastapi.responses.FileResponse(_WEB_DIR / "index.html")

    @app.post("/api/auth/register", status_code=201)
    async def auth_register(body: AuthCredentials, response: Response) -> dict[str, str]:
        username = auth_validate_username(body.username)
        password = auth_validate_password(body.password)
        password_hash = await asyncio.to_thread(auth_password_hash, password)
        record = await engine.storage_player_create(
            runtime.storage,
            player_id=uuid.uuid4(),
            username=username,
            password_hash=password_hash,
        )
        _set_session_cookie(response, runtime.auth, record.id)
        return {"player_id": str(record.id), "username": record.username}

    @app.post("/api/auth/login")
    async def auth_login(body: AuthCredentials, response: Response) -> dict[str, str]:
        username = body.username.strip()
        record = await engine.storage_player_get_by_username(runtime.storage, username)
        target_hash = record.password_hash if record is not None else dummy_hash
        verified = await asyncio.to_thread(auth_password_verify, target_hash, body.password)
        if record is None or not verified:
            raise fastapi.HTTPException(status_code=401, detail="Invalid username or password.")
        _set_session_cookie(response, runtime.auth, record.id)
        return {"player_id": str(record.id), "username": record.username}

    @app.post("/api/auth/logout")
    async def auth_logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(
            key=runtime.auth.cookie_name,
            httponly=True,
            samesite="lax",
            secure=runtime.auth.cookie_secure,
            path="/",
        )
        return {"ok": True}

    @app.get("/api/auth/me")
    async def auth_me(request: Request) -> dict[str, str]:
        record = await _require_player_record(request, runtime)
        return {"player_id": str(record.id), "username": record.username}

    @app.get("/api/games")
    async def list_games() -> list[dict[str, Any]]:
        return [
            engine.manifest_to_dict(manifest) for manifest in engine.registry_list(runtime.registry)
        ]

    @app.post("/api/games/{game_id}/sessions", status_code=201)
    async def create_session(
        game_id: str,
        request: Request,
        body: SessionCreateBody | None = None,
    ) -> dict[str, Any]:
        player_id = await _require_player_id(request, runtime)
        params = SessionCreateBody() if body is None else body
        seed = params.seed.strip() if isinstance(params.seed, str) and params.seed.strip() else None
        session, view = await engine.game_session_start(
            runtime.registry,
            runtime.sessions,
            runtime.ctx,
            game_id=game_id,
            players=(player_id,),
            mode=params.mode,
            seed=seed,
        )
        return {
            "session_id": session.id,
            "game_id": session.game_id,
            "mode": session.mode,
            "seed": session.seed,
            "view": view,
        }

    @app.get("/api/games/{game_id}/sessions/{session_id}")
    async def get_session(
        game_id: str,
        session_id: str,
        request: Request,
    ) -> dict[str, Any]:
        player_id = await _require_player_id(request, runtime)
        view = engine.game_session_view(
            runtime.registry,
            runtime.sessions,
            runtime.ctx,
            game_id=game_id,
            session_id=session_id,
            viewer=player_id,
        )
        return {"session_id": session_id, "game_id": game_id, "view": view}

    @app.post("/api/games/{game_id}/sessions/{session_id}/action")
    async def act_on_session(
        game_id: str,
        session_id: str,
        body: SessionActionBody,
        request: Request,
    ) -> dict[str, Any]:
        player_id = await _require_player_id(request, runtime)
        result, view = await engine.game_session_act(
            runtime.registry,
            runtime.sessions,
            runtime.ctx,
            game_id=game_id,
            session_id=session_id,
            player=player_id,
            action=body.action,
            payload=body.payload,
        )
        return {
            "session_id": session_id,
            "finished": result.finished,
            "events": list(result.events),
            "view": view,
        }

    @app.get("/api/games/{game_id}/stats")
    async def game_stats(
        game_id: str,
        request: Request,
        mode: str | None = None,
    ) -> dict[str, Any]:
        player_id = await _require_player_id(request, runtime)
        game = engine.registry_get(runtime.registry, game_id)
        if game is None:
            raise GameError(f"Unknown game {game_id!r}.", status_code=404)
        resolved_mode = game.manifest.modes[0] if mode is None else mode
        if resolved_mode not in game.manifest.modes:
            raise GameError(
                f"Unsupported mode {resolved_mode!r} for game {game_id!r}.",
                status_code=422,
            )
        return await game.stats(runtime.storage, player_id=player_id, mode=resolved_mode)

    @app.delete("/api/me/record")
    async def delete_my_record(request: Request) -> dict[str, int]:
        player_id = await _require_player_id(request, runtime)
        deleted = await engine.storage_results_delete(runtime.storage, player_id=player_id)
        return {"deleted": deleted}

    return app


def _set_session_cookie(response: Response, config: AuthConfig, player_id: UUID) -> None:
    token = auth_token_sign(config, player_id)
    response.set_cookie(
        key=config.cookie_name,
        value=token,
        max_age=config.max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=config.cookie_secure,
        path="/",
    )


async def _require_player_record(request: Request, runtime: AppRuntime) -> PlayerRecord:
    token = request.cookies.get(runtime.auth.cookie_name)
    if not token:
        raise fastapi.HTTPException(status_code=401, detail="Authentication required.")
    player_id = auth_token_verify(runtime.auth, token)
    if player_id is None:
        raise fastapi.HTTPException(status_code=401, detail="Invalid or expired session.")
    record = await engine.storage_player_get_by_id(runtime.storage, player_id)
    if record is None:
        raise fastapi.HTTPException(status_code=401, detail="Account no longer exists.")
    return record


async def _require_player_id(request: Request, runtime: AppRuntime) -> UUID:
    record = await _require_player_record(request, runtime)
    return record.id


def _make_lazy_library_loader(data_dir: Path) -> engine.LibraryLoader:
    lock = asyncio.Lock()
    cached: list[Library] = []

    async def load() -> Library:
        if cached:
            return cached[0]
        async with lock:
            if cached:
                return cached[0]
            hebrew_path = data_dir / "tanakh.json"
            english_path = data_dir / "tanakh_en_jps1985.json"
            if not hebrew_path.exists():
                raise GameError(
                    f"Tanakh corpus missing at {hebrew_path}. "
                    "Run `uv run sefaria-games sync-tanakh` first.",
                    status_code=503,
                )
            loaded = await asyncio.to_thread(
                sefaria.library_load_files,
                hebrew_path,
                english_path if english_path.exists() else None,
            )
            cached.append(loaded)
            return loaded

    return load
