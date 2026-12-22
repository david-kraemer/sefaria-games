import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import corpus
import rules
import serve
from parshiot import PARSHIOT

RAW = {
    "I Samuel": [["אָלֶף בֵּית גִּימֶל דָּלֶת", "הֵא זַיִן חֵית"]],
    "II Samuel": [["אָלֶף בֵּית גִּימֶל", "טֵית כָּף לָמֶד"]],
    "Psalms": [["מֵם נוּן סָמֶךְ עַיִן פֵּא צָדִי קוֹף", "רֵישׁ שִׁין תָּו"]],
}


LIBRARY = corpus.index(RAW)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Shmuel", rules.Answer("Samuel")),
        ("II Kings 4", rules.Answer("Kings", 2, 4)),
        ("shmuel b 12", rules.Answer("Samuel", 2, 12)),
        ("שמואל ב יב", rules.Answer("Samuel", 2, 12)),
        ("תהלים כג", rules.Answer("Psalms", None, 23)),
        ("Song of Songs 2", rules.Answer("Song of Songs", None, 2)),
        ("שיר השירים", rules.Answer("Song of Songs")),
        ("job", rules.Answer("Job")),
        ("joel", rules.Answer("Joel")),
        ("banana", None),
        ("job or joel", None),
    ],
)
def test_parse(text, expected):
    assert rules.parse(text) == expected


def test_every_book_has_a_name():
    for book in corpus.CHAPTERS:
        family = rules.book_family(book)
        assert rules.parse(family).book == family


def test_clean_keeps_qere_drops_ketiv_and_markup():
    assert corpus.clean("<b>אָ֑ב</b> (גד) [הו]׃ {פ}") == "אָב הו"


def test_uniqueness_ignores_plene_spelling_and_part():
    library = corpus.index(RAW | {"Job": [["אלף בת גמל דלת"]]})
    cards = rules.deck(library, "book")
    first, second = library.verses["I Samuel"][0], library.verses["II Samuel"][1]
    assert not rules.is_unique(cards, "Samuel", first)  # Job differs only in yods
    assert rules.is_unique(cards, "Samuel", second)


def test_english_loses_footnotes():
    raw = (
        'the chieftains<sup class="footnote-marker">a</sup>'
        '<i class="footnote">See <i>Judg.</i> 2.</i> ruled,<br>'
        'and the <span>L<small>ORD</small></span> <i>spoke</i><sup class="endFootnote">-a</sup><sup>b</sup>'
    )
    assert corpus.clean_english(raw) == "the chieftains ruled, and the LORD spoke"


def test_identical_english_is_rejected():
    library = corpus.index(RAW, {"I Samuel": [["Same."]], "Psalms": [["Same!"]]})
    cards = rules.deck(library, "book")
    verse = library.verses["I Samuel"][0]
    assert not rules.is_unique(cards, "Samuel", verse)
    assert rules.texts(cards, verse)["en"] == "Same."


def test_parshiot_partition_the_torah():
    raw = {
        book: [["א ב ג"] * 60 for _ in range(corpus.CHAPTERS[book])]
        for book in list(corpus.CHAPTERS)[:5]
    }
    library = corpus.index(raw)
    units = rules.parasha_units(library)
    assert len(units) == len(PARSHIOT) == 54
    assert sum(map(len, units.values())) == sum(map(len, library.verses.values()))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("parashat ki tisa", "Ki Tisa"),
        ("פרשת לך־לך", "Lech Lecha"),
        ("Behaalotcha", "Beha'alotcha"),
        ("shoftim", "Shoftim"),
        ("bo", "Bo"),
        ("genesis", None),
    ],
)
def test_parse_parasha(text, expected):
    assert rules.parse_parasha(text) == expected


def test_parasha_round(tmp_path, monkeypatch):
    library = corpus.index({"Genesis": [["אָלֶף בֵּית גִּימֶל", "דָּלֶת הֵא וָו"]]})
    monkeypatch.setattr(serve, "library", lambda: library)
    monkeypatch.setattr(serve, "DB_PATH", tmp_path / "g.db")
    client = TestClient(serve.app)

    opened = client.get("/api/round?mode=parasha&player=a").json()
    url = f"/api/round/{opened['id']}"
    assert client.post(f"{url}/hint").json()["hints"][0]["label"] == "Chumash"
    result = client.post(f"{url}/guess", json={"answer": "bereshit"}).json()
    assert result["correct"] and result["parasha"] == "Bereshit"
    assert client.get("/api/stats?mode=parasha&player=a").json()["played"] == 1
    assert client.get("/api/stats?player=a").json()["played"] == 0


def test_round_hides_answer_then_scores(tmp_path, monkeypatch):
    library = corpus.index(RAW)
    monkeypatch.setattr(serve, "library", lambda: library)
    monkeypatch.setattr(serve, "DB_PATH", tmp_path / "g.db")
    monkeypatch.setattr(corpus, "rashi", lambda verse: None)
    client = TestClient(serve.app)

    opened = client.get("/api/round?player=a").json()
    assert set(opened) == {"id", "verse", "hints", "more_hints"}
    url = f"/api/round/{opened['id']}"
    while client.post(f"{url}/hint").json()["more_hints"]:
        pass
    hints = len(serve.rounds[opened["id"]].hints)
    assert "Rashi on this verse" not in [
        h["label"] for h in serve.rounds[opened["id"]].hints
    ]
    assert client.post(f"{url}/guess", json={"answer": "??"}).status_code == 422

    book = serve.rounds[opened["id"]].name
    result = client.post(f"{url}/guess", json={"answer": book}).json()
    assert result["correct"]
    assert result["score"] == pytest.approx(1 - 0.2 * hints, abs=0.05)
    assert client.get("/api/stats?player=a").json()["played"] == 1
    assert client.post(f"{url}/give-up").status_code == 404


def test_players_are_separate_and_clearable(tmp_path, monkeypatch):
    monkeypatch.setattr(serve, "library", lambda: LIBRARY)
    monkeypatch.setattr(serve, "DB_PATH", tmp_path / "g.db")
    client = TestClient(serve.app, client=("127.0.0.1", 5000))
    for name in ("Ann", "Ben"):
        opened = client.get(f"/api/round?player={name}").json()
        client.post(f"/api/round/{opened['id']}/give-up")

    assert client.get("/api/players").json() == ["Ann", "Ben"]
    remote = TestClient(serve.app, client=("192.168.1.20", 5000))
    assert remote.delete("/api/record?player=Ben").status_code == 403
    assert client.delete("/api/record?player=ann").json() == {"deleted": 1}
    assert client.get("/api/stats?player=Ben").json()["played"] == 1
    assert client.delete("/api/record?player=%20").status_code == 422


def test_old_log_is_upgraded_in_place(tmp_path, monkeypatch):
    path = tmp_path / "g.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE guesses (at TEXT, ref TEXT, book TEXT, guess TEXT, "
            "correct INTEGER, hints INTEGER, score REAL)"
        )
        db.execute("INSERT INTO guesses (book, correct, score) VALUES ('Job', 1, 1)")
    monkeypatch.setattr(serve, "DB_PATH", path)
    assert serve.stats("David", "book")["played"] == 1
