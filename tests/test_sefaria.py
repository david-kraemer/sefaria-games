"""Offline tests for the sefaria package: cleaning, catalog, parsing, decks, cache, and QPM."""

import asyncio
import random
from pathlib import Path

import httpx
import pytest
import sefaria
from sefaria import Attribution, BookAnswer, LicenseRejectedError, RateLimitError, Verse

SAMPLE_RAW = {
    "I Samuel": [["אָלֶף בֵּית גִּימֶל דָּלֶת", "הֵא זַיִן חֵית"]],
    "II Samuel": [["אָלֶף בֵּית גִּימֶל", "טֵית כָּף לָמֶד"]],
    "Psalms": [["מֵם נוּן סָמֶךְ עַיִן פֵּא צָדִי קוֹף", "רֵישׁ שִׁין תָּו"]],
}


def test_clean_hebrew_keeps_qere_drops_ketiv_and_markup() -> None:
    assert sefaria.text_clean_hebrew("<b>אָ֑ב</b> (גד) [הו]׃ {פ}") == "אָב הו"


def test_skeleton_ignores_vowels_maqaf_vav_and_yod() -> None:
    assert sefaria.text_skeleton("בְּרֵאשִׁ֖ית בָּרָא־אֱלֹהִים תּוֹרָה") == "בראשת ברא אלהם תרה"


def test_clean_english_strips_nested_footnotes() -> None:
    raw = (
        'the chieftains<sup class="footnote-marker">a</sup>'
        '<i class="footnote">See <i>Judg.</i> 2.</i> ruled,<br>'
        "and the <span>L<small>ORD</small></span> <i>spoke</i>"
        '<sup class="endFootnote">-a</sup><sup>b</sup>'
    )
    assert sefaria.text_clean_english(raw) == "the chieftains ruled, and the LORD spoke"


@pytest.mark.parametrize(
    ("license_name", "expected"),
    [
        ("Public Domain", True),
        ("CC0", True),
        ("CC-BY", True),
        ("CC-BY 4.0", True),
        ("CC-BY-NC", True),
        ("CC-BY-NC 4.0", True),
        ("CC-BY-SA", True),
        ("Copyrighted", False),
        ("CC-BY-NC-ND", False),
        ("All Rights Reserved", False),
        ("", False),
        (None, False),
    ],
)
def test_license_filtering_fails_closed(license_name: str | None, expected: bool) -> None:
    assert sefaria.license_is_allowed(license_name) is expected


async def test_cache_hit_and_ttl_expiry(tmp_path: Path) -> None:
    cache = sefaria.cache_open(tmp_path / "cache.db")
    try:
        attr = Attribution(version_title="Tanach", license="Public Domain")
        await sefaria.cache_put(
            cache,
            "k1",
            ["verse"],
            ttl_seconds=60.0,
            attribution=attr,
            now=1000.0,
        )
        hit = await sefaria.cache_get(cache, "k1", now=1059.0)
        assert hit is not None
        assert hit.payload == ["verse"]
        assert hit.attribution == attr

        # Upsert replaces existing payload and refreshes expiry.
        await sefaria.cache_put(
            cache,
            "k1",
            ["verse-v2"],
            ttl_seconds=60.0,
            attribution=None,
            now=1020.0,
        )
        updated = await sefaria.cache_get(cache, "k1", now=1079.0)
        assert updated is not None
        assert updated.payload == ["verse-v2"]
        assert updated.attribution is None

        expired = await sefaria.cache_get(cache, "k1", now=1080.0)
        assert expired is None

        await sefaria.cache_put(cache, "k2", {"ok": True}, ttl_seconds=60.0, now=1000.0)
        await sefaria.cache_delete(cache, "k2")
        assert await sefaria.cache_get(cache, "k2", now=1001.0) is None
    finally:
        sefaria.cache_close(cache)


async def test_limiter_paces_and_fails_fast() -> None:
    now = 0.0
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        nonlocal now
        sleeps.append(seconds)
        now += seconds

    limiter = sefaria.limiter_create(
        qpm=60.0,
        burst=1.0,
        max_wait_seconds=1.5,
        clock=lambda: now,
        sleep=fake_sleep,
    )
    assert await sefaria.limiter_acquire(limiter) == 0.0
    assert await sefaria.limiter_acquire(limiter) == pytest.approx(1.0)
    assert sleeps == [pytest.approx(1.0)]

    # Burst exhausted at t=1.0; waiting 2.0s for cost=2 exceeds max_wait_seconds=1.5.
    with pytest.raises(RateLimitError):
        await sefaria.limiter_acquire(limiter, cost=2.0)


