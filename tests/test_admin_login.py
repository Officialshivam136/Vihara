"""Signing in to admin with a username and password."""

import pytest

import config
import security
import set_admin_login
from app import create_app

KEY = "test-admin-key-0123456789"
PASSWORD = "correct-horse-battery"
# Made once: hashing is deliberately slow.
HASH = security.hash_password(PASSWORD)


@pytest.fixture
def login_env(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", HASH)


@pytest.fixture
def client(db, login_env):
    return create_app(db=db, admin_key=KEY).test_client()


def sign_in(client, username="admin", password=PASSWORD):
    return client.post("/api/login", json={"username": username, "password": password})


def bookings(client, header):
    return client.get("/api/admin/bookings", headers={"X-Admin-Key": header})


def test_right_password_gives_a_session_that_opens_admin(client):
    response = sign_in(client)
    assert response.status_code == 200
    session = response.get_json()["session"]
    assert PASSWORD not in session
    assert bookings(client, session).status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_the_admin_key_still_works(client):
    assert bookings(client, KEY).status_code == 200


@pytest.mark.parametrize("body", [
    {"username": "admin", "password": "wrong-password-here"},
    {"username": "someone", "password": PASSWORD},
    {"username": "ADMIN", "password": PASSWORD},
    {"username": "admin"},
    {},
    {"username": ["admin"], "password": {"$ne": None}},
    {"username": "admin", "password": "x" * 5000},
    {"username": "admin", "password": "\ud800"},
])
def test_anything_else_is_refused(client, body):
    response = client.post("/api/login", json=body)
    assert response.status_code == 401
    assert response.get_json() == {"error": "username or password is wrong"}


def test_plain_forms_are_refused_and_not_counted(client):
    for _ in range(20):
        assert client.post("/api/login", data={"username": "a"}).status_code == 400
    assert sign_in(client).status_code == 200


def test_guessing_is_locked_out(client):
    for _ in range(10):
        assert sign_in(client, password="wrong-password-here").status_code == 401
    assert sign_in(client).status_code == 429
    # The count is shared with the key, which cannot be guessed instead.
    assert bookings(client, KEY).status_code == 429


def test_made_up_sessions_are_refused(client):
    session = sign_in(client).get_json()["session"]
    start, expires, signature = session.split(".")
    for forged in (f"{start}.{int(expires) + 3600}.{signature}", f"{start}.{expires}.{'0' * 64}",
                   session[:-1], "s1..", "s1.abc.def"):
        assert bookings(client, forged).status_code == 401


def test_sessions_lapse_and_end_when_the_password_changes():
    now = [1000.0]
    login = security.AdminLogin("admin", HASH, KEY, clock=lambda: now[0])
    session = login.issue()
    now[0] += security.SESSION_SECONDS - 1
    assert login.accepts(session)
    now[0] += 1
    assert not login.accepts(session)
    now[0] = 1000.0
    changed = security.AdminLogin("admin", security.hash_password(PASSWORD), KEY,
                                  clock=lambda: now[0])
    assert not changed.accepts(session)


def test_every_copy_of_the_app_accepts_a_session(db, login_env):
    first = create_app(db=db, admin_key=KEY).test_client()
    second = create_app(db=db, admin_key=KEY).test_client()
    assert bookings(second, sign_in(first).get_json()["session"]).status_code == 200


def test_without_the_settings_there_is_no_password_sign_in(db):
    client = create_app(db=db, admin_key=KEY).test_client()
    assert client.post("/api/login", json={}).status_code in (404, 405)
    assert "admin_login" not in client.get("/api/settings").get_json()


def test_the_page_is_told_to_ask_for_a_password(client):
    assert client.get("/api/settings").get_json()["admin_login"] is True


@pytest.mark.parametrize("name, value", [
    ("ADMIN_USERNAME", "admin"),
    ("ADMIN_PASSWORD_HASH", HASH),
])
def test_half_a_login_stops_the_app(db, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="set together"):
        create_app(db=db, admin_key=KEY)


def test_a_plain_password_in_the_settings_stops_the_app(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", PASSWORD)
    with pytest.raises(ValueError, match="not a password hash"):
        create_app(db=db, admin_key=KEY)


def test_tool_saves_a_hash_and_keeps_other_lines(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WEDDINGBUNDLE_HOME", str(tmp_path / "home"))
    env = tmp_path / ".env"
    env.write_bytes(b"ADMIN_KEY=keep-me\r\nADMIN_USERNAME=old\r\n")
    set_admin_login.main(["--generate", "--env", str(env)])

    note = (tmp_path / "home" / "admin-login.txt").read_text(encoding="utf-8")
    password = note.split("Password: ")[1].split("\n")[0]
    assert password not in capsys.readouterr().out
    assert password.encode() not in env.read_bytes()
    assert env.read_bytes().startswith(b"ADMIN_KEY=keep-me\r\nADMIN_USERNAME=admin\r\n")

    monkeypatch.setenv("WEDDINGBUNDLE_ENV_FILE", str(env))
    values = config.env_file_values()
    login = security.AdminLogin(values["ADMIN_USERNAME"], values["ADMIN_PASSWORD_HASH"])
    assert login.password_is_right("admin", password)


@pytest.mark.parametrize("username, password", [("a b", PASSWORD), ("admin", "short")])
def test_tool_refuses_weak_choices(username, password):
    with pytest.raises(SystemExit):
        set_admin_login.check(username, password)
