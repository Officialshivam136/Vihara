"""Optional sign-in for families (Clerk): who may see which bookings."""

import base64
import time

import jwt
import pytest
from bson import ObjectId
from cryptography.hazmat.primitives.asymmetric import rsa

import accounts
import mailer
import set_clerk
from app import ACCOUNT_LOOKS_PER_HOUR, create_app
from helpers import booking

HOST = "calm-owl-12.clerk.accounts.dev"
PK = "pk_test_" + base64.b64encode(f"{HOST}$".encode()).decode().rstrip("=")
SK = "sk_test_abc123"
OURS = rsa.generate_private_key(public_exponent=65537, key_size=2048)
THEIRS = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SITE = "http://localhost"  # what the test client calls itself


class Keys:
    """Stands in for Clerk's published public keys."""

    down = False

    def get_signing_key_from_jwt(self, token):
        jwt.get_unverified_header(token)  # as the real one does
        if self.down:
            raise jwt.PyJWKClientConnectionError("offline")
        return type("Key", (), {"key": OURS.public_key()})


class Clerk:
    """Stands in for Clerk's server API."""

    def __init__(self):
        self.down = False
        self.asked = []
        self.emails = [("Family@Example.com", "verified")]

    def __call__(self, path, secret_key):
        self.asked.append((path, secret_key))
        if self.down:
            raise accounts.ClerkDown("Clerk answered 500")
        return {"email_addresses": [
            {"email_address": address, "verification": {"status": status}}
            for address, status in self.emails]}


def token(key=OURS, algorithm="RS256", **changes):
    now = int(time.time())
    claims = {"sub": "user_abc123", "iss": f"https://{HOST}", "azp": SITE,
              "nbf": now - 5, "exp": now + 60}
    claims.update(changes)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm)


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


@pytest.fixture
def clerk():
    return Clerk()


@pytest.fixture
def keys():
    return Keys()


@pytest.fixture
def mail_on(monkeypatch):
    sender = mailer.Mailer(None, "bookings@vihara.example", "Vihara", 200)
    monkeypatch.setattr("mailer.from_env", lambda online, name: sender)


@pytest.fixture
def client(db, mail_on, monkeypatch, clerk, keys):
    service = accounts.Accounts(PK, SK, fetch=clerk, keys=keys)
    monkeypatch.setattr("accounts.from_env", lambda: service)
    return create_app(db).test_client()


@pytest.fixture
def bookings(db):
    vendor = db.vendors.insert_one({"name": "Shaadi Frames", "category": "photographer",
                                    "city": "Delhi", "price": 50000, "rating": 4}).inserted_id

    def add(booking_id, email, day):
        changes = {"customer_email": email} if email else {}
        changes["items"] = [{"vendor_id": vendor, "service_date": day, "price": 50000}]
        db.bookings.insert_one(booking(booking_id, vendor, event_date=day, **changes))

    add("mine", "family@example.com", "2030-01-01")
    add("mine-too", "FAMILY@example.com", "2030-01-02")
    add("someone-else", "other@example.com", "2030-01-03")
    add("no-email", None, "2030-01-04")


def listed(client, **headers):
    response = client.get("/api/my/bookings", headers=headers or bearer(token()))
    assert response.status_code == 200, response.get_json()
    return sorted(b["id"] for b in response.get_json()["bookings"])


def test_without_keys_there_is_no_sign_in_anywhere(db, mail_on):
    client = create_app(db).test_client()
    assert client.get("/account").status_code == 404
    assert client.get("/api/my/bookings").status_code == 404
    assert "accounts" not in client.get("/api/settings").get_json()
    assert "Clerk" not in client.get("/privacy").get_data(as_text=True)


def test_the_page_is_told_only_the_public_values(client):
    response = client.get("/api/settings")
    assert response.get_json()["accounts"] == {"publishable_key": PK, "host": HOST}
    assert SK not in response.get_data(as_text=True)
    assert SK not in client.get("/account").get_data(as_text=True)


def test_only_the_account_page_lets_clerk_in(client):
    account = client.get("/account")
    assert account.status_code == 200
    policy = account.headers["Content-Security-Policy"]
    assert f"script-src 'self' https://{HOST} " in policy
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    assert "frame-ancestors 'none'" in policy
    for path in ("/app", "/admin", "/privacy", "/api/settings", "/static/account.js"):
        other = client.get(path)
        strict = other.headers["Content-Security-Policy"]
        assert HOST not in strict and "unsafe" not in strict, path
        assert other.headers["Referrer-Policy"] == "no-referrer", path
        other.close()


