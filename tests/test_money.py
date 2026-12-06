"""Money written down by the founder, invoices, and the extras vendors offer."""

from datetime import datetime, timedelta, timezone

import pytest

import housekeeping
from app import create_app
from helpers import in_days

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}


@pytest.fixture
def client(db):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(client, name="Shaadi Frames", category="photographer", price=60000):
    response = client.post("/api/admin/vendors", headers=AUTH, json={
        "name": name, "category": category, "city": "Delhi", "price": price, "rating": 4.5,
    })
    return response.get_json()["id"]


def edit(client, vendor_id, **changes):
    return client.patch(f"/api/admin/vendors/{vendor_id}", json=changes, headers=AUTH)


@pytest.fixture
def photo(client):
    return add_vendor(client)


def send(client, vendor_id, day=40, item=None, **changes):
    body = {
        "customer_name": "Priya Sharma",
        "customer_phone": "9000000001",
        "city": "Delhi",
        "event_date": in_days(day),
        "consent": True,
        "items": [{"vendor_id": vendor_id, **(item or {})}],
        **changes,
    }
    return client.post("/api/bookings", json=body)


def booked(client, vendor_id, **changes):
    response = send(client, vendor_id, **changes)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def set_status(client, booking_id, status):
    response = client.post(f"/api/admin/bookings/{booking_id}/status",
                           json={"status": status}, headers=AUTH)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def pay(client, booking_id, amount, **changes):
    body = {"amount": amount, "method": "upi", "date": in_days(0), **changes}
    return client.post(f"/api/admin/bookings/{booking_id}/payments", json=body, headers=AUTH)


def strike(client, booking_id, entry_id):
    return client.post(f"/api/admin/bookings/{booking_id}/payments/{entry_id}/void",
                       json={}, headers=AUTH)


def invoice(client, booking_id):
    return client.post(f"/api/admin/bookings/{booking_id}/invoice", json={}, headers=AUTH)


def listed(client, booking_id):
    rows = client.get("/api/admin/bookings", headers=AUTH).get_json()["bookings"]
    return next(row for row in rows if row["id"] == booking_id)


# --- money received ---


def test_an_advance_is_recorded_and_the_balance_follows(client, photo):
    booking_id = booked(client, photo)
    assert listed(client, booking_id)["balance"] == 60000
    response = pay(client, booking_id, 20000, reference="UTR 123")
    assert response.status_code == 201, response.get_json()
    row = response.get_json()
    assert (row["paid"], row["balance"]) == (20000, 40000)
    [entry] = row["payments"]
    assert entry["kind"] == "received" and entry["method"] == "upi"
    assert entry["reference"] == "UTR 123" and entry["voided"] is False
    assert pay(client, booking_id, 40000, method="cash").get_json()["balance"] == 0


def test_families_do_not_see_the_money_entries(client, photo):
    booking_id = booked(client, photo)
    pay(client, booking_id, 20000, reference="UTR 123")
    public = client.get(f"/api/bookings/{booking_id}").get_json()
    assert not {"paid", "balance", "payments", "invoice_number"} & public.keys()
    assert "UTR 123" not in str(public)


def test_money_routes_need_the_admin_key(client, photo):
    booking_id = booked(client, photo)
    for path in (f"/api/admin/bookings/{booking_id}/payments",
                 f"/api/admin/bookings/{booking_id}/payments/abc/void",
                 f"/api/admin/bookings/{booking_id}/invoice"):
        assert client.post(path, json={}).status_code == 401


def test_more_than_the_balance_is_refused(client, photo):
    booking_id = booked(client, photo)
    pay(client, booking_id, 50000)
    response = pay(client, booking_id, 10001)
    assert response.status_code == 400
    assert response.get_json() == {"error": "amount is more than the balance of ₹10,000"}
    assert listed(client, booking_id)["paid"] == 50000


@pytest.mark.parametrize("changes, start", [
    ({"amount": 0}, "amount"),
    ({"amount": -5}, "amount"),
    ({"amount": 10.5}, "amount"),
    ({"amount": "100"}, "amount"),
    ({"amount": True}, "amount"),
    ({"method": "barter"}, "method"),
    ({"kind": "gift"}, "kind"),
    ({"date": "yesterday"}, "date"),
    ({"date": in_days(1)}, "date cannot be in the future"),
    ({"date": in_days(-800)}, "date cannot be more than a year before"),
    ({"reference": "x" * 101}, "reference"),
    ({"reference": 5}, "reference"),
])
def test_a_bad_entry_is_refused(client, photo, changes, start):
    booking_id = booked(client, photo)
    response = pay(client, booking_id, **{"amount": 100, **changes})
    assert response.status_code == 400
    assert response.get_json()["error"].startswith(start)
    assert listed(client, booking_id)["payments"] == []


def test_money_for_an_unknown_booking(client):
    assert pay(client, "nosuchbooking", 100).status_code == 404
    assert strike(client, "nosuchbooking", "x").status_code == 404
    assert invoice(client, "nosuchbooking").status_code == 404


