"""Fake requests, consent, lapsing, erasure and vendor hiding."""

from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId

import housekeeping
from app import create_app
from helpers import booking, in_days, item
from security import RateLimiter

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}


@pytest.fixture
def client(db):
    return create_app(db, admin_key=KEY).test_client()


@pytest.fixture
def vendor_id(db):
    result = db.vendors.insert_one(
        {"name": "Photo", "category": "photographer", "city": "Delhi",
         "price": 60000, "rating": 4}
    )
    return str(result.inserted_id)


def body(vendor_id, day=40, **changes):
    base = {
        "customer_name": "Asha Test",
        "customer_phone": "+91 90000 00001",
        "city": "Delhi",
        "event_date": in_days(day),
        "consent": True,
        "items": [{"vendor_id": vendor_id}],
    }
    return {**base, **changes}


def send(client, data, ip="127.0.0.1"):
    return client.post(
        "/api/bookings", json=data, environ_overrides={"REMOTE_ADDR": ip},
        base_url="https://localhost",
    )


def error_of(response, code=400):
    assert response.status_code == code, response.get_json()
    return response.get_json()["error"]


def admin_bookings(client):
    return client.get("/api/admin/bookings", headers=AUTH).get_json()["bookings"]


def set_status(client, booking_id, status):
    return client.post(
        f"/api/admin/bookings/{booking_id}/status", json={"status": status},
        headers=AUTH,
    )


def free(client, day):
    response = client.get(f"/api/vendors?date={in_days(day)}")
    return {v["name"] for v in response.get_json()["vendors"]}


def lapse(db, booking_id):
    """As if the confirmation time had run out."""
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.bookings.update_one({"_id": booking_id}, {"$set": {"expires_at": past}})


# --- consent ---


@pytest.mark.parametrize("consent", [None, False, "true", 1])
def test_booking_needs_real_consent(client, db, vendor_id, consent):
    error = error_of(send(client, body(vendor_id, consent=consent)))
    assert error.startswith("consent is required")
    assert db.bookings.count_documents({}) == 0


