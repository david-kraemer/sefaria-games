"""Deck construction, bilingual uniqueness checks, weighted drawing, and neighbor hints."""

import dataclasses
import functools
import random
import re
from collections.abc import Sequence

import sefaria
from sefaria import Library, Verse

from .parse import book_family
from .parshiot import PARSHIOT

__all__ = [
    "BilingualText",
    "Deck",
    "MIN_WORDS",
    "deck_build",
    "deck_draw",
    "deck_is_unique",
    "deck_neighbor",
    "deck_texts",
    "parasha_units",
]

MIN_WORDS = 3


@dataclasses.dataclass(frozen=True)
class BilingualText:
    """Immutable Hebrew and optional English verse rendering."""

    he: str
    en: str | None = None


@dataclasses.dataclass(frozen=True, eq=False)
class Deck:
    """The verses of one game mode, grouped by the target answer unit."""

    units: dict[str, tuple[Verse, ...]]
    skeletons: dict[str, str]
    english: dict[str, str]
    glosses: dict[str, str]


@functools.cache
def deck_build(library: Library, mode: str) -> Deck:
    """Group verses by book family (all Tanakh) or by parasha (Torah only)."""
    if mode == "parasha":
        units = parasha_units(library)
    else:
        units: dict[str, tuple[Verse, ...]] = {}
        for book, verses in library.verses.items():
            family = book_family(book)
            units[family] = units.get(family, ()) + verses

    skeletons = {
        name: f" {sefaria.text_skeleton(' '.join(w for v in verses for w in v.words))} "
        for name, verses in units.items()
    }
    glosses = {
        name: "".join(_english_gloss(library.english.get(v.ref, "")) for v in verses)
        for name, verses in units.items()
    }
    return Deck(units=units, skeletons=skeletons, english=library.english, glosses=glosses)


def parasha_units(library: Library) -> dict[str, tuple[Verse, ...]]:
    """Partition Torah verses across the 54 weekly portions."""
    units: dict[str, tuple[Verse, ...]] = {}
    for idx, (name, book, chapter, number, _) in enumerate(PARSHIOT):
        stop = (999, 0)
        if idx + 1 < len(PARSHIOT) and PARSHIOT[idx + 1][1] == book:
            stop = (PARSHIOT[idx + 1][2], PARSHIOT[idx + 1][3])
        verses = tuple(
            v
            for v in library.verses.get(book, ())
            if (chapter, number) <= (v.chapter, v.number) < stop
        )
        if verses:
            units[name] = verses
    return units


def deck_draw(
    deck: Deck,
    *,
    rng: random.Random,
    review: Sequence[str] = (),
    review_rate: float = 0.0,
) -> tuple[str, Verse]:
    """Pick a verse unique to one unit, weighted by sqrt(unit length) and recent misses."""
    names = list(deck.units)
    if not names:
        raise RuntimeError("Deck contains no units")
    review_set = set(review)
    reviewable = [name for name in names if name in review_set]
    if reviewable and review_rate > 0.0 and rng.random() < review_rate:
        names = reviewable
    weights = [len(deck.units[name]) ** 0.5 for name in names]
    for _ in range(10_000):
        name = rng.choices(names, weights=weights, k=1)[0]
        verse = rng.choice(deck.units[name])
        if len(verse.words) >= MIN_WORDS and deck_is_unique(deck, name, verse):
            return name, verse
    raise RuntimeError("No unique verse found in deck")


def deck_is_unique(deck: Deck, unit_name: str, verse: Verse) -> bool:
    """Return True iff the verse occurs only in ``unit_name`` in Hebrew and English."""
    he_needle = f" {sefaria.text_skeleton(' '.join(verse.words))} "
    if [name for name, text in deck.skeletons.items() if he_needle in text] != [unit_name]:
        return False
    if verse.ref not in deck.english:
        return True
    en_needle = _english_gloss(deck.english[verse.ref])
    return [name for name, text in deck.glosses.items() if en_needle in text] == [unit_name]


def deck_texts(deck: Deck, verse: Verse) -> BilingualText:
    """Return the Hebrew and optional English strings for ``verse``."""
    return BilingualText(he=" ".join(verse.words), en=deck.english.get(verse.ref))


def deck_neighbor(deck: Deck, unit_name: str, verse: Verse) -> tuple[str, Verse] | None:
    """Return an adjacent verse from the same unit so the hint cannot mislead."""
    verses = deck.units[unit_name]
    if len(verses) < 2:
        return None
    idx = verses.index(verse)
    if idx + 1 < len(verses):
        return "The following verse", verses[idx + 1]
    return "The preceding verse", verses[idx - 1]


def _english_gloss(text: str) -> str:
    return f" {' '.join(re.sub(r'[^a-z]+', ' ', text.lower()).split())} "
