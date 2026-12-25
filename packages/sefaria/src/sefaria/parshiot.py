"""The 54 weekly Torah portions: start boundaries, canonical order, and corpus partitioning.

Boundaries follow Sefaria's ``Parasha`` alternate structure.
"""

from .text import Library, Verse

__all__ = [
    "PARASHA_ORDER",
    "PARSHIOT",
    "parasha_book",
    "parasha_he",
    "parasha_units",
]

# name, book, first chapter, first verse, comma-separated aliases
PARSHIOT: tuple[tuple[str, str, int, int, str], ...] = (
    ("Bereshit", "Genesis", 1, 1, "bereishit,bereishis,breishit,בראשית"),
    ("Noach", "Genesis", 6, 9, "noah,נח"),
    ("Lech Lecha", "Genesis", 12, 1, "lekh lekha,לך לך"),
    ("Vayera", "Genesis", 18, 1, "vayeira,וירא"),
    ("Chayei Sara", "Genesis", 23, 1, "chayei sarah,chaye sarah,חיי שרה"),
    ("Toldot", "Genesis", 25, 19, "toledot,toldos,תולדות,תולדת"),
    ("Vayetzei", "Genesis", 28, 10, "vayeitzei,vayetze,ויצא"),
    ("Vayishlach", "Genesis", 32, 4, "vayishlah,וישלח"),
    ("Vayeshev", "Genesis", 37, 1, "vayeishev,וישב"),
    ("Miketz", "Genesis", 41, 1, "mikeitz,miketz,מקץ"),
    ("Vayigash", "Genesis", 44, 18, "ויגש"),
    ("Vayechi", "Genesis", 47, 28, "vayehi,ויחי"),
    ("Shemot", "Exodus", 1, 1, "shemos,shmot,שמות"),
    ("Vaera", "Exodus", 6, 2, "vaeira,וארא"),
    ("Bo", "Exodus", 10, 1, "בא"),
    ("Beshalach", "Exodus", 13, 17, "beshalah,בשלח"),
    ("Yitro", "Exodus", 18, 1, "yisro,jethro,יתרו"),
    ("Mishpatim", "Exodus", 21, 1, "משפטים"),
    ("Terumah", "Exodus", 25, 1, "teruma,trumah,תרומה"),
    ("Tetzaveh", "Exodus", 27, 20, "tetzave,תצוה"),
    ("Ki Tisa", "Exodus", 30, 11, "ki sisa,ki sissa,כי תשא"),
    ("Vayakhel", "Exodus", 35, 1, "vayakhail,ויקהל"),
    ("Pekudei", "Exodus", 38, 21, "pekude,פקודי"),
    ("Vayikra", "Leviticus", 1, 1, "ויקרא"),
    ("Tzav", "Leviticus", 6, 1, "צו"),
    ("Shmini", "Leviticus", 9, 1, "shemini,שמיני"),
    ("Tazria", "Leviticus", 12, 1, "tazriah,תזריע"),
    ("Metzora", "Leviticus", 14, 1, "metzorah,מצורע,מצרע"),
    ("Achrei Mot", "Leviticus", 16, 1, "acharei mot,acharei,achrei mos,אחרי מות,אחרי"),
    ("Kedoshim", "Leviticus", 19, 1, "קדושים,קדשים"),
    ("Emor", "Leviticus", 21, 1, "אמור,אמר"),
    ("Behar", "Leviticus", 25, 1, "בהר"),
    ("Bechukotai", "Leviticus", 26, 3, "bechukosai,behukotai,בחוקותי,בחקתי,בחקותי"),
    ("Bamidbar", "Numbers", 1, 1, "bemidbar,במדבר"),
    ("Nasso", "Numbers", 4, 21, "naso,נשא"),
    ("Beha'alotcha", "Numbers", 8, 1, "behaalotecha,behaaloscha,בהעלותך,בהעלתך"),
    ("Sh'lach", "Numbers", 13, 1, "shelach,shlach lecha,shelach lecha,שלח,שלח לך"),
    ("Korach", "Numbers", 16, 1, "korah,קרח"),
    ("Chukat", "Numbers", 19, 1, "chukas,hukat,חקת,חוקת"),
    ("Balak", "Numbers", 22, 2, "בלק"),
    ("Pinchas", "Numbers", 25, 10, "pinhas,פינחס,פנחס"),
    ("Matot", "Numbers", 30, 2, "mattot,matos,מטות"),
    ("Masei", "Numbers", 33, 1, "massei,masse,מסעי"),
    ("Devarim", "Deuteronomy", 1, 1, "dvarim,דברים"),
    ("Vaetchanan", "Deuteronomy", 3, 23, "vaetchanan,vaeschanan,ואתחנן"),
    ("Eikev", "Deuteronomy", 7, 12, "ekev,עקב"),
    ("Re'eh", "Deuteronomy", 11, 26, "ראה"),
    ("Shoftim", "Deuteronomy", 16, 18, "shofetim,שופטים,שפטים"),
    ("Ki Teitzei", "Deuteronomy", 21, 10, "ki tetzei,ki seitzei,כי תצא"),
    ("Ki Tavo", "Deuteronomy", 26, 1, "ki savo,כי תבוא,כי תבא"),
    ("Nitzavim", "Deuteronomy", 29, 9, "netzavim,נצבים,ניצבים"),
    ("Vayeilech", "Deuteronomy", 31, 1, "vayelech,וילך"),
    ("Ha'Azinu", "Deuteronomy", 32, 1, "האזינו"),
    (
        "V'Zot HaBerachah",
        "Deuteronomy",
        33,
        1,
        "vezot habracha,vezos habracha,zot habracha,וזאת הברכה",
    ),
)

