"""Offline end-to-end tests for FastAPI server, Argon2id auth, isolation, and HTTP contracts."""

import sqlite3
from pathlib import Path

import fastapi.testclient
import httpx
import sefaria
import server
from fastapi import FastAPI
from sefaria import Library

RAW = {
    "Genesis": [["אָלֶף בֵּית גִּימֶל", "דָּלֶת הֵא וָו"]],
    "I Samuel": [["זַיִן חֵית טֵית כָּף", "לָמֶד מֵם נוּן סָמֶךְ"]],
    "Psalms": [["עַיִן פֵּא צָדִי קוֹף", "רֵישׁ שִׁין תָּו אָלֶף"]],
}


def _make_library() -> Library:
    return sefaria.library_index(RAW)


def _make_app(tmp_path: Path) -> FastAPI:
    sefaria_client = sefaria.sefaria_client_create(
        transport=httpx.MockTransport(lambda req: httpx.Response(404))
    )
    return server.app_create(
        db_path=tmp_path / "sefaria_games.db",
        sefaria_client=sefaria_client,
        library=_make_library(),
        auth_config=server.auth_config_create(secret_key="test-secret-key"),
    )


def test_auth_hashing_cookies_and_no_player_enumeration(tmp_path: Path) -> None:
    db_path = tmp_path / "sefaria_games.db"
    app = _make_app(tmp_path)
    with fastapi.testclient.TestClient(app) as client:
        # Unauthenticated requests are rejected; no public player listing exists.
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/players").status_code == 404
        assert client.post("/api/games/where_from/sessions", json={}).status_code == 401

        # Register -> sets HttpOnly cookie and stores Argon2id hash (never plaintext).
        reg = client.post(
            "/api/auth/register",
            json={"username": "David", "password": "correct-horse-battery"},
        )
        assert reg.status_code == 201
        body = reg.json()
        assert body["username"] == "David"
        assert "httponly" in reg.headers["set-cookie"].lower()

        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT username, password_hash FROM players WHERE id = ?",
                (body["player_id"],),
            ).fetchone()
        assert row is not None
        assert row[0] == "David"
        assert row[1].startswith("$argon2id$")
        assert "correct-horse-battery" not in row[1]

        # Case-insensitive duplicate username fails.
        dup = client.post(
            "/api/auth/register",
            json={"username": "david", "password": "another-password-123"},
        )
        assert dup.status_code == 409

        # Authenticated /me works, logout clears cookie, wrong password fails.
        assert client.get("/api/auth/me").json()["username"] == "David"
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/auth/me").status_code == 401

        bad_login = client.post(
            "/api/auth/login",
            json={"username": "David", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        ok_login = client.post(
            "/api/auth/login",
            json={"username": "david", "password": "correct-horse-battery"},
        )
        assert ok_login.status_code == 200
        assert ok_login.json()["player_id"] == body["player_id"]


def test_http_gameplay_cross_player_isolation_and_record_deletion(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with (
        fastapi.testclient.TestClient(app) as alice,
        fastapi.testclient.TestClient(app) as bob,
    ):
        assert alice.get("/").status_code == 200
        assert alice.get("/web/shell.js").status_code == 200
        assert alice.get("/web/games/where_from.js").status_code == 200

        catalog = alice.get("/api/games").json()
        assert [g["id"] for g in catalog] == ["where_from"]

        alice.post("/api/auth/register", json={"username": "Alice", "password": "alice-password"})
        bob.post("/api/auth/register", json={"username": "Bob", "password": "bob-password-1"})

        # Alice starts a parasha session.
        created = alice.post(
            "/api/games/where_from/sessions",
            json={"mode": "parasha", "seed": "daily-1"},
        )
        assert created.status_code == 201
        session_id = created.json()["session_id"]
        assert "resolution" not in created.json()["view"]

        # Bob cannot view or act on Alice's session.
        assert bob.get(f"/api/games/where_from/sessions/{session_id}").status_code == 403
        assert (
            bob.post(
                f"/api/games/where_from/sessions/{session_id}/action",
                json={"action": "give_up", "payload": {}},
            ).status_code
            == 403
        )

        # Alice takes a hint (Chumash) and guesses Bereshit.
        hinted = alice.post(
            f"/api/games/where_from/sessions/{session_id}/action",
            json={"action": "hint", "payload": {}},
        )
        assert hinted.status_code == 200
        assert hinted.json()["view"]["hints"][0] == {"label": "Chumash", "note": "Genesis"}

        guessed = alice.post(
            f"/api/games/where_from/sessions/{session_id}/action",
            json={"action": "guess", "payload": {"answer": "bereshit"}},
        )
        assert guessed.status_code == 200
        assert guessed.json()["finished"] is True
        assert guessed.json()["view"]["resolution"]["correct"] is True
        assert guessed.json()["view"]["resolution"]["parasha"] == "Bereshit"

        # Session is closed after finishing.
        assert alice.get(f"/api/games/where_from/sessions/{session_id}").status_code == 404

        # Bob plays a book round and gives up.
        bob_session = bob.post("/api/games/where_from/sessions", json={"mode": "book"}).json()[
            "session_id"
        ]
        bob.post(
            f"/api/games/where_from/sessions/{bob_session}/action",
            json={"action": "give_up", "payload": {}},
        )

        # Stats are isolated per player and per mode.
        assert alice.get("/api/games/where_from/stats?mode=parasha").json()["played"] == 1
        assert alice.get("/api/games/where_from/stats?mode=book").json()["played"] == 0
        assert bob.get("/api/games/where_from/stats?mode=book").json()["played"] == 1

        # Alice deletes her own record; Bob's record is untouched.
        assert alice.delete("/api/me/record").json() == {"deleted": 1}
        assert alice.get("/api/games/where_from/stats?mode=parasha").json()["played"] == 0
        assert bob.get("/api/games/where_from/stats?mode=book").json()["played"] == 1
