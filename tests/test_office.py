"""The founder's own work on a booking: adding, changing, payment plans and notes."""

import pytest
from bson import ObjectId

from app import create_app
from helpers import in_days

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
DAY = in_days(60)


@pytest.fixture
def client(db):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(client, name, category, price, **more):
    response = client.post("/api/admin/vendors", headers=AUTH, json={
        "name": name, "category": category, "city": "Delhi", "price": price, "rating": 4.5,
        **more})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def call(client, method, path, body=None, code=200):
    response = client.open(f"/api/admin{path}", method=method, headers=AUTH, json=body)
    assert response.status_code == code, response.get_json()
    return response.get_json()


def request_body(ids, **more):
    return {"customer_name": "Asha Verma", "customer_phone": "9000000002", "city": "Delhi",
            "event_date": DAY, "consent": True, "items": [{"vendor_id": i} for i in ids], **more}


def add_booking(client, ids, **more):
    return call(client, "POST", "/bookings", request_body(ids, **more), 201)


@pytest.fixture
def pair(client):
    return [add_vendor(client, "Palace", "venue", 800_000),
            add_vendor(client, "Frames", "photographer", 200_000)]


def stored(db, booking_id):
    return db.bookings.find_one({"_id": booking_id})


# --- adding a booking ---


def test_a_booking_taken_on_the_phone_is_saved_and_never_lapses(client, db, pair):
    booking = add_booking(client, pair, customer_email="asha@example.com", guests=300)
    assert booking["status"] == "pending"
    assert booking["added_by_admin"] is True
    assert (booking["total"], booking["commission"]) == (1_000_000, 100_000)
    saved = stored(db, booking["id"])
    assert "expires_at" not in saved
    assert saved["customer_email"] == "asha@example.com"
    # moved on and back again, it still does not lapse
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "confirmed"})
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "pending"})
    assert "expires_at" not in stored(db, booking["id"])


def test_adding_needs_the_family_to_have_agreed(client, db, pair):
    body = request_body(pair)
    del body["consent"]
    error = call(client, "POST", "/bookings", body, 400)["error"]
    assert error.startswith("consent is required")
    assert db.bookings.count_documents({}) == 0


def test_adding_cannot_double_book(client, pair):
    booking = add_booking(client, pair)
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "confirmed"})
    call(client, "POST", "/bookings", request_body(pair[:1]), 400)


# --- changing a booking ---


def test_price_discount_and_commission(client, pair):
    booking = add_booking(client, pair)
    changed = call(client, "PATCH", f"/bookings/{booking['id']}", {
        "items": [{"vendor_id": pair[0], "price": 750_000}, {"vendor_id": pair[1]}],
        "discount": 20_000})
    assert changed["total"] == 930_000
    assert changed["discount"] == 20_000
    assert changed["commission"] == 75_000  # 95,000 of cuts less the discount
    # the vendors' shares do not feel the discount
    assert sorted(v["share"] for v in changed["vendor_money"]) == [180_000, 675_000]


def test_a_discount_cannot_exceed_the_commission(client, pair):
    booking = add_booking(client, pair)
    error = call(client, "PATCH", f"/bookings/{booking['id']}", {"discount": 100_001}, 400)
    assert "more than your commission" in error["error"]


def test_the_agreed_price_stays_when_the_vendor_changes_theirs(client, pair):
    booking = add_booking(client, pair)
    call(client, "PATCH", f"/vendors/{pair[0]}", {"price": 900_000})
    changed = call(client, "PATCH", f"/bookings/{booking['id']}", {"event_date": in_days(70)})
    assert changed["total"] == 1_000_000
    assert changed["event_date"] == in_days(70)
    assert {item["service_date"] for item in changed["items"]} == {in_days(70)}


def test_swapping_a_vendor_takes_the_new_ones_price(client, pair):
    booking = add_booking(client, pair)
    other = add_vendor(client, "Lenses", "photographer", 150_000)
    changed = call(client, "PATCH", f"/bookings/{booking['id']}",
                   {"items": [{"vendor_id": pair[0]}, {"vendor_id": other}]})
    assert changed["total"] == 950_000


def test_cannot_move_to_a_day_the_vendor_is_taken(client, pair):
    first = add_booking(client, pair)
    call(client, "POST", f"/bookings/{first['id']}/status", {"status": "confirmed"})
    second = add_booking(client, pair, event_date=in_days(80))
    error = call(client, "PATCH", f"/bookings/{second['id']}", {"event_date": DAY}, 400)
    assert "not available" in error["error"]


def test_only_open_bookings_can_be_changed(client, pair):
    booking = add_booking(client, pair)
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "cancelled"})
    error = call(client, "PATCH", f"/bookings/{booking['id']}", {"discount": 1}, 400)
    assert "reopen it first" in error["error"]


