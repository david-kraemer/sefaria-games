"""Fetch, clean and cache the Hebrew Tanakh (and Rashi) from Sefaria."""

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from html.parser import HTMLParser
from pathlib import Path

import httpx

API = "https://www.sefaria.org/api/v3/texts/"
VERSION = "hebrew|Tanach with Nikkud"
ENGLISH_VERSION = "english|Tanakh: The Holy Scriptures, published by JPS"
ENGLISH_CACHE = "tanakh_en_jps1985.json"

CHAPTERS: dict[str, int] = {
    "Genesis": 50, "Exodus": 40, "Leviticus": 27, "Numbers": 36,
    "Deuteronomy": 34, "Joshua": 24, "Judges": 21, "I Samuel": 31,
    "II Samuel": 24, "I Kings": 22, "II Kings": 25, "Isaiah": 66,
    "Jeremiah": 52, "Ezekiel": 48, "Hosea": 14, "Joel": 4, "Amos": 9,
    "Obadiah": 1, "Jonah": 4, "Micah": 7, "Nahum": 3, "Habakkuk": 3,
    "Zephaniah": 3, "Haggai": 2, "Zechariah": 14, "Malachi": 3,
    "Psalms": 150, "Proverbs": 31, "Job": 42, "Song of Songs": 8, "Ruth": 4,
    "Lamentations": 5, "Ecclesiastes": 12, "Esther": 10, "Daniel": 12,
    "Ezra": 10, "Nehemiah": 13, "I Chronicles": 29, "II Chronicles": 36,
}  # fmt: skip
"""Canonical order, with chapter counts used to reject partial downloads."""


@dataclass(frozen=True)
class Verse:
    book: str
    chapter: int
    number: int
    words: tuple[str, ...]

    @property
    def ref(self) -> str:
        return f"{self.book} {self.chapter}:{self.number}"


@dataclass(frozen=True, eq=False)
class Library:
    verses: dict[str, tuple[Verse, ...]]
    english: dict[str, str]
    """JPS 1985, keyed by verse reference."""


@cache
def library(path: Path) -> Library:
    """Load both cached texts, downloading whichever is absent."""
    english_path = path.with_name(ENGLISH_CACHE)
    for target, version in ((path, VERSION), (english_path, ENGLISH_VERSION)):
        if not target.exists():
            save_tanakh(target, version)
    return index(
        json.loads(path.read_text(encoding="utf-8")),
        json.loads(english_path.read_text(encoding="utf-8")),
    )


def index(
    raw: dict[str, list[list[str]]],
    raw_english: dict[str, list[list[str]]] | None = None,
) -> Library:
    verses = {
        book: tuple(
            Verse(book, c, v, words)
            for c, chapter in enumerate(chapters, 1)
            for v, text in enumerate(chapter, 1)
            if (words := tuple(clean(text).split()))
        )
        for book, chapters in raw.items()
    }
    english = {
        Verse(book, c, v, ()).ref: plain
        for book, chapters in (raw_english or {}).items()
        for c, chapter in enumerate(chapters, 1)
        for v, text in enumerate(chapter, 1)
        if (plain := clean_english(text))
    }
    return Library(verses, english)


def clean_english(text: str) -> str:
    """Plain text without footnotes, which often name books and cross-references."""
    parser = _Unfootnoted()
    parser.feed(text)
    parser.close()
    return " ".join("".join(parser.parts).split())


class _Unfootnoted(HTMLParser):
    """Collect text outside footnote markers and bodies, which may nest tags."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipped: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self.parts.append(" ")
            return
        classes = (dict(attrs).get("class") or "").split()
        if self.skipped or tag == "sup" or "footnote" in classes:
            self.skipped.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.skipped and tag in self.skipped:
            while self.skipped.pop() != tag:
                pass

    def handle_data(self, data: str) -> None:
        if not self.skipped:
            self.parts.append(data)


def clean(text: str) -> str:
    """Strip markup, section markers, ketiv and accents; keep vowels and qere."""
    text = re.sub(r"<[^>]*>|&[a-z]+;|\{[^}]*\}|\([^)]*\)", " ", text)
    text = re.sub(r"[\[\]]|[\u0591-\u05AF\u05C0\u05C3]", "", text)
    return " ".join(unicodedata.normalize("NFC", text).split())


def skeleton(text: str) -> str:
    """Consonants without vav or yod, so plene spelling cannot fake uniqueness."""
    text = text.replace("\u05be", " ")
    return " ".join(re.sub(r"[^א-ת ]|[וי]", "", text).split())


def save_tanakh(path: Path, version: str) -> None:
    raw: dict[str, list[list[str]]] = {}
    with httpx.Client(timeout=60) as client:
        for book, expected in CHAPTERS.items():
            print(f"downloading {book} ({path.name})", flush=True)
            response = client.get(API + book, params={"version": version})
            response.raise_for_status()
            versions = response.json()["versions"]
            if not versions or len(versions[0]["text"]) != expected:
                raise RuntimeError(f"incomplete text for {book}")
            raw[book] = versions[0]["text"]
    partial = path.with_suffix(".part")
    partial.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)


def rashi(verse: Verse) -> str | None:
    """Rashi's comments on a verse, or ``None`` if absent or unreachable."""
    ref = f"Rashi on {verse.book}.{verse.chapter}.{verse.number}"
    try:
        response = httpx.get(API + ref, params={"version": "hebrew"}, timeout=10)
        response.raise_for_status()
        comments = response.json()["versions"][0]["text"]
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        return None
    if isinstance(comments, str):
        comments = [comments]
    return clean(" ".join(c for c in comments if isinstance(c, str))) or None
