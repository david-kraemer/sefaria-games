"""Book, chapter, Hebrew numeral, and parasha answer parsing."""

import dataclasses
import re

import sefaria
from sefaria import Verse

from .parshiot import PARSHIOT

__all__ = [
    "BOOK_ALIASES",
    "BOOK_PARTS",
    "BOOK_PHRASES",
    "BookAnswer",
    "SPLIT_BOOKS",
    "book_chapter_matches",
    "book_family",
    "book_parse",
    "book_section",
    "parasha_parse",
]

SPLIT_BOOKS: tuple[str, ...] = ("Samuel", "Kings", "Chronicles")

BOOK_ALIASES: dict[str, str] = {
    "Genesis": "bereshit bereishit bereishis breishit בראשית",
    "Exodus": "shemot shemos שמות",
    "Leviticus": "vayikra ויקרא",
    "Numbers": "bamidbar bemidbar במדבר",
    "Deuteronomy": "devarim dvarim דברים",
    "Joshua": "yehoshua יהושע",
    "Judges": "shoftim shofetim שופטים",
    "Samuel": "shmuel shemuel sam שמואל",
    "Kings": "melachim melakhim מלכים",
    "Isaiah": "yeshayahu yeshaya ישעיהו ישעיה",
    "Jeremiah": "yirmiyahu yirmiyah yirmeyahu ירמיהו ירמיה",
    "Ezekiel": "yechezkel yehezkel יחזקאל",
    "Hosea": "hoshea הושע",
    "Joel": "yoel יואל",
    "Amos": "עמוס",
    "Obadiah": "ovadiah ovadya עובדיה",
    "Jonah": "yonah יונה",
    "Micah": "michah mikhah מיכה",
    "Nahum": "nachum נחום",
    "Habakkuk": "chavakuk habakuk חבקוק",
    "Zephaniah": "tzefaniah zefaniah צפניה",
    "Haggai": "chaggai chagai חגי",
    "Zechariah": "zecharya zekharyah זכריה",
    "Malachi": "malakhi מלאכי",
    "Psalms": "psalm tehillim tehilim תהלים תהילים",
    "Proverbs": "mishlei mishle משלי",
    "Job": "iyov iyyov איוב",
    "Song of Songs": "shir hashirim song of solomon canticles שיר השירים",
    "Ruth": "rut רות",
    "Lamentations": "eicha eikhah איכה",
    "Ecclesiastes": "kohelet koheles qohelet קהלת",
    "Esther": "ester אסתר",
    "Daniel": "doniel דניאל",
    "Ezra": "עזרא",
    "Nehemiah": "nechemiah nehemya נחמיה",
    "Chronicles": "divrei hayamim dh דברי הימים",
}

BOOK_PHRASES: tuple[str, ...] = (
    "shir hashirim",
    "song of solomon",
    "שיר השירים",
    "divrei hayamim",
    "דברי הימים",
    "song of songs",
)

BOOK_PARTS: dict[str, int] = {
    "1": 1,
    "i": 1,
    "a": 1,
    "aleph": 1,
    "א": 1,
    "2": 2,
    "ii": 2,
    "b": 2,
    "bet": 2,
    "ב": 2,
}


@dataclasses.dataclass(frozen=True)
class BookAnswer:
    """Parsed player guess for book mode (with optional split-book part and chapter)."""

    book: str
    part: int | None = None
    chapter: int | None = None


def book_parse(text: str) -> BookAnswer | None:
    """Parse e.g. ``II Kings 4``, ``shmuel b 12``, ``תהלים כג``, or ``job``."""
    cleaned = " ".join(re.sub(r"[^a-z0-9א-ת]+", " ", text.lower()).split())
    for name, book in _book_names():
        match = re.search(rf"(?:^| ){re.escape(name)}(?= |$)", cleaned)
        if not match:
            continue
        before = cleaned[: match.start()].split()
        after = cleaned[match.end() :].split()
        part: int | None = None
        if book in SPLIT_BOOKS:
            if before and before[-1] in BOOK_PARTS:
                part = BOOK_PARTS[before.pop()]
            elif after and after[0] in BOOK_PARTS:
                part = BOOK_PARTS[after.pop(0)]
        if before or len(after) > 1:
            return None
        chapter = _parse_number(after[0]) if after else None
        if after and chapter is None:
            return None
        return BookAnswer(book=book, part=part, chapter=chapter)
    return None


def parasha_parse(text: str) -> str | None:
    """Match a parasha name, ignoring spacing, punctuation, and a ``parashat`` prefix."""
    key = re.sub(r"^(parashat|parshat|parshas|parasha|פרשת)", "", _text_squash(text))
    for name, *_, aliases in PARSHIOT:
        candidates = (_text_squash(c) for c in (name, *aliases.split(",")))
        if key in candidates:
            return name
    return None


def book_family(book: str) -> str:
    """Collapse ``I``/``II`` prefixes so split books share one family name."""
    return re.sub(r"^I{1,2} ", "", book)


def book_section(book: str) -> str:
    """Return ``Torah``, ``Nevi'im``, or ``Ketuvim`` for a canonical book name."""
    return next(name for name, books in sefaria.TANAKH_SECTIONS.items() if book in books)


def book_chapter_matches(answer: BookAnswer, verse: Verse) -> bool:
    """Return True when the guessed chapter (and part for split books) matches ``verse``."""
    expected_part: int | None = None
    if book_family(verse.book) in SPLIT_BOOKS:
        expected_part = 2 if verse.book.startswith("II ") else 1
    return answer.part == expected_part and answer.chapter == verse.chapter


def _text_squash(text: str) -> str:
    return re.sub(r"[^a-zא-ת]", "", text.lower())


def _book_names() -> list[tuple[str, str]]:
    """All accepted book spellings, longest first."""
    names: list[tuple[str, str]] = []
    for book, aliases in BOOK_ALIASES.items():
        rest = aliases
        for phrase in BOOK_PHRASES:
            if phrase in rest:
                names.append((phrase, book))
                rest = rest.replace(phrase, "")
        names.extend((alias, book) for alias in (book.lower(), *rest.split()))
    return sorted(names, key=lambda pair: -len(pair[0]))


def _parse_number(token: str) -> int | None:
    """Parse Arabic digits or a Hebrew gematria numeral."""
    if token.isdigit():
        return int(token)
    letters = "אבגדהוזחטיכלמנסעפצק"
    values = [*range(1, 10), *range(10, 100, 10), 100]
    table = dict(zip(letters, values, strict=True)) | dict(
        zip("ךםןףץ", (20, 40, 50, 80, 90), strict=True)
    )
    if token and all(ch in table for ch in token):
        return sum(table[ch] for ch in token)
    return None