def test_a_family_sees_the_bookings_for_its_verified_email(client, bookings, clerk):
    assert listed(client) == ["mine", "mine-too"]
    assert clerk.asked == [("/users/user_abc123", SK)]
    reply = client.get("/api/my/bookings", headers=bearer(token())).get_data(as_text=True)
    assert "Test Family" not in reply and "0000000000" not in reply
    assert "commission" not in reply


@pytest.mark.parametrize("status", ["unverified", "failed", "expired", None])
def test_an_address_clerk_has_not_checked_shows_nothing(client, bookings, clerk, status):
    clerk.emails = [("family@example.com", status)]
    assert listed(client) == []


@pytest.mark.parametrize("headers", [
    {},
    {"Authorization": "Bearer "},
    {"Authorization": "Basic abc"},
    bearer("not-a-token"),
    bearer("x" * 5000),
    bearer(token(key=THEIRS)),  # signed by someone else
    bearer(token(key=b"guessable-shared-secret-of-some-length", algorithm="HS256")),
    bearer(token(key=None, algorithm="none")),
    bearer(token(exp=int(time.time()) - 120)),
    bearer(token(nbf=int(time.time()) + 120)),
    bearer(token(exp=None)),
    bearer(token(iss="https://someone-else.clerk.accounts.dev")),
    bearer(token(azp="https://evil.example")),
    bearer(token(sub="../users")),
    bearer(token(sts="pending")),
], ids=["none", "empty", "basic", "rubbish", "huge", "forged", "shared-secret", "unsigned",
        "expired", "not-yet", "no-expiry", "wrong-issuer", "other-site", "odd-user", "pending"])
def test_a_doubtful_session_sees_nothing(client, bookings, clerk, headers):
    response = client.get("/api/my/bookings", headers=headers)
    assert response.status_code == 401
    assert clerk.asked == []


def test_clerk_being_down_is_said_plainly(client, bookings, clerk, keys):
    clerk.down = True
    for _ in range(2):
        response = client.get("/api/my/bookings", headers=bearer(token()))
        assert response.status_code == 503
        assert "500" not in response.get_data(as_text=True)
        clerk.down, keys.down = False, True  # the same for the public key


def test_looking_is_limited(client):
    for _ in range(ACCOUNT_LOOKS_PER_HOUR):
        assert client.get("/api/my/bookings").status_code == 401
    assert client.get("/api/my/bookings").status_code == 429


def test_the_notice_names_clerk_only_when_it_is_used(client):
    assert "Clerk" in client.get("/privacy").get_data(as_text=True)


def test_sign_in_needs_email(db, monkeypatch):
    monkeypatch.setattr("accounts.from_env",
                        lambda: accounts.Accounts(PK, SK, keys=Keys()))
    with pytest.raises(ValueError, match="needs email"):
        create_app(db)


def test_settings_must_make_sense(monkeypatch):
    assert accounts.from_env() is None
    monkeypatch.setenv("CLERK_PUBLISHABLE_KEY", PK)
    with pytest.raises(ValueError, match="together"):
        accounts.from_env()
    monkeypatch.setenv("CLERK_SECRET_KEY", SK)
    assert accounts.from_env().host == HOST
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk_live_abc123")
    with pytest.raises(ValueError, match="both"):
        accounts.from_env()


@pytest.mark.parametrize("value", [
    "pk_test_", "pk_test_!!!", "sk_test_abc", "hello",
    "pk_test_" + base64.b64encode(b"a.example; script-src *$").decode(),
    "pk_test_" + base64.b64encode(b"no-dollar.example").decode(),
])
def test_a_wrong_publishable_key_is_refused(value):
    with pytest.raises(ValueError):
        accounts.frontend_host(value)


def test_the_setup_script_checks_the_keys_belong_together(tmp_path):
    def ask(path, secret_key):
        return {"keys": [{"kid": "one"}]}

    assert set_clerk.check(PK, SK, ask, lambda host: {"keys": [{"kid": "one"}]}).host == HOST
    with pytest.raises(ValueError, match="different"):
        set_clerk.check(PK, SK, ask, lambda host: {"keys": [{"kid": "two"}]})

    path = tmp_path / ".env"
    path.write_bytes(b"A=1\r\nCLERK_SECRET_KEY=old\r\n")
    set_clerk.main(["--off", "--env", str(path)])
    assert path.read_bytes() == b"A=1\r\n"
