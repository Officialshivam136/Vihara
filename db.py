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
                # Extras a family can add, each with its own price.
                "options": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["id", "name", "price"],
                        "properties": {"id": _TEXT, "name": _TEXT, "price": _RUPEES},
                    },
                },
                # Private: how to pay them, their agreement and their own rate.
                "commission_percent": {"bsonType": ["double", "int", "long"]},
                "upi_id": _TEXT,
                "bank_holder": _TEXT,
                "bank_account": _TEXT,
                "bank_ifsc": _TEXT,
                "pan": _TEXT,
                "agreement_date": _DATE,
                "portal_key": _TEXT,  # fingerprint of the key in their private link
                "rating": {
                    "bsonType": ["double", "int", "long"],
                    "minimum": 0,
                    "maximum": 5,
                },
                "portfolio_url": {"bsonType": "string", "pattern": r"^https?://\S+$"},
                "drive_url": {"bsonType": "string", "pattern": r"^https://\S+$"},
                "work_photos": {"bsonType": "array", "maxItems": 6, "items": _TEXT},  # work.py
                # Sent by the vendor from their private link, until the founder looks.
                "waiting_photos": {"bsonType": "array", "maxItems": 6, "items": _TEXT},
                "packages": {  # offers.py
                    "bsonType": "array",
                    "maxItems": 6,
                    "items": {
                        "bsonType": "object",
                        "required": ["id", "name", "price", "includes"],
                        "properties": {"id": _TEXT, "name": _TEXT, "price": _RUPEES,
                                       "includes": {"bsonType": "array", "items": _TEXT}},
                    },
                },
                # Changes the vendor asked for from their own page, until the founder
                # looks: {set: {...}, unset: [...], sent_at}.
                "proposal": {"bsonType": "object", "required": ["sent_at"]},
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
                "drive_url": {"bsonType": "string", "pattern": r"^https://\S+$"},
                "work_photos": {"bsonType": "array", "maxItems": 6, "items": _TEXT},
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
    # One document, _id "site": what the founder set in the admin page.
    "settings": {
        "$jsonSchema": {
            "bsonType": "object",
            "properties": {
                "theme": _TEXT,
                "invoice": {"bsonType": "object"},
                "alerts_email": {"bsonType": "string"},
                "site": {"bsonType": "object"},
                "packages": {"bsonType": "array"},
                "cities": {"bsonType": "array", "items": _TEXT},
                "commission_percent": {"bsonType": ["double", "int", "long"]},
            },
        }
    },
    "photos": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["data", "created_at"],
            "properties": {"data": {"bsonType": "binData"}, "created_at": {"bsonType": "date"}},
        }
    },
    # Photos of a vendor's own work (work.py): an application's until approved.
    "work_photos": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["data", "created_at"],
            "properties": {
                "_id": _TEXT,
                "data": {"bsonType": "binData"},
                "created_at": {"bsonType": "date"},
                "application_id": {"bsonType": "objectId"},
                "vendor_id": {"bsonType": "objectId"},
            },
        }
    },
    "promo_codes": {  # growth.py
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["kind", "value", "used", "active", "created_at"],
            "properties": {
                "_id": {"bsonType": "string", "pattern": "^[A-Z0-9]{3,20}$"},
                "kind": {"enum": ["percent", "flat"]},
                "value": {"bsonType": ["int", "long"], "minimum": 1},
                "used": {"bsonType": ["int", "long"], "minimum": 0},
                "max_uses": {"bsonType": ["int", "long"], "minimum": 1},
                "min_total": {"bsonType": ["int", "long"], "minimum": 1},
                "until": _DATE,
                "active": {"bsonType": "bool"},
                "package_key": _TEXT,
                "note": _TEXT,
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "tickets": {  # desk.py
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["kind", "from", "name", "phone", "subject", "status", "created_at"],
            "properties": {
                "kind": {"enum": ["vendor_complaint", "customer_complaint", "support"]},
                "from": {"enum": ["family", "vendor"]},
                "name": _TEXT,
                "phone": _TEXT,
                "subject": _TEXT,
                "issue": {"enum": ["no_show", "cancellation", "quality", "payment",
                                   "behaviour", "other"]},
                "details": _TEXT,
                "booking_id": _TEXT,
                "vendor_id": {"bsonType": "objectId"},
                "status": {"enum": ["open", "working", "closed"]},
                "assigned_to": _TEXT,
                "resolution": _TEXT,
                "notes": {"bsonType": "array", "maxItems": 50},
                "created_at": {"bsonType": "date"},
                "closed_at": {"bsonType": "date"},
                "email": _TEXT,
                "source": {"enum": ["website"]},  # sent from the contact form
            },
        }
    },
    "enquiries": {  # enquiries.py
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["name", "phone", "stage", "source", "created_at", "updated_at"],
            "properties": {
                "name": _TEXT,
                "phone": _TEXT,
                "stage": {"enum": ["new", "quoted", "booked", "lost"]},
                "source": {"enum": ["instagram", "facebook", "google", "referral", "website",
                                    "whatsapp", "walk_in", "vendor", "other"]},
                "city": _TEXT,
                "wedding_date": _DATE,
                "follow_up": _DATE,
                "budget": {"bsonType": ["int", "long"], "minimum": 1},
                "booking_id": _TEXT,
                "assigned_to": _TEXT,
                "lost_reason": _TEXT,
                "details": _TEXT,
                "phone_key": _TEXT,  # the last ten digits, to match the same number
                "checkout": {"bsonType": "bool"},  # stopped at the booking form on the site
                "notes": {"bsonType": "array", "maxItems": 50},
                "created_at": {"bsonType": "date"},
                "updated_at": {"bsonType": "date"},
            },
        }
    },
    "quotes": {  # quotes.py: what a family is offered, by a private link
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["request", "total", "lines", "status", "valid_until", "made_by",
                         "created_at"],
            "properties": {
                "request": {"bsonType": "object"},
                "total": {"bsonType": ["int", "long"], "minimum": 0},
                "lines": {"bsonType": "array", "minItems": 1},
                "status": {"enum": ["open", "accepting", "accepted", "withdrawn"]},
                "valid_until": _DATE,
                "made_by": _TEXT,
                "enquiry_id": _TEXT,
                "booking_id": _TEXT,
                "note": _TEXT,
                "created_at": {"bsonType": "date"},
                "accepted_at": {"bsonType": "date"},
            },
        }
    },
    "costs": {  # costs.py
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["month", "kind", "amount", "created_at"],
            "properties": {
                "month": {"bsonType": "string", "pattern": r"^\d{4}-\d{2}$"},
                "kind": {"enum": ["ads", "salaries", "tools", "rent", "travel", "fees", "other"]},
                "amount": {"bsonType": ["int", "long"], "minimum": 1},
                "note": _TEXT,
                "created_at": {"bsonType": "date"},
            },
        }
    },
    "articles": {  # articles.py
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["kind", "title", "body", "published", "updated_at"],
            "properties": {
                "kind": {"enum": ["tip", "spotlight", "faq"]},
                "title": _TEXT,
                "body": {"bsonType": "array", "minItems": 1, "items": _TEXT},
                "vendor_id": {"bsonType": "objectId"},
                "published": {"bsonType": "bool"},
                "updated_at": {"bsonType": "date"},
            },
        }
    },
    # A family asking to see, correct or erase their details (requests_log.py).
    "privacy_requests": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["name", "phone", "kind", "received", "status", "created_at"],
            "properties": {
                "name": _TEXT,
                "phone": _TEXT,
                "kind": {"enum": ["see", "correct", "withdraw", "erase"]},
                "details": _TEXT,
                "received": _DATE,
                "status": {"enum": ["open", "done"]},
                "answer": _TEXT,
                "created_at": {"bsonType": "date"},
                "done_at": {"bsonType": "date"},
            },
        }
    },
    "staff": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["username", "name", "role", "password_hash", "active", "version"],
            "properties": {
                "username": _TEXT,
                "name": _TEXT,
                "role": {"enum": ["manager", "bookings"]},
                "email": _TEXT,  # for the morning email, if they want it
                "phone": _TEXT,  # for the code at sign-in, as +91...
                "target": {"bsonType": ["int", "long"], "minimum": 0},  # bookings a month
                "password_hash": _TEXT,
                "active": {"bsonType": "bool"},
                "version": {"bsonType": ["int", "long"]},
            },
        }
    },
    "activity": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["at", "who", "role", "what"],
            "properties": {"at": {"bsonType": "date"}, "who": _TEXT, "what": _TEXT},
        }
    },
    "reviews": {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["booking_id", "vendor_id", "stars", "status", "created_at"],
            "properties": {
                "booking_id": _TEXT,
                "vendor_id": {"bsonType": "objectId"},
                "stars": {"bsonType": ["int", "long"], "minimum": 1, "maximum": 5},
                "comment": _TEXT,
                "status": {"enum": ["waiting", "shown", "hidden"]},
                "created_at": {"bsonType": "date"},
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
                "total": _RUPEES,  # what the family pays, after any discount
                "commission": _RUPEES,  # what you keep, after any discount
                "discount": _RUPEES,
                "promo_code": _TEXT,  # growth.py
                "confirmed_at": {"bsonType": "date"},
                "completed_at": {"bsonType": "date"},
                # The cancellation rule as it applied the day it was cancelled. refunds.py
                "cancel_terms": {
                    "bsonType": "object",
                    "required": ["day", "days_before", "percent"],
                    "properties": {"day": _DATE, "days_before": {"bsonType": ["int", "long"]},
                                   "percent": {"bsonType": ["int", "long"]}},
                },
                "created_at": {"bsonType": "date"},
                "edited_at": {"bsonType": "date"},
                "added_by_admin": {"bsonType": "bool"},
                "follow_up": _DATE,
                "haldi_date": _DATE,  # when the haldi and mehndi part of the plan is due
                "assigned_to": _TEXT,  # "owner" or a staff member's id: who looks after it
                # Reminders sent to the family: one per payment part and one before
                # the wedding, on each way of reaching them. reminders.py
                "reminders": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["key", "channel", "state", "at"],
                        "properties": {
                            "key": _TEXT,
                            "channel": {"enum": ["email", "whatsapp"]},
                            "state": {"enum": ["sending", "sent"]},
                            "at": {"bsonType": "date"},
                        },
                    },
                },
                "notes": {
                    "bsonType": "array",
                    "items": {"bsonType": "object", "required": ["id", "text", "by", "at"]},
                },
                "schedule": {  # when the family is to pay what
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["label", "due_date", "amount"],
                        "properties": {"label": _TEXT, "due_date": _DATE, "amount": _RUPEES},
                    },
                },
                "review_key": _TEXT,
                "phone_key": _TEXT,  # last ten digits, to limit repeat requests
                "phone_verified": {"bsonType": "bool"},  # entered an SMS code
                "guests": {"bsonType": ["int", "long"], "minimum": 1},
                "expires_at": {"bsonType": "date"},  # while pending
                "expired_at": {"bsonType": "date"},  # lapsed without confirmation
                "consent_at": {"bsonType": "date"},
                "notice_version": _TEXT,
                "erased_at": {"bsonType": "date"},
                # Money taken outside the site and written down by the founder.
                "paid": _RUPEES,  # received less refunded
                "payments": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["id", "kind", "amount", "method", "date", "recorded_at"],
                        "properties": {
                            "id": _TEXT,
                            "kind": {"enum": ["received", "refund"]},
                            "amount": _RUPEES,
                            "method": {"enum": ["upi", "cash", "bank", "card", "cheque"]},
                            "date": _DATE,
                            "reference": _TEXT,
                            "recorded_at": {"bsonType": "date"},
                            "voided_at": {"bsonType": "date"},
                        },
                    },
                },
                "invoice_seq": {"bsonType": ["int", "long"], "minimum": 1},
                "invoiced_at": {"bsonType": "date"},
                # GST on the invoice, with the founder's details as they were then.
                "gst": {
                    "bsonType": "object",
                    "required": ["rate", "mode", "tax_type", "added", "gstin",
                                 "legal_name", "address"],
                    "properties": {
                        "rate": {"bsonType": ["double", "int", "long"], "minimum": 0},
                        "mode": {"enum": ["extra", "included"]},
                        "tax_type": {"enum": ["cgst_sgst", "igst"]},
                        "added": _RUPEES,  # on top of the total
                        "gstin": _TEXT,
                        "legal_name": _TEXT,
                        "address": _TEXT,
                        "sac": _TEXT,
                    },
                },
                "paid_out": _RUPEES,  # passed on to vendors
                "payouts": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "required": ["id", "vendor_id", "amount", "method", "date",
                                     "recorded_at"],
                        "properties": {
                            "id": _TEXT,
                            "vendor_id": {"bsonType": "objectId"},
                            "amount": _RUPEES,
                            "method": {"enum": ["upi", "cash", "bank", "card", "cheque"]},
                            "date": _DATE,
                            "reference": _TEXT,
                            "recorded_at": {"bsonType": "date"},
                            "voided_at": {"bsonType": "date"},
                            "emailed_at": {"bsonType": "date"},
                        },
                    },
                },
                "items": {
                    "bsonType": "array",
                    "minItems": 1,
                    "items": {
                        "bsonType": "object",
                        "required": ["vendor_id", "service_date", "price"],
                        "properties": {
                            "vendor_id": {"bsonType": "objectId"},
                            "service_date": _DATE,
                            "price": _RUPEES,  # with any extras
                            "rate": {"bsonType": ["double", "int", "long"]},  # commission %
                            "cut": _RUPEES,  # the commission on this item
                            "options": {  # the extras, as they were when booked
                                "bsonType": "array",
                                "items": {
                                    "bsonType": "object",
                                    "required": ["id", "name", "price"],
                                    "properties": {"id": _TEXT, "name": _TEXT,
                                                   "price": _RUPEES},
                                },
                            },
                            "package": {  # offers.py: as it was when booked
                                "bsonType": "object",
                                "required": ["id", "name", "price", "includes"],
                                "properties": {"id": _TEXT, "name": _TEXT, "price": _RUPEES,
                                               "includes": {"bsonType": "array",
                                                            "items": _TEXT}},
                            },
                            # From the vendor's own page, while the request waits.
                            "answer": {"enum": ["accepted", "declined"]},
                            "answered_at": {"bsonType": "date"},
                            "answer_note": _TEXT,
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
    # A note of each morning email sent, so none goes twice; kept two months.
    db.alerts_sent.create_index("at", expireAfterSeconds=60 * 86400)
    db.enquiries.create_index("updated_at")
    db.enquiries.create_index("phone_key", sparse=True)
    db.quotes.create_index("created_at")
    db.costs.create_index("month")
    # Housekeeping and repeat-request checks.
    db.bookings.create_index([("status", ASCENDING), ("expires_at", ASCENDING)])
    db.bookings.create_index("event_date")
    db.bookings.create_index("phone_key", sparse=True)
    db.bookings.create_index("invoice_seq", unique=True, sparse=True)
    db.bookings.create_index("review_key", sparse=True)
    db.vendors.create_index("portal_key", sparse=True)
    db.staff.create_index("username", unique=True)
    db.activity.create_index("at", expireAfterSeconds=365 * 86400)
    db.reviews.create_index([("booking_id", ASCENDING), ("vendor_id", ASCENDING)], unique=True)
    db.reviews.create_index([("vendor_id", ASCENDING), ("status", ASCENDING)])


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