def test_a_cancelled_booking_takes_refunds_only(client, photo):
    booking_id = booked(client, photo)
    pay(client, booking_id, 20000)
    set_status(client, booking_id, "cancelled")
    row = listed(client, booking_id)
    assert (row["paid"], row["balance"]) == (20000, 0)
    assert pay(client, booking_id, 100).get_json()["error"].startswith("a cancelled booking")
    too_much = pay(client, booking_id, 20001, kind="refund")
    assert "only ₹20,000 is held" in too_much.get_json()["error"]
    row = pay(client, booking_id, 15000, kind="refund").get_json()
    assert row["paid"] == 5000


def test_an_entry_struck_out_stays_on_record_but_does_not_count(client, photo):
    booking_id = booked(client, photo)
    entry = pay(client, booking_id, 20000).get_json()["payments"][0]
    row = strike(client, booking_id, entry["id"]).get_json()
    assert (row["paid"], row["balance"]) == (0, 60000)
    assert row["payments"][0]["voided"] is True
    again = strike(client, booking_id, entry["id"])
    assert again.get_json() == {"error": "this entry is already struck out"}
    assert strike(client, booking_id, "nosuchentry").status_code == 404


def test_striking_out_never_leaves_sums_that_do_not_add_up(client, photo):
    booking_id = booked(client, photo)
    first = pay(client, booking_id, 60000).get_json()["payments"][0]
    refund = pay(client, booking_id, 60000, kind="refund").get_json()["payments"][1]
    # without the receipt, the refund gave back money that never came
    assert strike(client, booking_id, first["id"]).status_code == 400
    pay(client, booking_id, 60000)
    # without the refund, more would be held than the booking costs
    assert strike(client, booking_id, refund["id"]).status_code == 400
    assert listed(client, booking_id)["paid"] == 60000


def test_a_booking_money_was_taken_for_does_not_lapse(client, db, photo):
    booking_id = booked(client, photo)
    assert "expires_at" in db.bookings.find_one({"_id": booking_id})
    entry = pay(client, booking_id, 5000).get_json()["payments"][0]
    assert "expires_at" not in db.bookings.find_one({"_id": booking_id})
    assert "confirm_by" not in client.get(f"/api/bookings/{booking_id}").get_json()
    # even if a date is there from before
    past = datetime.now(timezone.utc) - timedelta(days=1)
    db.bookings.update_one({"_id": booking_id}, {"$set": {"expires_at": past}})
    assert housekeeping.expire_pending(db) == 0
    db.bookings.update_one({"_id": booking_id}, {"$unset": {"expires_at": ""}})
    # nor does going back to pending start the clock
    set_status(client, booking_id, "confirmed")
    set_status(client, booking_id, "pending")
    assert "expires_at" not in db.bookings.find_one({"_id": booking_id})
    # struck out as a mistake: it is an ordinary request again
    strike(client, booking_id, entry["id"])
    assert "expires_at" in db.bookings.find_one({"_id": booking_id})


def test_erasing_details_also_erases_payment_references(client, db, photo):
    booking_id = booked(client, photo)
    other = booked(client, photo, day=41)  # no money: erasing it must still work
    pay(client, booking_id, 5000, reference="PRIYA@UPI")
    pay(client, booking_id, 100, method="cash")
    for each in (booking_id, other):
        set_status(client, each, "cancelled")
        response = client.post(f"/api/admin/bookings/{each}/erase", json={}, headers=AUTH)
        assert response.status_code == 200, response.get_json()
    stored = db.bookings.find_one({"_id": booking_id})
    assert "PRIYA" not in str(stored)
    assert [e["amount"] for e in stored["payments"]] == [5000, 100]
    assert stored["paid"] == 5100


# --- invoices ---


def test_a_confirmed_booking_gets_one_invoice_number_for_good(client, photo):
    first = booked(client, photo)
    second = booked(client, photo, day=41)
    set_status(client, first, "confirmed")
    set_status(client, second, "confirmed")
    one = invoice(client, second).get_json()
    assert one["kind"] == "invoice" and one["title"] == "Invoice"
    assert one["booking"]["invoice_number"] == "VH-00001"
    assert one["dated"] == in_days(0)
    assert one["business"] == {"name": "Vihara", "contact": "privacy@example.test"}
    assert invoice(client, first).get_json()["booking"]["invoice_number"] == "VH-00002"
    assert invoice(client, second).get_json()["booking"]["invoice_number"] == "VH-00001"


def test_before_confirming_it_is_a_pro_forma_without_a_number(client, photo):
    booking_id = booked(client, photo)
    reply = invoice(client, booking_id).get_json()
    assert reply["kind"] == "proforma" and reply["title"] == "Pro forma invoice"
    assert "invoice_number" not in reply["booking"]
    assert reply["payment_note"] == "Awaiting confirmation. Nothing has been paid."
    pay(client, booking_id, 100)
    assert invoice(client, booking_id).get_json()["payment_note"] == "Awaiting confirmation."


