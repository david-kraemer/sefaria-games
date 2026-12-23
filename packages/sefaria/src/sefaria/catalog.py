"""Canonical Tanakh catalog and Sefaria URL helpers."""

import re

__all__ = [
    "BOOK_FAMILIES",
    "BOOK_ORDER",
    "CHAPTERS",
    "DEFAULT_ENGLISH_VERSION",
    "DEFAULT_HEBREW_VERSION",
    "SEFARIA_API_BASE",
    "SEFARIA_WEB_BASE",
    "TANAKH_SECTIONS",
    "book_family",
    "book_section",
    "sefaria_ref_url",
]

SEFARIA_API_BASE = "https://www.sefaria.org/api/v3/texts/"
SEFARIA_WEB_BASE = "https://www.sefaria.org/"

DEFAULT_HEBREW_VERSION = "hebrew|Tanach with Nikkud"
DEFAULT_ENGLISH_VERSION = "english|Tanakh: The Holy Scriptures, published by JPS"

CHAPTERS: dict[str, int] = {
    "Genesis": 50,
    "Exodus": 40,
    "Leviticus": 27,
    "Numbers": 36,
    "Deuteronomy": 34,
    "Joshua": 24,
    "Judges": 21,
    "I Samuel": 31,
    "II Samuel": 24,
    "I Kings": 22,
    "II Kings": 25,
    "Isaiah": 66,
    "Jeremiah": 52,
    "Ezekiel": 48,
    "Hosea": 14,
    "Joel": 4,
    "Amos": 9,
    "Obadiah": 1,
    "Jonah": 4,
    "Micah": 7,
    "Nahum": 3,
    "Habakkuk": 3,
    "Zephaniah": 3,
    "Haggai": 2,
    "Zechariah": 14,
    "Malachi": 3,
    "Psalms": 150,
    "Proverbs": 31,
    "Job": 42,
    "Song of Songs": 8,
    "Ruth": 4,
    "Lamentations": 5,
    "Ecclesiastes": 12,
    "Esther": 10,
    "Daniel": 12,
    "Ezra": 10,
    "Nehemiah": 13,
    "I Chronicles": 29,
    "II Chronicles": 36,
}
"""Canonical Tanakh order with chapter counts used to reject partial downloads."""

BOOK_ORDER: tuple[str, ...] = tuple(CHAPTERS)
"""All 39 canonical Tanakh books in order."""

TANAKH_SECTIONS: dict[str, tuple[str, ...]] = {
    "Torah": BOOK_ORDER[:5],
    "Nevi'im": BOOK_ORDER[5:26],
    "Ketuvim": BOOK_ORDER[26:],
}


def book_family(book: str) -> str:
    """Collapse ``I``/``II`` prefixes so split books share one family name."""
    return re.sub(r"^I{1,2} ", "", book)


BOOK_FAMILIES: tuple[str, ...] = tuple(dict.fromkeys(book_family(book) for book in BOOK_ORDER))
"""The 36 canonical Tanakh book families in order (I/II Samuel, Kings, Chronicles merged)."""


def book_section(book: str) -> str:
    """Return ``Torah``, ``Nevi'im``, or ``Ketuvim`` for a canonical book or family name."""
    family = book_family(book)
    for name, books in TANAKH_SECTIONS.items():
        if book in books or any(book_family(b) == family for b in books):
            return name
    raise KeyError(f"Unknown Tanakh book: {book!r}")


def sefaria_ref_url(book: str, chapter: int, verse: int) -> str:
    """Build the canonical Sefaria web URL for a specific verse."""
    slug = f"{book}.{chapter}.{verse}".replace(" ", "_")
    return f"{SEFARIA_WEB_BASE}{slug}"