def test_a_new_phone_number_is_no_longer_verified(client, db, pair):
    booking = add_booking(client, pair)
    db.bookings.update_one({"_id": booking["id"]}, {"$set": {"phone_verified": True}})
    call(client, "PATCH", f"/bookings/{booking['id']}", {"customer_phone": "9000000009"})
    saved = stored(db, booking["id"])
    assert saved["phone_key"] == "9000000009"
    assert "phone_verified" not in saved


def test_money_already_received_must_still_fit(client, pair):
    booking = add_booking(client, pair)
    call(client, "POST", f"/bookings/{booking['id']}/payments",
         {"amount": 900_000, "method": "bank", "date": in_days(0)}, 201)
    error = call(client, "PATCH", f"/bookings/{booking['id']}",
                 {"items": [{"vendor_id": pair[0]}]}, 400)
    assert "record a refund first" in error["error"]


# --- payment plan ---


def test_the_plan_shows_what_is_overdue_and_is_paid_in_order(client, pair):
    booking_id = add_booking(client, pair)["id"]
    parts = [{"label": "Balance", "due_date": DAY, "amount": 800_000},
             {"label": "Advance", "due_date": in_days(-1), "amount": 200_000}]
    row = call(client, "PUT", f"/bookings/{booking_id}/schedule", {"installments": parts})
    assert [p["label"] for p in row["schedule"]] == ["Advance", "Balance"]
    assert row["overdue"] == 200_000
    row = call(client, "POST", f"/bookings/{booking_id}/payments",
               {"amount": 250_000, "method": "upi", "date": in_days(0)}, 201)
    assert [p["due"] for p in row["schedule"]] == [0, 750_000]
    assert row["overdue"] == 0
    text = call(client, "POST", f"/bookings/{booking_id}/invoice")
    assert text["booking"]["schedule"][1]["due"] == 750_000
    row = call(client, "PUT", f"/bookings/{booking_id}/schedule", {"installments": []})
    # no plan of its own: back to the usual 20 / 50 / 30
    assert row["plan"] == "standard"
    assert [p["label"] for p in row["schedule"]] == [
        "Booking advance (20%)", "Haldi and mehndi (50%)", "After the wedding (30%)"]


def test_the_plan_cannot_ask_for_more_than_is_owed(client, pair):
    booking_id = add_booking(client, pair)["id"]
    error = call(client, "PUT", f"/bookings/{booking_id}/schedule", {"installments": [
        {"label": "All", "due_date": DAY, "amount": 1_000_001}]}, 400)
    assert "add up to more" in error["error"]


# --- notes and follow-up ---


def test_notes_and_follow_up(client, db, pair):
    booking_id = add_booking(client, pair)["id"]
    row = call(client, "POST", f"/bookings/{booking_id}/notes", {"text": "Wants lilies"}, 201)
    assert [(n["text"], n["by"]) for n in row["notes"]] == [("Wants lilies", "Owner")]
    row = call(client, "PUT", f"/bookings/{booking_id}/follow-up", {"date": in_days(2)})
    assert row["follow_up"] == in_days(2)
    row = call(client, "PUT", f"/bookings/{booking_id}/follow-up", {"date": ""})
    assert "follow_up" not in row
    row = call(client, "DELETE", f"/bookings/{booking_id}/notes/{row['notes'][0]['id']}")
    assert "notes" not in row


def test_families_never_see_notes(client, pair):
    booking_id = add_booking(client, pair)["id"]
    call(client, "POST", f"/bookings/{booking_id}/notes", {"text": "private words"}, 201)
    found = client.get(f"/api/bookings/{booking_id}?phone=9000000002")
    assert "private words" not in found.get_data(as_text=True)


def test_erasing_removes_what_could_say_who_they_were(client, db, pair):
    booking_id = add_booking(client, pair)["id"]
    call(client, "POST", f"/bookings/{booking_id}/notes", {"text": "Asha's uncle"}, 201)
    call(client, "PUT", f"/bookings/{booking_id}/follow-up", {"date": DAY})
    call(client, "PUT", f"/bookings/{booking_id}/schedule", {"installments": [
        {"label": "From Asha", "due_date": DAY, "amount": 1000}]})
    call(client, "POST", f"/bookings/{booking_id}/status", {"status": "cancelled"})
    call(client, "POST", f"/bookings/{booking_id}/erase")
    saved = stored(db, booking_id)
    assert "notes" not in saved and "follow_up" not in saved
    assert saved["schedule"][0]["label"] == "Payment"
    assert "Asha" not in str(saved)


def test_unknown_vendor_on_change_is_refused(client, pair):
    booking = add_booking(client, pair)
    call(client, "PATCH", f"/bookings/{booking['id']}",
         {"items": [{"vendor_id": str(ObjectId())}]}, 400)
