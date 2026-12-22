"""Pure game logic: drawing verses, choosing hints and reading answers."""

import random
import re
from dataclasses import dataclass
from functools import cache

from corpus import CHAPTERS, Library, Verse, skeleton
from parshiot import PARSHIOT

MIN_WORDS = 3

SPLIT = ("Samuel", "Kings", "Chronicles")

ALIASES: dict[str, str] = {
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
# Multiword aliases that must not be split on spaces.
PHRASES = ("shir hashirim", "song of solomon", "שיר השירים", "divrei hayamim",
           "דברי הימים", "song of songs")  # fmt: skip

SECTIONS = {
    "Torah": list(CHAPTERS)[:5],
    "Nevi'im": list(CHAPTERS)[5:26],
    "Ketuvim": list(CHAPTERS)[26:],
}

PARTS = {"1": 1, "i": 1, "a": 1, "aleph": 1, "א": 1,
         "2": 2, "ii": 2, "b": 2, "bet": 2, "ב": 2}  # fmt: skip


@dataclass(frozen=True, eq=False)
class Deck:
    """The verses of one game mode, grouped by the answer each one expects."""

    units: dict[str, tuple[Verse, ...]]
    skeletons: dict[str, str]
    """Per unit, the space-padded consonantal skeleton used for uniqueness."""
    english: dict[str, str]
    glosses: dict[str, str]
    """Per unit, its normalized translation, checked for uniqueness too."""


@dataclass(frozen=True)
class Answer:
    book: str
    part: int | None = None
    chapter: int | None = None


@cache
def deck(library: Library, mode: str) -> Deck:
    """Group by book (all Tanakh) or by parasha (Torah only)."""
    if mode == "parasha":
        units = parasha_units(library)
    else:
        units = {}
        for book, verses in library.verses.items():
            family = book_family(book)
            units[family] = units.get(family, ()) + verses
    skeletons = {
        name: f" {skeleton(' '.join(w for v in verses for w in v.words))} "
        for name, verses in units.items()
    }
    glosses = {
        name: "".join(_gloss(library.english.get(v.ref, "")) for v in verses)
        for name, verses in units.items()
    }
    return Deck(units, skeletons, library.english, glosses)


def _gloss(text: str) -> str:
    return f" {' '.join(re.sub(r'[^a-z]+', ' ', text.lower()).split())} "


def parasha_units(library: Library) -> dict[str, tuple[Verse, ...]]:
    units = {}
    for i, (name, book, chapter, number, _) in enumerate(PARSHIOT):
        stop = (999, 0)
        if i + 1 < len(PARSHIOT) and PARSHIOT[i + 1][1] == book:
            stop = PARSHIOT[i + 1][2:4]
        verses = tuple(
            v
            for v in library.verses.get(book, ())
            if (chapter, number) <= (v.chapter, v.number) < stop
        )
        if verses:
            units[name] = verses
    return units


def draw(cards: Deck, review: list[str], review_rate: float) -> tuple[str, Verse]:
    """Pick a verse found in exactly one unit, along with that unit's name.

    Units are weighted by the square root of their length, a compromise between
    drowning in Psalms and seeing Obadiah every other week.
    """
    names = list(cards.units)
    reviewable = [name for name in names if name in review]
    if reviewable and random.random() < review_rate:
        names = reviewable
    weights = [len(cards.units[name]) ** 0.5 for name in names]
    for _ in range(10_000):
        name = random.choices(names, weights)[0]
        verse = random.choice(cards.units[name])
        if len(verse.words) >= MIN_WORDS and is_unique(cards, name, verse):
            return name, verse
    raise RuntimeError("no unique verse found")


def is_unique(cards: Deck, name: str, verse: Verse) -> bool:
    """Whether the verse, in either language, occurs only in the named unit.

    Distinct Hebrew can collapse into identical English, hence the second check.
    """
    needle = f" {skeleton(' '.join(verse.words))} "
    if [n for n, text in cards.skeletons.items() if needle in text] != [name]:
        return False
    if verse.ref not in cards.english:
        return True
    needle = _gloss(cards.english[verse.ref])
    return [n for n, text in cards.glosses.items() if needle in text] == [name]


def texts(cards: Deck, verse: Verse) -> dict[str, str | None]:
    return {"he": " ".join(verse.words), "en": cards.english.get(verse.ref)}


def neighbor(cards: Deck, name: str, verse: Verse) -> tuple[str, Verse]:
    """An adjacent verse from the same unit, so the hint cannot mislead."""
    verses = cards.units[name]
    i = verses.index(verse)
    if i + 1 < len(verses):
        return "The following verse", verses[i + 1]
    return "The preceding verse", verses[i - 1]


def section(book: str) -> str:
    return next(name for name, books in SECTIONS.items() if book in books)


def book_family(book: str) -> str:
    return re.sub(r"^I{1,2} ", "", book)


def chapter_matches(answer: Answer, verse: Verse) -> bool:
    part = None
    if book_family(verse.book) in SPLIT:
        part = 2 if verse.book.startswith("II ") else 1
    return answer.part == part and answer.chapter == verse.chapter


def parse(text: str) -> Answer | None:
    """Read e.g. ``II Kings 4``, ``shmuel b 12``, ``תהלים כג`` or ``job``."""
    text = " ".join(re.sub(r"[^a-z0-9א-ת]+", " ", text.lower()).split())
    for name, book in _names():
        match = re.search(rf"(?:^| ){name}(?= |$)", text)
        if not match:
            continue
        before = text[: match.start()].split()
        after = text[match.end() :].split()
        part = None
        if book in SPLIT:
            if before and before[-1] in PARTS:
                part = PARTS[before.pop()]
            elif after and after[0] in PARTS:
                part = PARTS[after.pop(0)]
        if before or len(after) > 1:
            return None
        chapter = _number(after[0]) if after else None
        if after and chapter is None:
            return None
        return Answer(book, part, chapter)
    return None


def parse_parasha(text: str) -> str | None:
    """Match a parasha name, ignoring spacing, punctuation and a "parashat" prefix."""
    key = re.sub(r"^(parashat|parshat|parshas|parasha|פרשת)", "", _squash(text))
    for name, *_, aliases in PARSHIOT:
        if key in map(_squash, [name, *aliases.split(",")]):
            return name
    return None


def _squash(text: str) -> str:
    return re.sub(r"[^a-zא-ת]", "", text.lower())


def _names() -> list[tuple[str, str]]:
    """All accepted spellings, longest first."""
    names = []
    for book, aliases in ALIASES.items():
        rest = aliases
        for phrase in PHRASES:
            if phrase in rest:
                names.append((phrase, book))
                rest = rest.replace(phrase, "")
        names += [(alias, book) for alias in [book.lower(), *rest.split()]]
    return sorted(names, key=lambda pair: -len(pair[0]))


def _number(token: str) -> int | None:
    """Arabic digits or a Hebrew numeral."""
    if token.isdigit():
        return int(token)
    letters = "אבגדהוזחטיכלמנסעפצק"
    values = [*range(1, 10), *range(10, 100, 10), 100]
    table = dict(zip(letters, values)) | dict(zip("ךםןףץ", (20, 40, 50, 80, 90)))
    if token and all(ch in table for ch in token):
        return sum(table[ch] for ch in token)
    return None
