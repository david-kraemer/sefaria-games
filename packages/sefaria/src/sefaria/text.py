"""Hebrew and English text cleaning, consonantal skeletons, and corpus indexing."""

import dataclasses
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .license import Attribution, attribution_from_dict

__all__ = [
    "BilingualText",
    "Library",
    "Verse",
    "library_index",
    "library_load_files",
    "text_clean_english",
    "text_clean_hebrew",
    "text_skeleton",
]


@dataclasses.dataclass(frozen=True)
class BilingualText:
    """Immutable Hebrew and optional English verse rendering."""

    he: str
    en: str | None = None


@dataclasses.dataclass(frozen=True)
class Verse:
    """A single cleaned Tanakh verse."""

    book: str
    chapter: int
    number: int
    words: tuple[str, ...]

    @property
    def ref(self) -> str:
        return f"{self.book} {self.chapter}:{self.number}"


@dataclasses.dataclass(frozen=True, eq=False)
class Library:
    """Indexed Hebrew Tanakh verses and optional English translation."""

    verses: dict[str, tuple[Verse, ...]]
    english: dict[str, str]
    hebrew_attribution: Attribution | None = None
    english_attribution: Attribution | None = None


def library_load_files(
    hebrew_path: Path,
    english_path: Path | None = None,
) -> Library:
    """Load pre-downloaded local Tanakh JSON files into an indexed Library."""
    he_raw, he_attr = _load_corpus_json(hebrew_path)
    en_raw: Mapping[str, Sequence[Sequence[str]]] | None = None
    en_attr: Attribution | None = None
    if english_path is not None and english_path.exists():
        en_raw, en_attr = _load_corpus_json(english_path)
    return library_index(
        he_raw,
        en_raw,
        hebrew_attribution=he_attr,
        english_attribution=en_attr,
    )


def library_index(
    raw_hebrew: Mapping[str, Sequence[Sequence[str]]],
    raw_english: Mapping[str, Sequence[Sequence[str]]] | None = None,
    *,
    hebrew_attribution: Attribution | None = None,
    english_attribution: Attribution | None = None,
) -> Library:
    """Clean and index raw chapter/verse arrays into a Library."""
    verses = {
        book: tuple(
            Verse(book, chapter_num, verse_num, words)
            for chapter_num, chapter in enumerate(chapters, 1)
            for verse_num, raw_text in enumerate(chapter, 1)
            if (words := tuple(text_clean_hebrew(raw_text).split()))
        )
        for book, chapters in raw_hebrew.items()
    }
    english = {
        Verse(book, chapter_num, verse_num, ()).ref: plain
        for book, chapters in (raw_english or {}).items()
        for chapter_num, chapter in enumerate(chapters, 1)
        for verse_num, raw_text in enumerate(chapter, 1)
        if (plain := text_clean_english(raw_text))
    }
    return Library(
        verses=verses,
        english=english,
        hebrew_attribution=hebrew_attribution,
        english_attribution=english_attribution,
    )


def text_clean_hebrew(text: str) -> str:
    """Strip markup, section markers, ketiv, and accents; keep vowels and qere."""
    cleaned = re.sub(r"<[^>]*>|&[a-z]+;|\{[^}]*\}|\([^)]*\)", " ", text)
    cleaned = re.sub(r"[\[\]]|[\u0591-\u05AF\u05C0\u05C3]", "", cleaned)
    return " ".join(unicodedata.normalize("NFC", cleaned).split())


def text_clean_english(text: str) -> str:
    """Strip HTML tags and footnotes (which often reveal cross-references)."""
    parser = _FootnoteStripper()
    parser.feed(text)
    parser.close()
    return " ".join("".join(parser.parts).split())


def text_skeleton(text: str) -> str:
    """Extract Hebrew consonants without vav or yod so plene spelling cannot fake uniqueness."""
    normalized = text.replace("\u05be", " ")
    return " ".join(re.sub(r"[^א-ת ]|[וי]", "", normalized).split())


def _load_corpus_json(
    path: Path,
) -> tuple[dict[str, list[list[str]]], Attribution | None]:
    loaded: Any = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(loaded, dict) and "books" in loaded and isinstance(loaded["books"], dict):
        attr_raw = loaded.get("attribution")
        attr = attribution_from_dict(attr_raw) if isinstance(attr_raw, Mapping) else None
        return loaded["books"], attr
    return loaded, None


class _FootnoteStripper(HTMLParser):
    """Collect text outside footnote markers and bodies, including nested tags."""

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
