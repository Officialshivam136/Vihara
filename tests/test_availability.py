"""Availability check and date filter (build steps 7 and 8, feature F2)."""

import pytest

from app import unavailable_vendor_ids
from helpers import booking, item

DAY = "2030-02-10"
OTHER_DAY = "2030-02-17"


@pytest.fixture
def vendors(db):
    """Three vendors; returns their ids by name."""
    ids = {}
    for name, category in [
        ("Photo", "photographer"),
        ("Food", "caterer"),
        ("Trip", "honeymoon"),
    ]:
        ids[name] = db.vendors.insert_one(
            {
                "name": name,
                "category": category,
                "city": "Delhi",
                "price": 50000,
                "rating": 4,
            }
        ).inserted_id
    return ids


def free(client, day, extra=""):
    response = client.get(f"/api/vendors?date={day}{extra}")
    assert response.status_code == 200
    return {v["name"] for v in response.get_json()["vendors"]}


def test_everyone_is_free_with_no_blackouts_or_bookings(client, db, vendors):
    assert unavailable_vendor_ids(db, DAY) == set()
    assert free(client, DAY) == {"Photo", "Food", "Trip"}


def test_blocked_date_excludes_vendor_for_that_date_only(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": vendors["Photo"], "blocked_date": DAY}
    )
    assert unavailable_vendor_ids(db, DAY) == {vendors["Photo"]}
    assert free(client, DAY) == {"Food", "Trip"}
    assert free(client, OTHER_DAY) == {"Photo", "Food", "Trip"}


@pytest.mark.parametrize("status", ["pending", "confirmed", "completed"])
def test_booked_date_excludes_vendor(client, db, vendors, status):
    db.bookings.insert_one(booking("a", vendors["Food"], status))
    assert free(client, DAY) == {"Photo", "Trip"}
    assert free(client, OTHER_DAY) == {"Photo", "Food", "Trip"}


def test_cancelled_booking_does_not_exclude_vendor(client, db, vendors):
    db.bookings.insert_one(booking("a", vendors["Food"], "cancelled"))
    assert free(client, DAY) == {"Photo", "Food", "Trip"}


def test_vendor_reappears_after_cancellation(client, db, vendors):
    db.bookings.insert_one(booking("a", vendors["Food"]))
    assert "Food" not in free(client, DAY)
    db.bookings.update_one(
        {"_id": "a"}, {"$set": {"status": "cancelled", "active": False}}
    )
    assert "Food" in free(client, DAY)


def test_each_item_blocks_only_its_own_service_date(client, db, vendors):
    items = [item(vendors["Photo"], DAY), item(vendors["Trip"], OTHER_DAY)]
    db.bookings.insert_one(booking("a", vendors["Photo"], items=items))
    assert free(client, DAY) == {"Food", "Trip"}
    assert free(client, OTHER_DAY) == {"Photo", "Food"}


def test_date_filter_combines_with_other_filters(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": vendors["Photo"], "blocked_date": DAY}
    )
    assert free(client, DAY, "&category=photographer") == set()
    assert free(client, DAY, "&category=caterer&city=delhi") == {"Food"}


def test_blank_date_is_ignored(client, db, vendors):
    db.vendor_blackouts.insert_one(
        {"vendor_id": vendors["Photo"], "blocked_date": DAY}
    )
    assert free(client, "") == {"Photo", "Food", "Trip"}


@pytest.mark.parametrize(
    "bad", ["tomorrow", "10-02-2030", "20300210", "2030-2-1", "2030-02-30"]
)
def test_invalid_date_returns_clear_error(client, bad):
    response = client.get(f"/api/vendors?date={bad}")
    assert response.status_code == 400
    assert response.get_json() == {
        "error": "date must be a valid date in YYYY-MM-DD format"
    }