PARASHA_ORDER: tuple[str, ...] = tuple(name for name, *_ in PARSHIOT)
"""All 54 weekly Torah portions in canonical order."""


def parasha_book(parasha: str) -> str:
    """Return the canonical Chumash book for ``parasha``."""
    return _PARASHA_BOOKS[parasha]


def parasha_he(parasha: str) -> str:
    """Return the canonical Hebrew display name for ``parasha``."""
    return _PARASHA_HE[parasha]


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


_PARASHA_BOOKS: dict[str, str] = {name: book for name, book, *_ in PARSHIOT}

_PARASHA_HE: dict[str, str] = {
    "Bereshit": "בראשית",
    "Noach": "נח",
    "Lech Lecha": "לך לך",
    "Vayera": "וירא",
    "Chayei Sara": "חיי שרה",
    "Toldot": "תולדות",
    "Vayetzei": "ויצא",
    "Vayishlach": "וישלח",
    "Vayeshev": "וישב",
    "Miketz": "מקץ",
    "Vayigash": "ויגש",
    "Vayechi": "ויחי",
    "Shemot": "שמות",
    "Vaera": "וארא",
    "Bo": "בא",
    "Beshalach": "בשלח",
    "Yitro": "יתרו",
    "Mishpatim": "משפטים",
    "Terumah": "תרומה",
    "Tetzaveh": "תצוה",
    "Ki Tisa": "כי תשא",
    "Vayakhel": "ויקהל",
    "Pekudei": "פקודי",
    "Vayikra": "ויקרא",
    "Tzav": "צו",
    "Shmini": "שמיני",
    "Tazria": "תזריע",
    "Metzora": "מצורע",
    "Achrei Mot": "אחרי מות",
    "Kedoshim": "קדושים",
    "Emor": "אמור",
    "Behar": "בהר",
    "Bechukotai": "בחוקותי",
    "Bamidbar": "במדבר",
    "Nasso": "נשא",
    "Beha'alotcha": "בהעלותך",
    "Sh'lach": "שלח",
    "Korach": "קרח",
    "Chukat": "חקת",
    "Balak": "בלק",
    "Pinchas": "פינחס",
    "Matot": "מטות",
    "Masei": "מסעי",
    "Devarim": "דברים",
    "Vaetchanan": "ואתחנן",
    "Eikev": "עקב",
    "Re'eh": "ראה",
    "Shoftim": "שופטים",
    "Ki Teitzei": "כי תצא",
    "Ki Tavo": "כי תבוא",
    "Nitzavim": "נצבים",
    "Vayeilech": "וילך",
    "Ha'Azinu": "האזינו",
    "V'Zot HaBerachah": "וזאת הברכה",
}
