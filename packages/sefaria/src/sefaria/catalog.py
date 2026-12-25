"""Canonical Tanakh catalog, Hebrew display names, and Sefaria URL helpers."""

import re

__all__ = [
    "BOOK_FAMILIES",
    "BOOK_HE",
    "BOOK_ORDER",
    "CHAPTERS",
    "DEFAULT_ENGLISH_VERSION",
    "DEFAULT_HEBREW_VERSION",
    "SEFARIA_API_BASE",
    "SEFARIA_WEB_BASE",
    "TANAKH_SECTIONS",
    "TANAKH_SECTIONS_HE",
    "book_family",
    "book_he",
    "book_section",
    "section_he",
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

TANAKH_SECTIONS_HE: dict[str, str] = {
    "Torah": "תורה",
    "Nevi'im": "נביאים",
    "Ketuvim": "כתובים",
}

BOOK_HE: dict[str, str] = {
    "Genesis": "בראשית",
    "Exodus": "שמות",
    "Leviticus": "ויקרא",
    "Numbers": "במדבר",
    "Deuteronomy": "דברים",
    "Joshua": "יהושע",
    "Judges": "שופטים",
    "Samuel": "שמואל",
    "I Samuel": "שמואל א",
    "II Samuel": "שמואל ב",
    "Kings": "מלכים",
    "I Kings": "מלכים א",
    "II Kings": "מלכים ב",
    "Isaiah": "ישעיהו",
    "Jeremiah": "ירמיהו",
    "Ezekiel": "יחזקאל",
    "Hosea": "הושע",
    "Joel": "יואל",
    "Amos": "עמוס",
    "Obadiah": "עובדיה",
    "Jonah": "יונה",
    "Micah": "מיכה",
    "Nahum": "נחום",
    "Habakkuk": "חבקוק",
    "Zephaniah": "צפניה",
    "Haggai": "חגי",
    "Zechariah": "זכריה",
    "Malachi": "מלאכי",
    "Psalms": "תהלים",
    "Proverbs": "משלי",
    "Job": "איוב",
    "Song of Songs": "שיר השירים",
    "Ruth": "רות",
    "Lamentations": "איכה",
    "Ecclesiastes": "קהלת",
    "Esther": "אסתר",
    "Daniel": "דניאל",
    "Ezra": "עזרא",
    "Nehemiah": "נחמיה",
    "Chronicles": "דברי הימים",
    "I Chronicles": "דברי הימים א",
    "II Chronicles": "דברי הימים ב",
}
"""Canonical Hebrew display names for all 39 Tanakh books and 3 split-book families."""


def book_family(book: str) -> str:
    """Collapse ``I``/``II`` prefixes so split books share one family name."""
    return re.sub(r"^I{1,2} ", "", book)


BOOK_FAMILIES: tuple[str, ...] = tuple(dict.fromkeys(book_family(book) for book in BOOK_ORDER))
"""The 36 canonical Tanakh book families in order (I/II Samuel, Kings, Chronicles merged)."""


def book_section(book: str) -> str:
    """Return ``Torah``, ``Nevi'im``, or ``Ketuvim`` for a canonical book or family name."""
    return _BOOK_SECTIONS[book]


def book_he(book: str) -> str:
    """Return the canonical Hebrew display name for a Tanakh book or book family."""
    return BOOK_HE[book]


def section_he(section: str) -> str:
    """Return the canonical Hebrew display name for a Tanakh section."""
    return TANAKH_SECTIONS_HE[section]


def sefaria_ref_url(book: str, chapter: int, verse: int) -> str:
    """Build the canonical Sefaria web URL for a specific verse."""
    slug = f"{book}.{chapter}.{verse}".replace(" ", "_")
    return f"{SEFARIA_WEB_BASE}{slug}"


_BOOK_SECTIONS: dict[str, str] = {
    key: section
    for section, books in TANAKH_SECTIONS.items()
    for book in books
    for key in (book, book_family(book))
}
