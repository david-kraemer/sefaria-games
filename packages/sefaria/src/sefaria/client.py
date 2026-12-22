"""Async Sefaria API client with lazy caching, singleflight, QPM limiting, and licensing."""

import asyncio
import dataclasses
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from .cache import CacheHandle, cache_get, cache_put
from .catalog import CHAPTERS, SEFARIA_API_BASE, SEFARIA_WEB_BASE
from .license import (
    Attribution,
    attribution_from_version,
    attribution_to_dict,
    license_is_allowed,
)
from .limiter import RateLimiter, RateLimitError, limiter_acquire, limiter_create
from .text import Verse, text_clean_hebrew

__all__ = [
    "LicenseRejectedError",
    "SefariaClient",
    "SefariaError",
    "TextResult",
    "sefaria_client_close",
    "sefaria_client_create",
    "sefaria_rashi_fetch",
    "sefaria_tanakh_download",
    "sefaria_text_fetch",
]

type SleepFn = Callable[[float], Awaitable[None]]


class SefariaError(Exception):
    """Base error raised for Sefaria upstream or response failures."""


class LicenseRejectedError(SefariaError):
    """Raised when a Sefaria text version does not have an allowed non-commercial license."""


@dataclasses.dataclass(frozen=True)
class TextResult:
    """A fetched Sefaria text payload paired with license attribution and canonical URL."""

    ref: str
    text: Any
    attribution: Attribution
    url: str


@dataclasses.dataclass
class SefariaClient:
    """Thin async I/O handle coordinating HTTP, caching, rate limiting, and singleflight."""

    http: httpx.AsyncClient
    owns_http: bool
    cache: CacheHandle | None
    limiter: RateLimiter
    inflight: dict[str, asyncio.Future[TextResult]]
    base_url: str
    default_ttl_seconds: float
    max_retries: int
    backoff_base_seconds: float
    sleep: SleepFn


def sefaria_client_create(
    *,
    cache: CacheHandle | None = None,
    http_client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    limiter: RateLimiter | None = None,
    base_url: str = SEFARIA_API_BASE,
    api_key: str | None = None,
    timeout_seconds: float = 15.0,
    default_ttl_seconds: float = 86400.0 * 7,
    max_retries: int = 3,
    backoff_base_seconds: float = 0.25,
    sleep: SleepFn | None = None,
) -> SefariaClient:
    """Create an async Sefaria client handle."""
    owns_http = http_client is None
    resolved_key = os.environ.get("SEFARIA_API_KEY") if api_key is None else api_key
    headers = {"x-api-key": resolved_key} if resolved_key else None
    http = (
        http_client
        if http_client is not None
        else httpx.AsyncClient(timeout=timeout_seconds, transport=transport, headers=headers)
    )
    return SefariaClient(
        http=http,
        owns_http=owns_http,
        cache=cache,
        limiter=limiter_create() if limiter is None else limiter,
        inflight={},
        base_url=base_url.rstrip("/") + "/",
        default_ttl_seconds=default_ttl_seconds,
        max_retries=max_retries,
        backoff_base_seconds=backoff_base_seconds,
        sleep=asyncio.sleep if sleep is None else sleep,
    )


async def sefaria_client_close(client: SefariaClient) -> None:
    """Close the underlying HTTP client if owned by this handle."""
    if client.owns_http:
        await client.http.aclose()


async def sefaria_text_fetch(
    client: SefariaClient,
    ref: str,
    *,
    version: str | None = None,
    ttl_seconds: float | None = None,
    enforce_license: bool = True,
) -> TextResult:
    """Fetch a Sefaria text via lazy cache, singleflight deduplication, and QPM budget."""
    key = f"text:{ref}:{version or ''}"
    url = _canonical_url(ref)

    if client.cache is not None:
        cached = await cache_get(client.cache, key)
        if cached is not None:
            attribution = cached.attribution or Attribution(version_title="", license="", url=url)
            if enforce_license and not license_is_allowed(attribution.license):
                raise LicenseRejectedError(
                    f"Disallowed Sefaria license {attribution.license!r} for {ref}"
                )
            return TextResult(ref=ref, text=cached.payload, attribution=attribution, url=url)

    existing = client.inflight.get(key)
    if existing is not None:
        return await asyncio.shield(existing)

    loop = asyncio.get_running_loop()
    future: asyncio.Future[TextResult] = loop.create_future()
    future.add_done_callback(_consume_future_exception)
    client.inflight[key] = future
    try:
        result = await _fetch_text_upstream(
            client,
            ref=ref,
            version=version,
            url=url,
            enforce_license=enforce_license,
        )
        if client.cache is not None:
            ttl = client.default_ttl_seconds if ttl_seconds is None else ttl_seconds
            await cache_put(
                client.cache,
                key,
                result.text,
                ttl_seconds=ttl,
                attribution=result.attribution,
            )
        if not future.done():
            future.set_result(result)
        return result
    except BaseException as exc:
        if not future.done():
            future.set_exception(exc)
        raise
    finally:
        if client.inflight.get(key) is future:
            del client.inflight[key]


