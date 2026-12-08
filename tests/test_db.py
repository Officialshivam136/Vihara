"""Schema (build step 4) and seed loader (step 5)."""

import json

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError, WriteError

import cities
import db as database
from helpers import booking


def vendor(**changes):
    base = {
        "name": "Test Studio",
        "category": "photographer",
        "city": "Delhi",
        "price": 50000,
        "rating": 4.5,
    }
    return {**base, **changes}


def test_schema_creates_on_empty_database_and_can_rerun(db):
    database.init_db(db)  # second run on top of the fixture's first
    assert set(db.list_collection_names()) == {
        "vendors",
        "vendor_blackouts",
        "bookings",
        "vendor_applications",
        "settings",
        "photos",
        "work_photos",
        "privacy_requests",
        "promo_codes",
        "tickets",
        "articles",
        "staff",
        "activity",
        "alerts_sent", "enquiries", "costs", "quotes",
        "reviews",
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"category": "florist"},
        {"price": -1},
        {"price": 999.5},
        {"rating": 6},
        {"name": ""},
        {"portfolio_url": "javascript:alert(1)"},
    ],
)
def test_invalid_vendor_is_rejected(db, bad):
    with pytest.raises(WriteError):
        db.vendors.insert_one(vendor(**bad))


def test_same_vendor_cannot_be_added_twice_ignoring_case(db):
    db.vendors.insert_one(vendor())
    with pytest.raises(DuplicateKeyError):
        db.vendors.insert_one(vendor(name="test studio", city="DELHI"))


def test_vendor_date_can_only_be_blocked_once(db):
    blackout = {"vendor_id": ObjectId(), "blocked_date": "2030-02-10"}
    db.vendor_blackouts.insert_one(dict(blackout))
    with pytest.raises(DuplicateKeyError):
        db.vendor_blackouts.insert_one(dict(blackout))


def test_two_active_bookings_cannot_share_vendor_and_date(db):
    vendor_id = ObjectId()
    db.bookings.insert_one(booking("a", vendor_id))
    with pytest.raises(DuplicateKeyError):
        db.bookings.insert_one(booking("b", vendor_id, status="confirmed"))


def test_cancelled_bookings_do_not_hold_the_date(db):
    vendor_id = ObjectId()
    db.bookings.insert_one(booking("a", vendor_id, status="cancelled"))
    db.bookings.insert_one(booking("b", vendor_id, status="cancelled"))
    db.bookings.insert_one(booking("c", vendor_id))


def test_active_flag_must_match_status(db):
    with pytest.raises(WriteError):
        db.bookings.insert_one(booking("a", ObjectId(), "cancelled", active=True))


def test_booking_needs_at_least_one_item(db):
    with pytest.raises(WriteError):
        db.bookings.insert_one(booking("a", ObjectId(), items=[]))


def test_loading_seed_twice_does_not_duplicate(db):
    seed = json.loads(database.SEED_FILE.read_text(encoding="utf-8"))
    assert database.load_vendors(db) == len(seed)
    assert database.load_vendors(db) == 0
    assert db.vendors.count_documents({}) == len(seed)


def test_seed_is_marked_sample_and_covers_every_category(db):
    database.load_vendors(db)
    assert db.vendors.count_documents({"is_sample": {"$ne": True}}) == 0
    assert {v["city"] for v in db.vendors.find()} <= set(cities.CITIES)
    assert all(v["city"] in v["serves"] for v in db.vendors.find())
    assert set(db.vendors.distinct("category")) == set(database.CATEGORIES)
    assert all("Sample" in v["name"] for v in db.vendors.find())