def test_the_invoice_says_what_is_still_owed(client, photo):
    booking_id = booked(client, photo)
    set_status(client, booking_id, "confirmed")
    assert "pay as agreed" in invoice(client, booking_id).get_json()["payment_note"]
    pay(client, booking_id, 100)
    assert "pay the balance" in invoice(client, booking_id).get_json()["payment_note"]
    pay(client, booking_id, 59900)
    assert invoice(client, booking_id).get_json()["payment_note"].startswith("Paid in full")


def test_a_cancelled_booking_has_no_invoice(client, photo):
    booking_id = booked(client, photo)
    set_status(client, booking_id, "cancelled")
    response = invoice(client, booking_id)
    assert response.status_code == 400
    assert response.get_json() == {"error": "a cancelled booking has no invoice"}


# --- extras ---


EXTRAS = [{"name": "Drone filming", "price": 15000}, {"name": "Same day edit", "price": 0}]


def offer(client, vendor_id, extras=EXTRAS):
    response = edit(client, vendor_id, options=extras)
    assert response.status_code == 200, response.get_json()
    return response.get_json().get("options", [])


def test_a_vendors_extras_are_shown_to_families(client, photo):
    saved = offer(client, photo)
    assert [(o["name"], o["price"]) for o in saved] == [("Drone filming", 15000),
                                                       ("Same day edit", 0)]
    [vendor] = client.get("/api/vendors").get_json()["vendors"]
    assert vendor["options"] == saved


def test_an_extra_keeps_its_id_when_edited(client, photo):
    drone, edit_ = offer(client, photo)
    changed = offer(client, photo, [{**drone, "price": 18000},
                                    {"name": "Album", "price": 9000, "id": "made-up"}])
    assert changed[0] == {**drone, "price": 18000}
    assert changed[1]["id"] not in (drone["id"], edit_["id"], "made-up")
    assert offer(client, photo, []) == []
    assert "options" not in client.get("/api/vendors").get_json()["vendors"][0]


@pytest.mark.parametrize("extras", [
    "drone",
    ["drone"],
    [{"name": "", "price": 1}],
    [{"price": 1}],
    [{"name": "x" * 61, "price": 1}],
    [{"name": "Drone"}],
    [{"name": "Drone", "price": -1}],
    [{"name": "Drone", "price": 1.5}],
    [{"name": "Drone", "price": True}],
    [{"name": "Drone", "price": 1}, {"name": "drone", "price": 2}],
    [{"name": f"Extra {n}", "price": 1} for n in range(13)],
])
def test_bad_extras_are_refused(client, photo, extras):
    assert edit(client, photo, options=extras).status_code == 400
    assert "options" not in client.get("/api/vendors").get_json()["vendors"][0]


def test_a_registration_cannot_set_extras(client, db):
    response = client.post("/api/vendor-applications", json={
        "name": "New Frames", "category": "photographer", "city": "Delhi", "price": 1000,
        "contact_name": "A Person", "phone": "9000000002", "email": "a@example.com",
        "consent": True, "options": [{"name": "Free money", "price": 1}],
    })
    assert response.status_code == 201, response.get_json()
    assert "options" not in db.vendor_applications.find_one()


def test_chosen_extras_are_priced_into_the_booking(client, db, photo):
    drone, same_day = offer(client, photo)
    booking_id = booked(client, photo, item={"option_ids": [same_day["id"], drone["id"]]},
                        expected_total=75000)
    row = listed(client, booking_id)
    assert row["total"] == 75000 and row["commission"] == 7500
    assert row["items"][0]["price"] == 75000
    assert row["items"][0]["options"] == EXTRAS  # in the vendor's order
    # what was booked does not change when the vendor's list does
    offer(client, photo, [])
    assert client.get(f"/api/bookings/{booking_id}").get_json()["items"][0]["options"] == EXTRAS


def test_extras_nobody_chose_cost_nothing(client, photo):
    offer(client, photo)
    row = listed(client, booked(client, photo))
    assert row["total"] == 60000 and "options" not in row["items"][0]


@pytest.mark.parametrize("wanted", ["abc", [1], ["nosuch"], None])
def test_bad_extra_choices(client, photo, wanted):
    drone, _ = offer(client, photo)
    chosen = [drone["id"], drone["id"]] if wanted is None else wanted
    response = send(client, photo, item={"option_ids": chosen})
    assert response.status_code == 400
    assert "extra" in response.get_json()["error"]


def test_a_changed_extra_price_asks_the_family_to_look_again(client, photo):
    drone, same_day = offer(client, photo)
    offer(client, photo, [{**drone, "price": 20000}, same_day])
    response = send(client, photo, item={"option_ids": [drone["id"]]}, expected_total=75000)
    assert response.get_json()["error"].startswith("prices have changed")
