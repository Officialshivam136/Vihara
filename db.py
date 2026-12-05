"""MongoDB schema, indexes and seed data.

The plan's four tables map to three collections, plus one for vendor applications. `booking_items` are embedded in
their booking, so a booking and its items are written in one atomic operation.

Run `python db.py` to create the schema and load the sample vendors.
"""

import json
import os
from pathlib import Path

from pymongo import ASCENDING, DESCENDING, MongoClient, UpdateOne
from pymongo.errors import CollectionInvalid

from config import load_env_file

# The order families see them in.
CATEGORIES = ("photographer", "caterer", "decorator", "venue", "makeup",
              "entertainment", "invites", "mehendi", "honeymoon")
# The services the pilot cannot start without; the rest are welcome extras.
CORE_CATEGORIES = ("photographer", "caterer", "decorator", "honeymoon")
BOOKING_STATUSES = ("pending", "confirmed", "cancelled", "completed")

DEFAULT_URI = "mongodb://localhost:27017"
DEFAULT_DB_NAME = "wedding_bundle"
SEED_FILE = Path(__file__).parent / "seed" / "vendors.json"

# Compare strings ignoring case, so "jaipur" finds "Jaipur".
CASE_INSENSITIVE = {"locale": "en", "strength": 2}

_TEXT = {"bsonType": "string", "minLength": 1}
_RUPEES = {"bsonType": ["int", "long"], "minimum": 0}
# Calendar dates are "YYYY-MM-DD" strings: no time zones, and they sort correctly.
_DATE = {"bsonType": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

VALIDATORS = {
    "vendors": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["name", "category", "city", "price", "rating"],
            "properties": {
                "name": _TEXT,
                "category": {"enum": list(CATEGORIES)},
                "city": _TEXT,
                "serves": {"bsonType": "array", "minItems": 1, "items": _TEXT},
                "about": _TEXT,
                "contact_name": _TEXT,  # private: only the founder sees these
                "phone": _TEXT,
                "email": _TEXT,
                "price": _RUPEES,
                "rating": {
                    "bsonType": ["double", "int", "long"],
                    "minimum": 0,
                    "maximum": 5,
                },
                "portfolio_url": {"bsonType": "string", "pattern": r"^https?://\S+$"},
                "hidden": {"bsonType": "bool"},  # no longer offered to families
                "is_sample": {"bsonType": "bool"},
            },
        }
    },
    # Vendors who registered themselves and are waiting for the founder.
    "vendor_applications": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["name", "category", "city", "serves", "price", "contact_name",
                         "phone", "phone_key", "consent_at", "created_at"],
            "properties": {
                "name": _TEXT,
                "category": {"enum": list(CATEGORIES)},
                "city": _TEXT,
                "serves": {"bsonType": "array", "minItems": 1, "items": _TEXT},
                "price": _RUPEES,
                "contact_name": _TEXT,
                "phone": _TEXT,
                "email": _TEXT,  # asked of everyone registering since 2026-12-05
                "phone_key": _TEXT,
                "consent_at": {"bsonType": "date"},
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "vendor_blackouts": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["vendor_id", "blocked_date"],
            "properties": {
                "vendor_id": {"bsonType": "objectId"},
                "blocked_date": _DATE,
            },
        }
    },
    "bookings": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": [
                "_id",
                "customer_name",
                "customer_phone",
                "city",
                "event_date",
                "status",
                "active",
                "total",
                "commission",
                "created_at",
                "items",
            ],
            "properties": {
                # A random string, so booking IDs cannot be guessed.
                "_id": _TEXT,
                "customer_name": _TEXT,
                "customer_phone": _TEXT,
                "customer_email": _TEXT,  # where the booking ID and invoice go
                "emailed_at": {"bsonType": "date"},  # the last email that went
                "emailed_kind": {"enum": ["proforma", "invoice"]},
                "city": _TEXT,
                "event_date": _DATE,
                "status": {"enum": list(BOOKING_STATUSES)},
                "active": {"bsonType": "bool"},
                "total": _RUPEES,
                "commission": _RUPEES,
                "created_at": {"bsonType": "date"},
                "phone_key": _TEXT,  # last ten digits, to limit repeat requests
                "phone_verified": {"bsonType": "bool"},  # entered an SMS code
                "guests": {"bsonType": ["int", "long"], "minimum": 1},
                "expires_at": {"bsonType": "date"},  # while pending
                "expired_at": {"bsonType": "date"},  # lapsed without confirmation
                "consent_at": {"bsonType": "date"},
                "notice_version": _TEXT,
                "erased_at": {"bsonType": "date"},
                "items": {
                    "bsonType": "array",
                    "minItems": 1,
                    "items": {
                        "bsonType": "object",
                        "required": ["vendor_id", "service_date", "price"],
                        "properties": {
                            "vendor_id": {"bsonType": "objectId"},
                            "service_date": _DATE,
                            "price": _RUPEES,
                        },
                    },
                },
            },
        },
        # `active` must be false exactly when the booking is cancelled.
        "$expr": {"$eq": ["$active", {"$ne": ["$status", "cancelled"]}]},
    },
}


