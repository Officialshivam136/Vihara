"""Problems found in the QA pass of 2026-12-05, before the first deployment."""

import pytest

import mailer
from app import EMAILS_PER_ADDRESSEE, create_app
from helpers import in_days

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}


@pytest.fixture
def sent(monkeypatch):
    messages = []

    class Outbox:
        def send(self, message):
            messages.append(message)

    monkeypatch.setattr("mailer.from_env", lambda online, name: mailer.Mailer(
        Outbox(), "bookings@vihara.example", "Vihara", 1000))
    return messages


@pytest.fixture
def client(db, sent):
    return create_app(db, admin_key=KEY).test_client()


@pytest.fixture
def vendor_id(client):
    return client.post("/api/admin/vendors", headers=AUTH, json={
        "name": "Frames", "category": "photographer", "city": "Delhi", "price": 1000,
        "rating": 4, "about": "Candid work", "contact_name": "Ravi",
    }).get_json()["id"]


def book(client, vendor_id, day=30, **changes):
    return client.post("/api/bookings", json={
        "customer_name": "A Family", "customer_phone": "9000000001",
        "customer_email": "family@example.com", "city": "Delhi", "event_date": in_days(day),
        "consent": True, "items": [{"vendor_id": vendor_id}], **changes,
    })


def set_status(client, booking_id, status):
    return client.post(f"/api/admin/bookings/{booking_id}/status",
                       json={"status": status}, headers=AUTH)


def edit(client, vendor_id, **changes):
    return client.patch(f"/api/admin/vendors/{vendor_id}", json=changes, headers=AUTH)


@pytest.mark.parametrize("field", ["about", "contact_name", "phone", "portfolio_url"])
def test_saving_only_spaces_clears_the_field(client, db, vendor_id, field):
    response = edit(client, vendor_id, **{field: "   "})

    assert response.status_code == 200, response.get_json()
    assert field not in db.vendors.find_one()


def test_a_changed_price_is_not_booked_unseen(client, db, vendor_id, sent):
    edit(client, vendor_id, price=5000)

    refused = book(client, vendor_id, expected_total=1000)

    assert refused.status_code == 400
    assert refused.get_json()["error"].startswith("prices have changed")
    assert db.bookings.count_documents({}) == 0
    assert sent == []
    assert book(client, vendor_id, expected_total=5000).status_code == 201


@pytest.mark.parametrize("seen", ["1000", 999, [], {}])
def test_the_expected_total_must_match_exactly(client, vendor_id, seen):
    assert book(client, vendor_id, expected_total=seen).status_code == 400


@pytest.mark.parametrize("status", ["confirmed", "pending"])
@pytest.mark.parametrize("ended", ["completed", "cancelled"])
def test_an_erased_booking_cannot_go_back_to_work(client, vendor_id, ended, status):
    booking_id = book(client, vendor_id).get_json()["id"]
    set_status(client, booking_id, ended)
    client.post(f"/api/admin/bookings/{booking_id}/erase", json={}, headers=AUTH)

    response = set_status(client, booking_id, status)

    assert response.status_code == 400
    assert "erased" in response.get_json()["error"]


@pytest.mark.parametrize("spellings", [
    [f"victim+{i}@example.com" for i in range(8)],
    ["vic.tim@gmail.com", "v.ictim@gmail.com", "VICTIM@gmail.com", "victim@googlemail.com",
     "vi.c.tim+x@gmail.com", "victim@gmail.com", "victi.m@gmail.com", "vict.im@gmail.com"],
])
def test_one_inbox_is_counted_however_it_is_spelt(client, db, vendor_id, sent, spellings):
    for day, address in enumerate(spellings, start=30):
        db.bookings.update_many({}, {"$set": {"status": "completed"}})  # free the phone
        assert book(client, vendor_id, day, customer_email=address).status_code == 201

    assert len(sent) == EMAILS_PER_ADDRESSEE


def test_dots_matter_outside_gmail():
    assert mailer.inbox_of("a.b@example.com") != mailer.inbox_of("ab@example.com")


def test_an_apostrophe_is_part_of_some_addresses(client, vendor_id):
    assert book(client, vendor_id, customer_email="o'brien@example.com").status_code == 201


def test_the_pro_forma_email_says_when_the_request_lapses(client, vendor_id, sent):
    booking = book(client, vendor_id).get_json()
    set_status(client, booking["id"], "confirmed")
    bodies = [[m.get_body(preferencelist=(kind,)).get_content() for kind in ("plain", "html")]
              for m in sent]

    assert all("the request lapses" in body for body in bodies[0])
    assert not any("lapses" in body for body in bodies[1])
