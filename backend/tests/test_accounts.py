"""Accounts: registration, login, sessions and logout. Each test gets its own SQLite file (see conftest.settings)."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.auth import hash_password, verify_password

EMAIL, PASSWORD = "student@example.edu", "correct horse battery"


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def register(client, email=EMAIL, password=PASSWORD):
    return client.post("/auth/register", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_registering_returns_a_session_that_identifies_the_user(client):
    response = register(client, email="  Student@Example.EDU ")
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == EMAIL  # stored lower-cased and trimmed
    assert client.get("/auth/me", headers=bearer(body["token"])).json() == body["user"]


@pytest.mark.parametrize(("email", "password", "status"), [
    ("not-an-email", PASSWORD, 422), ("a@b", PASSWORD, 422), ("a b@example.com", PASSWORD, 422), (EMAIL, "short", 422),
])
def test_invalid_registrations_are_refused(client, email, password, status):
    assert register(client, email, password).status_code == status


def test_an_email_can_register_only_once(client):
    register(client)
    response = register(client, email=EMAIL.upper())
    assert response.status_code == 409 and "already exists" in response.json()["detail"]


def test_login_works_and_wrong_details_get_one_message_whichever_part_was_wrong(client):
    register(client)
    assert client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    wrong_password = client.post("/auth/login", json={"email": EMAIL, "password": "nope nope nope"})
    unknown_email = client.post("/auth/login", json={"email": "nobody@example.edu", "password": PASSWORD})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Wrong email or password."}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer not-a-real-token"}])
def test_protected_routes_need_a_valid_token(client, headers):
    response = client.get("/dashboard", headers=headers)
    assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"


def test_logout_ends_the_session(client):
    token = register(client).json()["token"]
    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_an_expired_session_is_refused_and_removed(client, settings):
    token = register(client).json()["token"]
    with sqlite3.connect(settings.database_path) as conn:
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    with sqlite3.connect(settings.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_neither_passwords_nor_tokens_are_stored_in_readable_form(client, settings):
    token = register(client).json()["token"]
    with sqlite3.connect(settings.database_path) as conn:
        stored_hash = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        token_hash = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert PASSWORD not in stored_hash and stored_hash.startswith("scrypt$")
    assert token not in token_hash and len(token_hash) == 64


def test_password_hashes_are_salted_and_verify_only_the_right_password():
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second  # a random salt each time
    assert verify_password(PASSWORD, first) and verify_password(PASSWORD, second)
    assert not verify_password(PASSWORD + "x", first)
    assert not verify_password(PASSWORD, "garbage") and not verify_password(PASSWORD, "scrypt$1$2$3$!!$!!")


# --- failed-login limit, password change, account deletion -------------------------------------------------------------------


def test_repeated_wrong_passwords_lock_that_email_for_a_while(client, monkeypatch):
    import app.services.auth as auth

    register(client)
    clock = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: clock[0])
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert client.post("/auth/login", json={"email": EMAIL, "password": "wrong wrong"}).status_code == 401
    locked = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})  # even the right password waits
    assert locked.status_code == 429 and "wait 15 minutes" in locked.json()["detail"]
    assert client.post("/auth/login", json={"email": "other@example.edu", "password": "x"}).status_code == 401  # other emails unaffected
    clock[0] += auth.FAILED_LOGIN_WINDOW + 1
    assert client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200


def test_a_successful_login_clears_earlier_failures(client):
    register(client)
    for _ in range(4):
        client.post("/auth/login", json={"email": EMAIL, "password": "wrong wrong"})
    assert client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    for _ in range(4):
        assert client.post("/auth/login", json={"email": EMAIL, "password": "wrong wrong"}).status_code == 401  # count restarted


def test_changing_the_password_needs_the_current_one_and_signs_out_other_sessions(client):
    here = register(client).json()["token"]
    elsewhere = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["token"]
    wrong = client.post("/auth/password", json={"current_password": "nope nope", "new_password": "a brand new password"}, headers=bearer(here))
    assert wrong.status_code == 403
    assert client.post("/auth/password", json={"current_password": PASSWORD, "new_password": "short"}, headers=bearer(here)).status_code == 422

    assert client.post("/auth/password", json={"current_password": PASSWORD, "new_password": "a brand new password"}, headers=bearer(here)).status_code == 204
    assert client.get("/auth/me", headers=bearer(here)).status_code == 200  # this session stays
    assert client.get("/auth/me", headers=bearer(elsewhere)).status_code == 401  # others are signed out
    assert client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 401
    assert client.post("/auth/login", json={"email": EMAIL, "password": "a brand new password"}).status_code == 200


def test_deleting_the_account_needs_the_password_and_removes_everything(client, settings):
    token = register(client).json()["token"]
    pid = client.post("/projects", json={"name": "P"}, headers=bearer(token)).json()["id"]
    client.post("/tasks", json={"title": "T", "project_id": pid}, headers=bearer(token))
    assert client.request("DELETE", "/auth/me", json={"password": "nope nope"}, headers=bearer(token)).status_code == 403
    assert client.request("DELETE", "/auth/me", json={"password": PASSWORD}, headers=bearer(token)).status_code == 204

    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    with sqlite3.connect(settings.database_path) as conn:
        for table in ("users", "sessions", "projects", "tasks", "activity"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert register(client).status_code == 201  # the email can be used again