async def sefaria_rashi_fetch(
    client: SefariaClient,
    verse: Verse,
) -> tuple[str, Attribution] | None:
    """Fetch and clean Rashi's Hebrew comments on a verse, or None if unavailable."""
    ref = f"Rashi on {verse.book}.{verse.chapter}.{verse.number}"
    try:
        result = await sefaria_text_fetch(client, ref, version="hebrew", enforce_license=True)
    except httpx.HTTPError, SefariaError, RateLimitError, ValueError, KeyError, IndexError:
        return None
    comments = result.text
    if isinstance(comments, str):
        comments = [comments]
    if not isinstance(comments, list):
        return None
    cleaned = text_clean_hebrew(" ".join(c for c in comments if isinstance(c, str)))
    if not cleaned:
        return None
    return cleaned, result.attribution


async def sefaria_tanakh_download(
    client: SefariaClient,
    path: Path,
    *,
    version: str,
    enforce_license: bool = True,
) -> Attribution | None:
    """Download all 39 Tanakh books atomically for explicit offline/CLI corpus sync."""
    books: dict[str, list[list[str]]] = {}
    attribution: Attribution | None = None
    for book, expected_chapters in CHAPTERS.items():
        result = await sefaria_text_fetch(
            client,
            book,
            version=version,
            enforce_license=enforce_license,
        )
        chapters = result.text
        if not isinstance(chapters, list) or len(chapters) != expected_chapters:
            raise SefariaError(f"Incomplete text for {book}")
        books[book] = chapters
        if attribution is None:
            attribution = result.attribution

    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"books": books}
    if attribution is not None:
        payload["attribution"] = attribution_to_dict(attribution)
    partial = path.with_suffix(path.suffix + ".part")
    partial.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)
    return attribution


async def _fetch_text_upstream(
    client: SefariaClient,
    *,
    ref: str,
    version: str | None,
    url: str,
    enforce_license: bool,
) -> TextResult:
    params = {"version": version} if version else None
    response = await _request_with_backoff(client, ref, params=params)
    data = response.json()
    versions = data.get("versions") if isinstance(data, dict) else None
    if not isinstance(versions, list) or not versions or not isinstance(versions[0], dict):
        raise SefariaError(f"No text versions returned for {ref}")
    first = versions[0]
    attribution = attribution_from_version(first, url=url)
    if enforce_license and not license_is_allowed(attribution.license):
        raise LicenseRejectedError(f"Disallowed Sefaria license {attribution.license!r} for {ref}")
    if "text" not in first:
        raise SefariaError(f"Missing text payload for {ref}")
    return TextResult(ref=ref, text=first["text"], attribution=attribution, url=url)


async def _request_with_backoff(
    client: SefariaClient,
    ref: str,
    *,
    params: dict[str, str] | None,
) -> httpx.Response:
    endpoint = f"{client.base_url}{ref}"
    for attempt in range(client.max_retries + 1):
        await limiter_acquire(client.limiter)
        response = await client.http.get(endpoint, params=params)
        if response.status_code not in (429, 500, 502, 503, 504):
            response.raise_for_status()
            return response
        if attempt == client.max_retries:
            response.raise_for_status()
        delay = _retry_delay(response, client.backoff_base_seconds, attempt)
        await client.sleep(delay)
    raise SefariaError(f"Failed to fetch {ref}")


def _retry_delay(response: httpx.Response, base: float, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after is not None:
        try:
            parsed = float(retry_after)
            if parsed >= 0:
                return min(parsed, 10.0)
        except ValueError:
            pass
    return base * (2**attempt)


def _canonical_url(ref: str) -> str:
    return f"{SEFARIA_WEB_BASE}{ref.replace(' ', '_')}"


def _consume_future_exception(future: asyncio.Future[Any]) -> None:
    if not future.cancelled():
        future.exception()
