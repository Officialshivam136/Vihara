"""Booking requests (build steps 9 to 13, features F3 to F6)."""

import threading

import pytest
from bson import ObjectId

import app as application
from app import commission_for, create_app, parse_percent, today
from helpers import in_days


WEDDING = in_days(100)
TRIP_DAY = in_days(105)


@pytest.fixture
def vendors(db):
    """Vendor ids (as strings) by short name."""
    rows = [
        ("photo", "photographer", "Delhi", 60000),
        ("photo2", "photographer", "Delhi", 45000),
        ("food", "caterer", "Delhi", 250000),
        ("decor", "decorator", "Delhi", 120000),
        ("trip", "honeymoon", "Delhi", 75000),
        ("away", "caterer", "Noida", 90000),
    ]
    ids = {}
    for name, category, city, price in rows:
        result = db.vendors.insert_one(
            {
                "name": name,
                "category": category,
                "city": city,
                "price": price,
                "rating": 4,
            }
        )
        ids[name] = str(result.inserted_id)
    return ids


def payload(*vendor_ids, **changes):
    base = {
        "customer_name": "Test Family",
        "customer_phone": "98765 43210",
        "city": "Delhi",
        "event_date": WEDDING,
        "consent": True,
        "items": [{"vendor_id": vendor_id} for vendor_id in vendor_ids],
    }
    return {**base, **changes}


def trip(vendors, day=TRIP_DAY):
    return {"vendor_id": vendors["trip"], "service_date": day}


def book(client, body):
    return client.post("/api/bookings", json=body)


def assert_rejected(response, db, message, stored=0):
    assert response.status_code == 400
    assert message in response.get_json()["error"]
    assert db.bookings.count_documents({}) == stored


def free_names(client, day):
    response = client.get(f"/api/vendors?date={day}")
    return {v["name"] for v in response.get_json()["vendors"]}


# --- a valid request ---


def test_valid_bundle_is_stored_as_pending(client, db, vendors):
    response = book(client, payload(vendors["photo"], vendors["food"]))
    assert response.status_code == 201
    body = response.get_json()
    assert body["status"] == "pending"
    assert body["total"] == 310000

    stored = db.bookings.find_one({"_id": body["id"]})
    assert stored["commission"] == 31000
    assert stored["active"] is True
    assert stored["created_at"] is not None
    assert stored["customer_phone"] == "98765 43210"  # as entered
    assert [i["service_date"] for i in stored["items"]] == [WEDDING, WEDDING]
    assert "customer_name" not in body


def test_single_vendor_booking_is_allowed(client, vendors):
    assert book(client, payload(vendors["decor"])).status_code == 201


def test_booking_today_is_allowed(client, vendors):
    body = payload(vendors["photo"], event_date=today())
    assert book(client, body).status_code == 201


def test_city_ignores_case_and_is_stored_as_the_vendor_spells_it(client, vendors):
    response = book(client, payload(vendors["photo"], city="delhi"))
    assert response.get_json()["city"] == "Delhi"


@pytest.mark.parametrize("phone", ["9876543210", "+91 98765-43210"])
def test_accepted_phone_formats(client, vendors, phone):
    body = payload(vendors["photo"], customer_phone=phone)
    assert book(client, body).status_code == 201


def test_booking_ids_are_long_and_differ(client, vendors):
    first = book(client, payload(vendors["photo"])).get_json()["id"]
    second = book(client, payload(vendors["food"])).get_json()["id"]
    assert first != second
    assert len(first) >= 16


# --- validation ---


@pytest.mark.parametrize(
    "field", ["customer_name", "customer_phone", "city", "event_date"]
)
@pytest.mark.parametrize("value", [None, "", "   ", 123])
def test_required_fields(client, db, vendors, field, value):
    body = payload(vendors["photo"], **{field: value})
    assert_rejected(book(client, body), db, f"{field} is required")


def test_name_length_is_limited(client, db, vendors):
    body = payload(vendors["photo"], customer_name="a" * 101)
    assert_rejected(book(client, body), db, "customer_name must be at most 100")


@pytest.mark.parametrize(
    "phone", ["12345", "987654321", "98765abc10", "9" * 16, "++919876543210"]
)
def test_invalid_phone(client, db, vendors, phone):
    body = payload(vendors["photo"], customer_phone=phone)
    assert_rejected(book(client, body), db, "customer_phone must have 10 to 15 digits")


def test_past_event_date(client, db, vendors):
    body = payload(vendors["photo"], event_date=in_days(-1))
    assert_rejected(book(client, body), db, "event_date cannot be in the past")


def test_impossible_event_date(client, db, vendors):
    body = payload(vendors["photo"], event_date="2030-02-30")
    assert_rejected(book(client, body), db, "event_date must be a valid date")


@pytest.mark.parametrize("items", [None, [], "photo"])
def test_at_least_one_vendor(client, db, vendors, items):
    body = payload(items=items)
    assert_rejected(book(client, body), db, "items must list at least one vendor")