async def test_client_lazy_cache_singleflight_and_retry(tmp_path: Path) -> None:
    calls = 0
    sleep_delays: list[float] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0.1"})
        started.set()
        await release.wait()
        return httpx.Response(
            200,
            json={
                "versions": [
                    {
                        "versionTitle": "Rashi on Torah",
                        "license": "CC-BY",
                        "versionSource": "https://www.sefaria.org",
                        "text": ["<b>פֵּירוּשׁ</b> {פ}"],
                    }
                ]
            },
        )

    async def fake_sleep(seconds: float) -> None:
        sleep_delays.append(seconds)

    cache = sefaria.cache_open(tmp_path / "cache.db")
    client = sefaria.sefaria_client_create(
        cache=cache,
        transport=httpx.MockTransport(handler),
        limiter=sefaria.limiter_create(qpm=600.0, burst=10.0, sleep=fake_sleep),
        sleep=fake_sleep,
    )
    try:
        tasks = [
            asyncio.create_task(
                sefaria.sefaria_text_fetch(client, "Rashi on Genesis.1.1", version="hebrew")
            )
            for _ in range(5)
        ]
        await started.wait()
        release.set()
        results = await asyncio.gather(*tasks)

        # Singleflight coalesced all 5 concurrent callers into 1 logical fetch (1 retry + 1 OK).
        assert calls == 2
        assert sleep_delays == [pytest.approx(0.1)]
        assert all(r.attribution.license == "CC-BY" for r in results)

        # Subsequent call hits SQLite cache with zero additional upstream HTTP requests.
        cached = await sefaria.sefaria_text_fetch(client, "Rashi on Genesis.1.1", version="hebrew")
        assert calls == 2
        assert cached.text == ["<b>פֵּירוּשׁ</b> {פ}"]
    finally:
        await sefaria.sefaria_client_close(client)
        sefaria.cache_close(cache)


async def test_client_rejects_copyrighted_license_and_rashi_degrades() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "versions": [
                    {
                        "versionTitle": "Proprietary Edition",
                        "license": "Copyrighted",
                        "text": ["Secret commentary"],
                    }
                ]
            },
        )

    client = sefaria.sefaria_client_create(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(LicenseRejectedError):
            await sefaria.sefaria_text_fetch(client, "Rashi on Genesis.1.1", version="hebrew")

        verse = Verse("Genesis", 1, 1, ("בְּרֵאשִׁית", "בָּרָא", "אֱלֹהִים"))
        assert await sefaria.sefaria_rashi_fetch(client, verse) is None
    finally:
        await sefaria.sefaria_client_close(client)


async def test_client_sends_api_key_header_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("x-api-key"))
        return httpx.Response(
            200,
            json={"versions": [{"versionTitle": "V", "license": "CC0", "text": ["ok"]}]},
        )

    monkeypatch.setenv("SEFARIA_API_KEY", "sfr_test_key")
    client = sefaria.sefaria_client_create(transport=httpx.MockTransport(handler))
    try:
        await sefaria.sefaria_text_fetch(client, "Genesis.1.1")
        assert seen_headers == ["sfr_test_key"]
    finally:
        await sefaria.sefaria_client_close(client)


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
    assert sefaria.book_parse(text) == expected


def test_canonical_books_parse_and_map_to_sections() -> None:
    assert len(sefaria.BOOK_ORDER) == 39
    assert len(sefaria.BOOK_FAMILIES) == 36
    for book in sefaria.BOOK_ORDER:
        family = sefaria.book_family(book)
        parsed = sefaria.book_parse(family)
        assert parsed is not None
        assert parsed.book == family
        assert sefaria.book_section(book) == sefaria.book_section(family)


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
    assert sefaria.parasha_parse(text) == expected


def test_parshiot_partition_the_torah() -> None:
    raw = {
        book: [["א ב ג"] * 60 for _ in range(sefaria.CHAPTERS[book])]
        for book in sefaria.TANAKH_SECTIONS["Torah"]
    }
    library = sefaria.library_index(raw)
    units = sefaria.parasha_units(library)
    assert len(units) == len(sefaria.PARSHIOT) == len(sefaria.PARASHA_ORDER) == 54
    assert sum(len(v) for v in units.values()) == sum(len(v) for v in library.verses.values())
    assert sefaria.parasha_book("Bereshit") == "Genesis"
    assert sefaria.parasha_book("V'Zot HaBerachah") == "Deuteronomy"


def test_uniqueness_ignores_plene_spelling_and_split_part() -> None:
    library = sefaria.library_index(SAMPLE_RAW | {"Job": [["אלף בת גמל דלת"]]})
    deck = sefaria.deck_build(library, "book")
    first = library.verses["I Samuel"][0]
    second = library.verses["II Samuel"][1]
    assert not sefaria.deck_is_unique(deck, "Samuel", first)
    assert sefaria.deck_is_unique(deck, "Samuel", second)


def test_identical_english_gloss_is_rejected() -> None:
    library = sefaria.library_index(SAMPLE_RAW, {"I Samuel": [["Same."]], "Psalms": [["Same!"]]})
    deck = sefaria.deck_build(library, "book")
    verse = library.verses["I Samuel"][0]
    assert not sefaria.deck_is_unique(deck, "Samuel", verse)
    assert sefaria.deck_texts(deck, verse).en == "Same."


def test_review_miss_weighting_prefers_missed_units() -> None:
    library = sefaria.library_index(SAMPLE_RAW)
    deck = sefaria.deck_build(library, "book")
    rng = random.Random(42)
    for _ in range(20):
        unit_name, _ = sefaria.deck_draw(deck, rng=rng, review=("Psalms",), review_rate=1.0)
        assert unit_name == "Psalms"
