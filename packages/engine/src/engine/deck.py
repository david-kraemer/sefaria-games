"""Verse-deck construction, bilingual uniqueness checks, and weighted puzzle drawing."""

import dataclasses
import functools
import random
import re
import types
from collections.abc import Mapping, Sequence
from typing import Literal

import sefaria
from sefaria import BilingualText, Library, Verse

__all__ = [
    "Deck",
    "DeckMode",
    "MIN_WORDS",
    "deck_build",
    "deck_draw",
    "deck_is_unique",
    "deck_texts",
]

type DeckMode = Literal["book", "parasha"]

MIN_WORDS = 3


@dataclasses.dataclass(frozen=True, eq=False)
class Deck:
    """Immutable verse deck grouped by target answer unit for a game mode."""

    units: Mapping[str, tuple[Verse, ...]]
    skeletons: Mapping[str, str]
    english: Mapping[str, str]
    glosses: Mapping[str, str]


@functools.lru_cache(maxsize=8)
def deck_build(library: Library, mode: DeckMode | str) -> Deck:
    """Group verses by book family (all Tanakh) or by parasha (Torah only)."""
    if mode == "parasha":
        units = sefaria.parasha_units(library)
    elif mode == "book":
        units = {}
        for book, verses in library.verses.items():
            family = sefaria.book_family(book)
            units[family] = units.get(family, ()) + verses
    else:
        raise ValueError(f"Unsupported deck mode: {mode!r}")

    skeletons = {
        name: f" {sefaria.text_skeleton(' '.join(w for v in verses for w in v.words))} "
        for name, verses in units.items()
    }
    glosses = {
        name: "".join(_english_gloss(library.english.get(v.ref, "")) for v in verses)
        for name, verses in units.items()
    }
    return Deck(
        units=types.MappingProxyType(units),
        skeletons=types.MappingProxyType(skeletons),
        english=types.MappingProxyType(dict(library.english)),
        glosses=types.MappingProxyType(glosses),
    )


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


def _english_gloss(text: str) -> str:
    return f" {' '.join(re.sub(r'[^a-z]+', ' ', text.lower()).split())} "