@pytest.mark.parametrize("item", ["x", {}, {"vendor_id": "123"}, {"vendor_id": 5}])
def test_item_without_valid_vendor_id(client, db, item):
    body = payload(items=[item])
    assert_rejected(book(client, body), db, "each item needs a valid vendor_id")


def test_unknown_vendor(client, db):
    body = payload(str(ObjectId()))
    assert_rejected(book(client, body), db, "does not exist")


def test_vendor_must_be_in_the_city(client, db, vendors):
    body = payload(vendors["away"])
    assert_rejected(book(client, body), db, "away does not operate in Delhi")


@pytest.mark.parametrize("second", ["photo2", "photo"])
def test_second_photographer_is_rejected(client, db, vendors, second):
    body = payload(vendors["photo"], vendors[second])
    assert_rejected(book(client, body), db, "a bundle can only have one photographer")


@pytest.mark.parametrize("body", ["not json", "[1, 2]", ""])
def test_body_must_be_a_json_object(client, db, body):
    response = client.post("/api/bookings", data=body, content_type="application/json")
    assert_rejected(response, db, "request body must be a JSON object")


# --- honeymoon service date ---


def test_honeymoon_on_later_date_does_not_block_the_wedding_date(client, vendors):
    body = payload(items=[{"vendor_id": vendors["photo"]}, trip(vendors)])
    response = book(client, body)
    assert response.status_code == 201
    dates = [i["service_date"] for i in response.get_json()["items"]]
    assert dates == [WEDDING, TRIP_DAY]

    assert "trip" in free_names(client, WEDDING)
    assert "trip" not in free_names(client, TRIP_DAY)
    assert "photo" not in free_names(client, WEDDING)
    assert "photo" in free_names(client, TRIP_DAY)


def test_honeymoon_availability_is_checked_on_its_own_date(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": ObjectId(vendors["trip"]), "blocked_date": TRIP_DAY}
    )
    body = payload(items=[trip(vendors)])
    assert_rejected(book(client, body), db, f"trip is not available on {TRIP_DAY}")
    # blocked on the trip day only, so another day works
    assert book(client, payload(items=[trip(vendors, in_days(110))])).status_code == 201


def test_honeymoon_blocked_on_wedding_date_can_still_travel_later(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": ObjectId(vendors["trip"]), "blocked_date": WEDDING}
    )
    assert book(client, payload(items=[trip(vendors)])).status_code == 201


def test_honeymoon_date_defaults_to_the_wedding_date(client, vendors):
    response = book(client, payload(vendors["trip"]))
    assert response.get_json()["items"][0]["service_date"] == WEDDING


def test_honeymoon_cannot_start_before_the_wedding(client, db, vendors):
    body = payload(items=[trip(vendors, in_days(99))])
    assert_rejected(book(client, body), db, "cannot be before event_date")


def test_only_a_honeymoon_may_have_another_date(client, db, vendors):
    body = payload(items=[{"vendor_id": vendors["photo"], "service_date": TRIP_DAY}])
    assert_rejected(book(client, body), db, "can only differ from event_date")


def test_invalid_service_date(client, db, vendors):
    body = payload(items=[trip(vendors, "soon")])
    assert_rejected(book(client, body), db, "service_date must be a valid date")


# --- double booking ---


def test_second_request_for_same_vendor_and_date_fails(client, db, vendors):
    assert book(client, payload(vendors["photo"])).status_code == 201
    response = book(client, payload(vendors["photo"], vendors["food"]))
    assert_rejected(response, db, f"photo is not available on {WEDDING}", stored=1)
    assert "food" in free_names(client, WEDDING)  # nothing was half-booked


def test_blocked_vendor_cannot_be_booked(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": ObjectId(vendors["food"]), "blocked_date": WEDDING}
    )
    response = book(client, payload(vendors["food"]))
    assert_rejected(response, db, f"food is not available on {WEDDING}")


def test_same_vendor_can_be_booked_on_another_date(client, vendors):
    assert book(client, payload(vendors["photo"])).status_code == 201
    other = payload(vendors["photo"], event_date=in_days(101))
    assert book(client, other).status_code == 201


def test_multi_item_bookings_pair_each_vendor_with_its_own_date(client, vendors):
    first = payload(items=[{"vendor_id": vendors["photo"]}, trip(vendors)])
    assert book(client, first).status_code == 201
    # photo on TRIP_DAY and trip on WEDDING are both still free
    second = payload(vendors["photo"], event_date=TRIP_DAY)
    assert book(client, second).status_code == 201
    assert book(client, payload(vendors["trip"])).status_code == 201


def test_index_stops_a_booking_that_slipped_past_the_check(
    client, db, vendors, monkeypatch
):
    assert book(client, payload(vendors["photo"])).status_code == 201
    # As if both requests had checked availability before either was saved.
    monkeypatch.setattr(application, "unavailable_vendor_ids", lambda db, day: set())
    response = book(client, payload(vendors["food"], vendors["photo"]))
    assert_rejected(response, db, f"photo is not available on {WEDDING}", stored=1)


