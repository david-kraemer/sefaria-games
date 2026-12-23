"""CLI entrypoint for running the Sefaria Games server and offline corpus sync."""

import argparse
import asyncio
import os
import secrets
from collections.abc import Sequence
from pathlib import Path

import sefaria
import uvicorn

from .app import app_create

__all__ = [
    "server_main",
]

_PACKAGES_DIR = Path(__file__).resolve().parents[3]


def server_main(argv: Sequence[str] | None = None) -> None:
    """Parse CLI arguments and either start the HTTP server or sync Tanakh texts."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    command = args.command or "serve"
    data_dir = Path(args.data_dir)

    if command == "sync-tanakh":
        asyncio.run(_sync_tanakh(data_dir, include_english=not args.hebrew_only))
        return

    host = "0.0.0.0" if args.lan else args.host
    if args.reload:
        os.environ["SEFARIA_GAMES_DATA_DIR"] = str(data_dir)
        os.environ.setdefault("SEFARIA_GAMES_SECRET", secrets.token_urlsafe(32))
        reload_dirs = [str(_PACKAGES_DIR)] if _PACKAGES_DIR.is_dir() else None
        uvicorn.run(
            "server:app_create",
            host=host,
            port=args.port,
            factory=True,
            reload=True,
            reload_dirs=reload_dirs,
        )
        return

    app = app_create(data_dir=data_dir)
    uvicorn.run(app, host=host, port=args.port)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sefaria-games",
        description="Sefaria Games server and corpus utilities",
    )
    parser.add_argument("--data-dir", default="data", help="Runtime data directory (default: data)")
    parser.add_argument("--lan", action="store_true", help="Bind to 0.0.0.0 for LAN access")
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind (default: 8000)")
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Auto-reload when workspace packages change",
    )

    subparsers = parser.add_subparsers(dest="command")

    serve_cmd = subparsers.add_parser("serve", help="Run the HTTP server")
    serve_cmd.add_argument("--data-dir", default="data", help="Runtime data directory")
    serve_cmd.add_argument("--lan", action="store_true", help="Bind to 0.0.0.0 for LAN access")
    serve_cmd.add_argument("--host", default="127.0.0.1", help="Host address to bind")
    serve_cmd.add_argument("--port", type=int, default=8000, help="Port to bind")
    serve_cmd.add_argument(
        "--reload",
        action="store_true",
        help="Auto-reload when workspace packages change",
    )

    sync_cmd = subparsers.add_parser("sync-tanakh", help="Explicitly download Tanakh corpus files")
    sync_cmd.add_argument("--data-dir", default="data", help="Runtime data directory")
    sync_cmd.add_argument(
        "--hebrew-only",
        action="store_true",
        help="Download only the Hebrew Tanakh (skip JPS 1985 English)",
    )
    return parser


async def _sync_tanakh(data_dir: Path, *, include_english: bool) -> None:
    cache = sefaria.cache_open(data_dir / "cache.db")
    client = sefaria.sefaria_client_create(cache=cache)
    try:
        he_path = data_dir / "tanakh.json"
        print(f"Downloading Hebrew Tanakh to {he_path}...", flush=True)
        await sefaria.sefaria_tanakh_download(
            client,
            he_path,
            version=sefaria.DEFAULT_HEBREW_VERSION,
        )
        if include_english:
            en_path = data_dir / "tanakh_en_jps1985.json"
            print(f"Downloading JPS 1985 English Tanakh to {en_path}...", flush=True)
            await sefaria.sefaria_tanakh_download(
                client,
                en_path,
                version=sefaria.DEFAULT_ENGLISH_VERSION,
            )
    finally:
        await sefaria.sefaria_client_close(client)
        sefaria.cache_close(cache)