def get_database(uri=None, name=None):
    uri = uri or os.environ.get("MONGODB_URI", DEFAULT_URI)
    name = name or os.environ.get("MONGODB_DB", DEFAULT_DB_NAME)
    client = MongoClient(uri, serverSelectionTimeoutMS=3000, tz_aware=True)
    return client[name]


def init_db(db):
    """Create collections, validators and indexes. Safe to run repeatedly."""
    for name, validator in VALIDATORS.items():
        options = {"collation": CASE_INSENSITIVE} if name == "vendors" else {}
        try:
            db.create_collection(name, validator=validator, **options)
        except CollectionInvalid:  # already exists: refresh its validator
            db.command("collMod", name, validator=validator)

    db.vendors.create_index(
        [("city", ASCENDING), ("category", ASCENDING), ("name", ASCENDING)],
        unique=True,
    )
    db.vendors.create_index([("category", ASCENDING), ("rating", DESCENDING)])
    db.vendors.create_index("serves")
    db.vendor_applications.create_index("phone_key")
    db.vendor_applications.create_index("created_at")
    db.vendor_blackouts.create_index(
        [("vendor_id", ASCENDING), ("blocked_date", ASCENDING)], unique=True
    )
    # Double-booking guard: two active bookings cannot share a vendor and date.
    db.bookings.create_index(
        [("items.vendor_id", ASCENDING), ("items.service_date", ASCENDING)],
        name="one_active_booking_per_vendor_date",
        unique=True,
        partialFilterExpression={"active": True},
    )
    db.bookings.create_index([("status", ASCENDING), ("event_date", ASCENDING)])
    # Availability checks look up everything taken on one date.
    db.vendor_blackouts.create_index("blocked_date")
    db.bookings.create_index("items.service_date")
    # Housekeeping and repeat-request checks.
    db.bookings.create_index([("status", ASCENDING), ("expires_at", ASCENDING)])
    db.bookings.create_index("event_date")
    db.bookings.create_index("phone_key", sparse=True)


def load_vendors(db, path=SEED_FILE):
    """Insert or update the vendors in a seed file. Returns how many were new.

    A vendor is identified by city, category and name, so loading the same file
    again does not create duplicates.
    """
    vendors = json.loads(Path(path).read_text(encoding="utf-8"))
    if not vendors:
        return 0
    operations = [
        UpdateOne(
            {key: vendor[key] for key in ("city", "category", "name")},
            {"$set": vendor},
            upsert=True,
            collation=CASE_INSENSITIVE,
        )
        for vendor in vendors
    ]
    return db.vendors.bulk_write(operations).upserted_count


if __name__ == "__main__":
    load_env_file()
    database = get_database()
    init_db(database)
    added = load_vendors(database)
    total = database.vendors.count_documents({})
    print(f"Database '{database.name}': {added} vendors added, {total} in total.")
