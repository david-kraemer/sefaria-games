"""Canonical Tanakh/Torah scroll geometry, division mapping, heat tiers, and feedback."""

import dataclasses
import functools
from typing import Literal

import sefaria

__all__ = [
    "ScrollDirection",
    "ScrollDivision",
    "ScrollHeat",
    "ScrollMode",
    "ScrollPosition",
    "scroll_division",
    "scroll_divisions_meta",
    "scroll_feedback_text",
    "scroll_heat",
    "scroll_order",
    "scroll_position",
]

type ScrollMode = Literal["book", "parasha"]
type ScrollDirection = Literal["earlier", "later", "exact"]
type ScrollHeat = Literal["exact", "burning", "hot", "warm", "cold", "freezing"]


@dataclasses.dataclass(frozen=True)
class ScrollPosition:
    """Zero-based canonical coordinate and normalized scroll fraction in ``[0.0, 1.0]``."""

    index: int
    total_units: int
    position: float


@dataclasses.dataclass(frozen=True)
class ScrollDivision:
    """Contiguous canonical division span on the scroll."""

    name: str
    start: int
    end: int
    count: int


def scroll_order(mode: ScrollMode) -> tuple[str, ...]:
    """Return the canonical ordered unit names for ``mode``."""
    if mode == "parasha":
        return sefaria.PARASHA_ORDER
    if mode == "book":
        return sefaria.BOOK_FAMILIES
    raise ValueError(f"Unsupported scroll mode: {mode!r}")


def scroll_division(mode: ScrollMode, unit: str) -> str:
    """Return the canonical division (Tanakh section or Chumash book) for ``unit``."""
    if mode == "parasha":
        return sefaria.parasha_book(unit)
    if mode == "book":
        return sefaria.book_section(unit)
    raise ValueError(f"Unsupported scroll mode: {mode!r}")


def scroll_position(mode: ScrollMode, unit: str) -> ScrollPosition:
    """Locate ``unit`` on the canonical scroll for ``mode``."""
    order = scroll_order(mode)
    index = order.index(unit)
    total = len(order)
    position = round(index / (total - 1), 4) if total > 1 else 0.0
    return ScrollPosition(index=index, total_units=total, position=position)


@functools.cache
def scroll_divisions_meta(mode: ScrollMode) -> tuple[ScrollDivision, ...]:
    """Return static contiguous division ranges for rendering the canonical scroll."""
    order = scroll_order(mode)
    divisions: list[ScrollDivision] = []
    for idx, unit in enumerate(order):
        name = scroll_division(mode, unit)
        if divisions and divisions[-1].name == name:
            prev = divisions[-1]
            divisions[-1] = ScrollDivision(
                name=prev.name,
                start=prev.start,
                end=idx,
                count=prev.count + 1,
            )
        else:
            divisions.append(ScrollDivision(name=name, start=idx, end=idx, count=1))
    return tuple(divisions)


def scroll_heat(distance: int, total_units: int) -> ScrollHeat:
    """Map scroll distance to a monotonic heat tier from ``exact`` to ``freezing``."""
    if distance <= 0:
        return "exact"
    ratio = distance / max(1, total_units - 1)
    if ratio <= 0.06:
        return "burning"
    if ratio <= 0.15:
        return "hot"
    if ratio <= 0.30:
        return "warm"
    if ratio <= 0.55:
        return "cold"
    return "freezing"


def scroll_feedback_text(
    mode: ScrollMode,
    *,
    direction: ScrollDirection,
    distance: int,
    division: str,
    same_division: bool,
    chapter_bonus: bool = False,
) -> str:
    """Format directional, distance, and division feedback without leaking the target."""
    if mode not in ("book", "parasha"):
        raise ValueError(f"Unsupported scroll mode: {mode!r}")

    if direction == "exact":
        if mode == "book":
            return "Exact book and chapter!" if chapter_bonus else "Exact book!"
        return "Exact parasha!"

    if mode == "book":
        unit_word = "book" if distance == 1 else "books"
        div_kind = "division"
    else:
        unit_word = "parasha" if distance == 1 else "parshiot"
        div_kind = "book"

    base = f"{distance} {unit_word} {direction}"
    if same_division:
        return f"{base}, same {div_kind} — {division}"
    return f"{base}, different {div_kind} (not {division})"
