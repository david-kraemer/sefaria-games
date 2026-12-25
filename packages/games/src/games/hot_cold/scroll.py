"""Canonical Tanakh/Torah scroll geometry, division mapping, heat tiers, and relative trends."""

import dataclasses
import functools
from typing import Literal

import sefaria
from sefaria import BilingualText

__all__ = [
    "ScrollDivision",
    "ScrollHeat",
    "ScrollMode",
    "ScrollPosition",
    "ScrollTrend",
    "scroll_division",
    "scroll_division_label",
    "scroll_divisions_meta",
    "scroll_feedback_bilingual",
    "scroll_feedback_text",
    "scroll_heat",
    "scroll_heat_label",
    "scroll_order",
    "scroll_position",
    "scroll_trend",
    "scroll_unit_label",
]

type ScrollMode = Literal["book", "parasha"]
type ScrollHeat = Literal["exact", "burning", "hot", "warm", "cold", "freezing"]
type ScrollTrend = Literal["warmer", "colder", "same"]


@dataclasses.dataclass(frozen=True)
class ScrollPosition:
    """Zero-based canonical coordinate and normalized scroll fraction in ``[0.0, 1.0]``."""

    index: int
    total_units: int
    position: float


@dataclasses.dataclass(frozen=True)
class ScrollDivision:
    """Contiguous canonical division span on the scroll with bilingual display labels."""

    name: str
    label: BilingualText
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


def scroll_division_label(mode: ScrollMode, division: str) -> BilingualText:
    """Return bilingual Hebrew/English display labels for a canonical division."""
    if mode == "parasha":
        return BilingualText(he=sefaria.book_he(division), en=division)
    if mode == "book":
        return BilingualText(he=sefaria.section_he(division), en=division)
    raise ValueError(f"Unsupported scroll mode: {mode!r}")


def scroll_unit_label(mode: ScrollMode, unit: str) -> BilingualText:
    """Return bilingual Hebrew/English display labels for a canonical scroll unit."""
    if mode == "parasha":
        return BilingualText(he=sefaria.parasha_he(unit), en=unit)
    if mode == "book":
        return BilingualText(he=sefaria.book_he(unit), en=unit)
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
                label=prev.label,
                start=prev.start,
                end=idx,
                count=prev.count + 1,
            )
        else:
            divisions.append(
                ScrollDivision(
                    name=name,
                    label=scroll_division_label(mode, name),
                    start=idx,
                    end=idx,
                    count=1,
                )
            )
    return tuple(divisions)


def scroll_heat(distance: int, total_units: int) -> ScrollHeat:
    """Map unsigned scroll distance to a monotonic heat tier from ``exact`` to ``freezing``."""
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


def scroll_heat_label(heat: ScrollHeat) -> BilingualText:
    """Return bilingual Hebrew/English display labels for a heat tier."""
    return _HEAT_LABELS[heat]


def scroll_trend(distance: int, previous_distance: int | None) -> ScrollTrend | None:
    """Compare unsigned distance against the previous guess without exposing numbers."""
    if distance <= 0 or previous_distance is None:
        return None
    if distance < previous_distance:
        return "warmer"
    if distance > previous_distance:
        return "colder"
    return "same"


def scroll_feedback_bilingual(
    mode: ScrollMode,
    *,
    heat: ScrollHeat,
    trend: ScrollTrend | None = None,
    chapter_bonus: bool = False,
) -> BilingualText:
    """Format bilingual non-numeric heat and warmer/colder feedback without leaking distance."""
    if mode not in ("book", "parasha"):
        raise ValueError(f"Unsupported scroll mode: {mode!r}")

    if heat == "exact":
        if mode == "book":
            if chapter_bonus:
                return BilingualText(he="ספר ופרק מדויקים!", en="Exact book and chapter!")
            return BilingualText(he="ספר מדויק!", en="Exact book!")
        return BilingualText(he="פרשה מדויקת!", en="Exact parasha!")

    label = scroll_heat_label(heat)
    if trend is None:
        return BilingualText(
            he=f"{label.he} — {_INITIAL_CUES_HE[heat]}",
            en=f"{label.en} — {_INITIAL_CUES_EN[heat]}",
        )
    return BilingualText(
        he=f"{label.he} — {_TREND_CUES_HE[trend]}",
        en=f"{label.en} — {_TREND_CUES_EN[trend]}",
    )


def scroll_feedback_text(
    mode: ScrollMode,
    *,
    heat: ScrollHeat,
    trend: ScrollTrend | None = None,
    chapter_bonus: bool = False,
) -> str:
    """Format English non-numeric heat and warmer/colder feedback."""
    return (
        scroll_feedback_bilingual(
            mode,
            heat=heat,
            trend=trend,
            chapter_bonus=chapter_bonus,
        ).en
        or ""
    )


_HEAT_LABELS: dict[ScrollHeat, BilingualText] = {
    "exact": BilingualText(he="מדויק", en="Exact"),
    "burning": BilingualText(he="לוהט", en="Burning"),
    "hot": BilingualText(he="חם", en="Hot"),
    "warm": BilingualText(he="חמים", en="Warm"),
    "cold": BilingualText(he="קר", en="Cold"),
    "freezing": BilingualText(he="קפוא", en="Freezing"),
}

_INITIAL_CUES_EN: dict[ScrollHeat, str] = {
    "exact": "exact",
    "burning": "very close",
    "hot": "close",
    "warm": "in the neighborhood",
    "cold": "far away",
    "freezing": "very far",
}

_INITIAL_CUES_HE: dict[ScrollHeat, str] = {
    "exact": "מדויק",
    "burning": "קרוב מאוד",
    "hot": "קרוב",
    "warm": "באזור",
    "cold": "רחוק",
    "freezing": "רחוק מאוד",
}

_TREND_CUES_EN: dict[ScrollTrend, str] = {
    "warmer": "warmer",
    "colder": "colder",
    "same": "same distance",
}

_TREND_CUES_HE: dict[ScrollTrend, str] = {
    "warmer": "חם יותר",
    "colder": "קר יותר",
    "same": "אותו מרחק",
}