def test_simultaneous_requests_only_one_succeeds(db, vendors):
    flask_app = create_app(db)
    count = 8
    start = threading.Barrier(count)
    results = []

    def send():
        client = flask_app.test_client()
        start.wait()
        response = book(client, payload(vendors["photo"]))
        results.append((response.status_code, response.get_json()))

    threads = [threading.Thread(target=send) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(code for code, _ in results) == [201] + [400] * (count - 1)
    errors = {body["error"] for code, body in results if code == 400}
    assert errors == {f"photo is not available on {WEDDING}"}
    assert db.bookings.count_documents({}) == 1


def test_vendor_is_free_again_after_cancellation(client, db, vendors):
    booking_id = book(client, payload(vendors["photo"])).get_json()["id"]
    db.bookings.update_one(
        {"_id": booking_id}, {"$set": {"status": "cancelled", "active": False}}
    )
    assert "photo" in free_names(client, WEDDING)
    assert book(client, payload(vendors["photo"])).status_code == 201


# --- total and commission ---


@pytest.mark.parametrize(
    "total, percent, expected",
    [
        (310000, "10", 31000),
        (0, "10", 0),
        (4, "10", 0),  # 0.4
        (5, "10", 1),  # 0.5 rounds up
        (25, "10", 3),  # 2.5 rounds up, not to even
        (99999, "10", 10000),  # 9999.9
        (100, "12.5", 13),  # 12.5
        (1005, "7.5", 75),  # 75.375
    ],
)
def test_commission_rounding(total, percent, expected):
    assert commission_for(total, parse_percent(percent)) == expected


def test_commission_rate_comes_from_the_environment(db, vendors, monkeypatch):
    monkeypatch.setenv("COMMISSION_PERCENT", "12.5")
    client = create_app(db).test_client()
    booking_id = book(client, payload(vendors["photo"])).get_json()["id"]
    assert db.bookings.find_one({"_id": booking_id})["commission"] == 7500


def test_full_bundle_total(client, db, vendors):
    items = [{"vendor_id": vendors[n]} for n in ("photo", "food", "decor")]
    body = book(client, payload(items=items + [trip(vendors)])).get_json()
    assert body["total"] == 60000 + 250000 + 120000 + 75000
    assert db.bookings.find_one({"_id": body["id"]})["commission"] == 50500


@pytest.mark.parametrize("bad", ["abc", "-1", "101", "NaN", "inf", ""])
def test_invalid_commission_rate_stops_the_app(db, bad):
    with pytest.raises(ValueError, match="COMMISSION_PERCENT"):
        create_app(db, commission_percent=bad)


# --- booking details ---


def test_booking_details_list_items_with_dates_and_prices(client, db, vendors):
    items = [{"vendor_id": vendors["photo"]}, trip(vendors)]
    created = book(client, payload(items=items)).get_json()
    # a later price change must not alter an existing booking
    db.vendors.update_one(
        {"_id": ObjectId(vendors["photo"])}, {"$set": {"price": 1}}
    )

    response = client.get(f"/api/bookings/{created['id']}")
    assert response.status_code == 200
    body = response.get_json()
    assert body == created
    assert body["items"] == [
        {
            "vendor_id": vendors["photo"],
            "vendor_name": "photo",
            "category": "photographer",
            "service_date": WEDDING,
            "price": 60000,
        },
        {
            "vendor_id": vendors["trip"],
            "vendor_name": "trip",
            "category": "honeymoon",
            "service_date": TRIP_DAY,
            "price": 75000,
        },
    ]
    assert "customer_phone" not in body
    assert "commission" not in body


def test_unknown_booking_is_404(client):
    response = client.get("/api/bookings/nope")
    assert response.status_code == 404
    assert response.get_json() == {"error": "booking not found"}


# --- guest count ---


def test_guest_count_is_optional_and_kept(client, db, vendors):
    response = book(client, payload(vendors["photo"], guests=250))
    assert response.status_code == 201
    assert response.get_json()["guests"] == 250
    assert db.bookings.find_one()["guests"] == 250


@pytest.mark.parametrize("guests", [None, ""])
def test_no_guest_count_stores_nothing(client, db, vendors, guests):
    response = book(client, payload(vendors["photo"], guests=guests))
    assert response.status_code == 201
    assert "guests" not in response.get_json()
    assert "guests" not in db.bookings.find_one()


@pytest.mark.parametrize("guests", [0, -1, 100001, 2.5, True, "200", [200], 10**30])
def test_a_made_up_guest_count_is_refused(client, db, vendors, guests):
    response = book(client, payload(vendors["photo"], guests=guests))
    assert response.status_code == 400
    assert response.get_json()["error"].startswith("guests must be")
    assert db.bookings.count_documents({}) == 0
