"""Regression tests for the weaknesses found in the QA pass of 2026-12-04."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

import config
from app import MAX_DAYS_AHEAD, create_app
from helpers import in_days
from security import RateLimiter, client_key

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}


@pytest.fixture
def web(db):
    return create_app(db, admin_key=KEY)


@pytest.fixture
def client(web):
    return web.test_client()


@pytest.fixture
def vendor_id(db):
    result = db.vendors.insert_one(
        {"name": "Trip", "category": "honeymoon", "city": "Delhi",
         "price": 100, "rating": 4}
    )
    return str(result.inserted_id)


def body(vendor_id, days=50, **changes):
    return {
        "customer_name": "Test Family",
        "customer_phone": "0000000000",
        "city": "Delhi",
        "event_date": in_days(days),
        "consent": True,
        "items": [{"vendor_id": vendor_id}],
        **changes,
    }


def error_of(response, status=400):
    assert response.status_code == status, response.get_json()
    return response.get_json()["error"]


# --- huge numbers ---


@pytest.mark.parametrize("rating", [10**400, -(10**400), float("inf"), float("nan")])
def test_impossible_rating_is_a_400_not_a_crash(client, vendor_id, rating):
    vendor = {"name": "A", "category": "caterer", "city": "Delhi", "price": 1,
              "rating": rating}
    response = client.post("/api/admin/vendors", json=vendor, headers=AUTH)
    assert "rating" in error_of(response)
    response = client.patch(
        f"/api/admin/vendors/{vendor_id}", json={"rating": rating}, headers=AUTH
    )
    assert "rating" in error_of(response)


# --- many requests at the same moment ---


def test_phone_limit_holds_for_simultaneous_requests(web, db, vendor_id, monkeypatch):
    count = 8
    together = threading.Barrier(count, timeout=20)
    real_insert = type(db.bookings).insert_one

    def insert_together(collection, document, *args, **kwargs):
        if collection.name == "bookings":
            together.wait()  # every request has passed the first count
        return real_insert(collection, document, *args, **kwargs)

    monkeypatch.setattr(type(db.bookings), "insert_one", insert_together)

    def send(number):
        return web.test_client().post("/api/bookings", json=body(vendor_id, 30 + number))

    with ThreadPoolExecutor(count) as pool:
        responses = list(pool.map(send, range(count)))
    assert db.bookings.count_documents({"status": "pending"}) <= 3
    assert {r.status_code for r in responses} <= {201, 400}


# --- far-off dates ---


def test_wedding_date_limit(client, vendor_id):
    assert client.post(
        "/api/bookings", json=body(vendor_id, MAX_DAYS_AHEAD)
    ).status_code == 201
    response = client.post("/api/bookings", json=body(vendor_id, MAX_DAYS_AHEAD + 1))
    assert "3 years" in error_of(response)
    response = client.post(
        "/api/bookings", json=body(vendor_id, event_date="9999-12-31")
    )
    assert "3 years" in error_of(response)


@pytest.mark.parametrize("day", [in_days(50 + 366), "9999-12-31"])
def test_honeymoon_date_limit(client, vendor_id, day):
    items = [{"vendor_id": vendor_id, "service_date": day}]
    response = client.post("/api/bookings", json=body(vendor_id, items=items))
    assert "1 year" in error_of(response)


def test_honeymoon_a_year_after_is_allowed(client, vendor_id):
    items = [{"vendor_id": vendor_id, "service_date": in_days(50 + 365)}]
    response = client.post("/api/bookings", json=body(vendor_id, items=items))
    assert response.status_code == 201


# --- hidden characters in text ---


@pytest.mark.parametrize(
    "name", ["A\x00B", "A\r\nB", "A\tB", "A\x1b[2JB", "A‮B", "A⁦B"]
)
def test_hidden_characters_are_refused(client, vendor_id, name):
    response = client.post(
        "/api/bookings", json=body(vendor_id, customer_name=name)
    )
    assert "not allowed" in error_of(response)
    vendor = {"name": name, "category": "caterer", "city": "Delhi", "price": 1,
              "rating": 1}
    response = client.post("/api/admin/vendors", json=vendor, headers=AUTH)
    assert "not allowed" in error_of(response)


@pytest.mark.parametrize(
    "name",
    [
        "प्रिया शर्मा",
        "क्‍ष",  # zero-width joiner, used in Indian scripts
        "  Asha \n",  # stray space at the ends is trimmed, not refused
    ],
)
def test_ordinary_names_are_accepted(client, vendor_id, name):
    response = client.post(
        "/api/bookings", json=body(vendor_id, customer_name=name)
    )
    assert response.status_code == 201


# --- rate limits ---


@pytest.mark.parametrize(
    "address, key",
    [
        ("203.0.113.9", "203.0.113.9"),
        ("203.0.113.9:5000", "203.0.113.9"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("[2001:db8:1:2::7]:443", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("not an address", "not an address"),
    ],
)
def test_who_is_counted(web, address, key):
    with web.test_request_context(environ_overrides={"REMOTE_ADDR": address}):
        assert client_key() == key


def test_changing_ipv6_address_does_not_escape_the_limit(db, vendor_id, monkeypatch):
    monkeypatch.setenv("BOOKINGS_PER_HOUR", "1")
    client = create_app(db).test_client()

    def send(number):
        return client.post(
            "/api/bookings",
            json=body(vendor_id, 40 + number),
            environ_overrides={"REMOTE_ADDR": f"2001:db8:1:2::{number}"},
            base_url="https://localhost",
        ).status_code

    assert [send(1), send(2)] == [201, 429]


def test_plain_forms_from_other_sites_do_not_use_up_the_limit(
    db, vendor_id, monkeypatch
):
    monkeypatch.setenv("BOOKINGS_PER_HOUR", "1")
    client = create_app(db).test_client()
    for _ in range(20):
        error_of(client.post("/api/bookings", data="x", content_type="text/plain"))
    assert client.post("/api/bookings", json=body(vendor_id)).status_code == 201


def test_limiter_does_not_tidy_on_every_request():
    limiter = RateLimiter(clock=lambda: 1.0)
    for number in range(10_002):
        limiter.take(number, 5, 60)
    assert limiter.tidy_at >= 20_000


# --- admin lockout ---


def test_requests_without_a_key_do_not_lock_the_admin_out(client):
    for _ in range(30):
        error_of(client.get("/api/admin/bookings"), 401)
        error_of(client.get("/api/admin/bookings", headers={"X-Admin-Key": ""}), 401)
    assert client.get("/api/admin/bookings", headers=AUTH).status_code == 200


# --- names the server answers to ---


@pytest.mark.parametrize(
    "host", ["localhost", "localhost:5000", "127.0.0.1:5000", "[::1]:5000", "LocalHost"]
)
def test_local_names_work(client, host):
    assert client.get("/api/vendors", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize(
    "host", ["rebound.evil.test", "localhost.evil.test", "127.0.0.1.evil.test", "[bad"]
)
def test_foreign_name_on_this_computer_is_refused(client, db, vendor_id, host):
    response = client.post(
        "/api/bookings", json=body(vendor_id), headers={"Host": host}
    )
    assert response.status_code == 400
    assert db.bookings.count_documents({}) == 0


@pytest.mark.parametrize("header", ["X-Real-IP", "X-Forwarded-Host"])
def test_relayed_request_is_not_treated_as_local(client, header):
    response = client.get("/api/vendors", headers={header: "198.51.100.7"})
    assert "HTTPS" in error_of(response)


def test_online_needs_its_domain_names(db, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY", "1")
    with pytest.raises(ValueError, match="ALLOWED_HOSTS"):
        create_app(db)


# --- debugger ---


def test_app_never_starts_with_the_debugger():
    source = (config.ROOT / "app.py").read_text(encoding="utf-8")
    assert "run(debug=False, load_dotenv=False)" in source