def test_consent_is_recorded(client, db, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    stored = db.bookings.find_one({"_id": booking_id})
    assert stored["consent_at"] is not None
    assert stored["notice_version"]


# --- fake requests ---


def test_bot_trap_field(client, db, vendor_id):
    error = error_of(send(client, body(vendor_id, website="http://spam.test")))
    assert error == "request could not be accepted"
    assert db.bookings.count_documents({}) == 0


def test_one_phone_cannot_hold_many_requests(client, vendor_id):
    for day in (40, 41, 42):
        assert send(client, body(vendor_id, day)).status_code == 201
    # the same number written differently is still the same number
    again = body(vendor_id, 43, customer_phone="9000000001")
    assert "already has 3 requests waiting" in error_of(send(client, again))
    other = body(vendor_id, 43, customer_phone="9000000002")
    assert send(client, other).status_code == 201


def test_confirmed_requests_do_not_count_towards_the_phone_cap(client, vendor_id):
    ids = [send(client, body(vendor_id, d)).get_json()["id"] for d in (40, 41, 42)]
    set_status(client, ids[0], "confirmed")
    assert send(client, body(vendor_id, 43)).status_code == 201


def test_requests_per_connection_are_limited(db, vendor_id, monkeypatch):
    monkeypatch.setenv("BOOKINGS_PER_HOUR", "2")
    client = create_app(db).test_client()
    phones = (f"90000000{n:02d}" for n in range(20))

    def attempt(day, ip):
        return send(client, body(vendor_id, day, customer_phone=next(phones)), ip)

    assert attempt(40, "203.0.113.1").status_code == 201
    # mistakes and clashes do not use up the allowance
    assert attempt(40, "203.0.113.1").status_code == 400
    assert attempt(41, "203.0.113.1").status_code == 201
    assert "too many requests" in error_of(attempt(42, "203.0.113.1"), 429)
    assert attempt(42, "203.0.113.2").status_code == 201
    assert db.bookings.count_documents({}) == 3


def test_endless_bad_requests_are_cut_off(db, monkeypatch):
    monkeypatch.setenv("BOOKINGS_PER_HOUR", "2")
    client = create_app(db).test_client()
    codes = [send(client, {}).status_code for _ in range(13)]
    assert codes == [400] * 12 + [429]


def test_admin_key_guessing_is_stopped(client):
    def attempt(key, ip="203.0.113.9"):
        return client.get(
            "/api/admin/bookings", headers={"X-Admin-Key": key},
            environ_overrides={"REMOTE_ADDR": ip}, base_url="https://localhost",
        )

    for _ in range(10):
        assert attempt("wrong").status_code == 401
    # now even the right key waits, so a guess cannot be recognised
    assert "too many wrong keys" in error_of(attempt(KEY), 429)
    assert attempt(KEY, "203.0.113.10").status_code == 200


def test_correct_key_is_never_limited(client):
    codes = {client.get("/api/admin/bookings", headers=AUTH).status_code
             for _ in range(30)}
    assert codes == {200}


def test_limiter_forgets_after_the_window():
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    assert limiter.take("a", 2, 60)
    assert limiter.take("a", 2, 60)
    assert not limiter.take("a", 2, 60)
    assert limiter.take("b", 2, 60)
    now[0] = 61
    assert limiter.take("a", 2, 60)


# --- lapsing ---


def test_new_request_says_when_it_lapses(client, db, vendor_id):
    created = send(client, body(vendor_id)).get_json()
    assert created["confirm_by"] == in_days(7)


def test_unconfirmed_request_lapses_and_frees_the_date(client, db, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    assert "Photo" not in free(client, 40)
    lapse(db, booking_id)

    assert "Photo" in free(client, 40)
    public = client.get(f"/api/bookings/{booking_id}").get_json()
    assert (public["status"], public["lapsed"]) == ("cancelled", True)
    assert "confirm_by" not in public
    assert send(client, body(vendor_id)).status_code == 201


def test_confirmed_booking_never_lapses(client, db, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    response = set_status(client, booking_id, "confirmed")
    assert "confirm_by" not in response.get_json()
    assert "expires_at" not in db.bookings.find_one({"_id": booking_id})


def test_reopening_gives_the_full_time_again(client, db, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    lapse(db, booking_id)
    reopened = set_status(client, booking_id, "pending").get_json()
    assert reopened["confirm_by"] == in_days(7)
    assert "lapsed" not in reopened
    assert "Photo" not in free(client, 40)


def test_lapsing_can_be_turned_off(db, vendor_id, monkeypatch):
    monkeypatch.setenv("PENDING_EXPIRY_DAYS", "0")
    client = create_app(db).test_client()
    assert "confirm_by" not in send(client, body(vendor_id)).get_json()


# --- erasure ---


def old_booking(db, booking_id, event_date, status="completed"):
    vendor_id = ObjectId()
    db.vendors.insert_one(
        {"_id": vendor_id, "name": booking_id, "category": "caterer",
         "city": "Delhi", "price": 1, "rating": 1}
    )
    db.bookings.insert_one(
        booking(booking_id, vendor_id, status, event_date=event_date,
                phone_key="0000000000", items=[item(vendor_id, event_date)])
    )


@pytest.mark.parametrize(
    "day, months, expected",
    [
        ("2027-03-15", 12, "2026-03-15"),
        ("2028-02-29", 12, "2027-02-28"),
        ("2027-01-31", 2, "2026-11-30"),
        ("2027-01-10", 1, "2026-12-10"),
    ],
)
def test_months_before(day, months, expected):
    assert housekeeping.months_before(day, months) == expected


def test_details_are_erased_a_year_after_the_wedding(client, db):
    old_booking(db, "old", in_days(-400))
    old_booking(db, "recent", in_days(-300))
    by_id = {b["id"]: b for b in admin_bookings(client)}

    assert by_id["old"]["customer_name"] == "(erased)"
    assert by_id["old"]["customer_phone"] == "(erased)"
    assert by_id["old"]["erased"] is True
    assert by_id["old"]["total"] == 50000  # kept for the accounts
    assert "phone_key" not in db.bookings.find_one({"_id": "old"})
    assert by_id["recent"]["customer_name"] == "Test Family"


def test_family_can_be_erased_on_request(client, db, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]

    def erase():
        return client.post(f"/api/admin/bookings/{booking_id}/erase", headers=AUTH)

    assert "cancel or complete the booking" in error_of(erase())
    set_status(client, booking_id, "cancelled")
    assert erase().get_json()["customer_name"] == "(erased)"
    assert erase().status_code == 200  # harmless to repeat
    stored = db.bookings.find_one({"_id": booking_id})
    assert "Asha" not in str(stored)
    assert "90000" not in str(stored)
    assert "cannot reopen" in error_of(set_status(client, booking_id, "pending"))


def test_erasing_unknown_booking_is_404(client):
    response = client.post("/api/admin/bookings/nope/erase", headers=AUTH)
    assert response.status_code == 404


def test_public_view_has_no_personal_details(client, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    text = client.get(f"/api/bookings/{booking_id}").get_data(as_text=True)
    assert "Asha" not in text
    assert "90000" not in text


# --- privacy notice and going online ---


def test_privacy_notice(db, monkeypatch):
    monkeypatch.setenv("BUSINESS_NAME", "Shaadi <Co>")
    monkeypatch.setenv("PRIVACY_CONTACT", "help@example.test")
    monkeypatch.setenv("RETENTION_MONTHS", "9")
    response = create_app(db).test_client().get("/privacy")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Shaadi &lt;Co&gt;" in text  # escaped
    assert "help@example.test" in text
    assert "erased 9 months after" in " ".join(text.split())
    assert "within 7 days" in " ".join(text.split())


@pytest.mark.parametrize(
    "name, value, message",
    [
        ("PRIVACY_CONTACT", "", "PRIVACY_CONTACT must be set"),
        ("RETENTION_MONTHS", "0", "RETENTION_MONTHS"),
        ("PENDING_EXPIRY_DAYS", "-1", "PENDING_EXPIRY_DAYS"),
        ("BOOKINGS_PER_HOUR", "many", "BOOKINGS_PER_HOUR"),
    ],
)
def test_bad_settings_stop_an_online_app(db, monkeypatch, name, value, message):
    monkeypatch.setenv("TRUST_PROXY", "1")
    monkeypatch.setenv("ALLOWED_HOSTS", "example.test")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        create_app(db)


@pytest.mark.parametrize(
    "uri", ["mongodb://localhost:27017", "mongodb://db.example.test/wb"]
)
def test_online_app_refuses_a_database_without_password(monkeypatch, uri):
    monkeypatch.setenv("TRUST_PROXY", "1")
    monkeypatch.setenv("ALLOWED_HOSTS", "example.test")
    monkeypatch.setenv("MONGODB_URI", uri)
    with pytest.raises(ValueError, match="needs a username and password"):
        create_app()


# --- editing and hiding vendors ---


def edit(client, vendor_id, **changes):
    return client.patch(
        f"/api/admin/vendors/{vendor_id}", json=changes, headers=AUTH
    )


def test_price_change_does_not_touch_existing_bookings(client, vendor_id):
    booking_id = send(client, body(vendor_id)).get_json()["id"]
    response = edit(client, vendor_id, price=70000, rating=4.5,
                    portfolio_url="https://example.test/new")
    assert response.get_json()["price"] == 70000
    assert client.get(f"/api/bookings/{booking_id}").get_json()["total"] == 60000
    assert send(client, body(vendor_id, 41)).get_json()["total"] == 70000


def test_portfolio_link_can_be_removed(client, vendor_id):
    edit(client, vendor_id, portfolio_url="https://example.test/a")
    assert "portfolio_url" not in edit(client, vendor_id, portfolio_url="").get_json()


def test_hidden_vendor_cannot_be_seen_or_booked(client, vendor_id):
    assert edit(client, vendor_id, hidden=True).get_json()["hidden"] is True
    assert client.get("/api/vendors").get_json()["vendors"] == []
    assert "no longer taking bookings" in error_of(send(client, body(vendor_id)))
    listed = client.get("/api/admin/vendors", headers=AUTH).get_json()["vendors"]
    assert [v["hidden"] for v in listed] == [True]
    edit(client, vendor_id, hidden=False)
    assert send(client, body(vendor_id)).status_code == 201


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"name": "   "},
        {"category": "caterer"},
        {"price": 0},
        {"rating": 9},
        {"portfolio_url": "javascript:alert(1)"},
        {"hidden": "yes"},
    ],
)
def test_invalid_vendor_edit(client, db, vendor_id, changes):
    before = db.vendors.find_one()
    error_of(edit(client, vendor_id, **changes))
    assert db.vendors.find_one() == before


def test_editing_unknown_vendor_is_404(client):
    assert edit(client, str(ObjectId()), price=5).status_code == 404
