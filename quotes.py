"""Quotes: vendors, packages and prices put together for a family who asked.

The team builds one from an enquiry, the same way as a booking taken on the
phone, and sends the family a private link. The family sees what is offered and
the total, and can accept it: that makes the booking, waiting for the vendors as
usual. A quote is only good until its date, and the team can withdraw it.
The link is random, like a booking ID, so nobody can guess another family's.
"""

import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import abort, g, jsonify, request
from pymongo.errors import DuplicateKeyError

import refunds
from config import today
from forms import check_email, json_object, optional_text
from office import check_haldi
from security import client_key

VALID_DAYS = 14
LONGEST_DAYS = 60
SHOWN = 200
ACCEPTS_PER_HOUR = 10
ASKED = ("customer_name", "customer_phone", "customer_email", "city", "event_date",
         "haldi_date", "guests")


def days_after(day, days):
    return (datetime.fromisoformat(day) + timedelta(days=days)).date().isoformat()


def status_of(row):
    if row["status"] == "open" and row["valid_until"] < today():
        return "expired"
    return row["status"]


def admin_json(row):
    return {"id": row["_id"], "name": row["request"]["customer_name"],
            "phone": row["request"]["customer_phone"], "city": row["request"]["city"],
            "event_date": row["request"]["event_date"], "total": row["total"],
            "lines": row["lines"], "valid_until": row["valid_until"], "status": status_of(row),
            "made_by": row["made_by"], "created_at": row["created_at"].isoformat(),
            **{k: row[k] for k in ("enquiry_id", "booking_id", "note") if row.get(k)}}


def family_json(row, refund_words):
    """What the family sees: no phone, no commission."""
    return {"name": row["request"]["customer_name"], "city": row["request"]["city"],
            "event_date": row["request"]["event_date"],
            **({"guests": row["request"]["guests"]} if row["request"].get("guests") else {}),
            "lines": row["lines"], "total": row["total"], "valid_until": row["valid_until"],
            "status": status_of(row), **({"note": row["note"]} if row.get("note") else {}),
            **({"booking_id": row["booking_id"]} if row.get("booking_id") else {}),
            "refund_words": refund_words}


def lines_of(booking, vendors, services):
    """One line per vendor, for the family to read."""
    out = []
    for item in booking["items"]:
        vendor = vendors[item["vendor_id"]]
        out.append({"vendor": vendor["name"],
                    "service": services.get(vendor["category"], vendor["category"]),
                    "date": item["service_date"], "price": item["price"],
                    **({"package": item["package"]["name"],
                        "includes": item["package"]["includes"]} if item.get("package") else {}),
                    **({"extras": [o["name"] for o in item["options"]]}
                       if item.get("options") else {})})
    return out


def register(app, db, rules, limiter, services, notify=lambda booking: None):
    def priced(asked):
        """The booking this quote would make, checked now: prices and free dates."""
        return rules.build_booking(db, {**asked, "consent": True}, rules.percent(), 10**6)

    def listing(code=200):
        rows = db.quotes.find().sort("created_at", -1).limit(SHOWN)
        return jsonify(quotes=[admin_json(r) for r in rows]), code

    def quote_or_404(key):
        found = db.quotes.find_one({"_id": key}) if isinstance(key, str) and len(key) < 60 else None
        if found is None:
            abort(404, "this quote was not found: ask us for a new link")
        return found

    @app.get("/api/admin/quotes")
    def admin_quotes():
        return listing()

    @app.post("/api/admin/quotes")
    def admin_add_quote():
        data = json_object()
        if data.get("consent") is not True:
            abort(400, "consent is required: ask the family before saving their details")
        asked = {k: data[k] for k in ASKED if data.get(k) not in (None, "")}
        items = data.get("items")
        if not isinstance(items, list):
            abort(400, "items must list at least one vendor")
        asked["items"] = [{k: i[k] for k in ("vendor_id", "package_id", "option_ids", "service_date")
                           if isinstance(i, dict) and i.get(k) not in (None, "", [])}
                          for i in items]
        booking = priced(asked)  # stops here if a vendor is taken, hidden or out of town
        if asked.get("customer_email"):
            asked["customer_email"] = check_email(asked, "customer_email")
        if asked.get("haldi_date"):
            asked["haldi_date"] = check_haldi(asked["haldi_date"], booking["event_date"])
        days = data.get("valid_days", VALID_DAYS)
        if type(days) is not int or not 1 <= days <= LONGEST_DAYS:
            abort(400, f"valid_days must be a whole number from 1 to {LONGEST_DAYS}")
        enquiry_id = data.get("enquiry_id") or None
        if enquiry_id is not None and not (isinstance(enquiry_id, str) and ObjectId.is_valid(
                enquiry_id) and db.enquiries.find_one({"_id": ObjectId(enquiry_id)}, {"_id": 1})):
            abort(400, "enquiry_id was not found")
        vendors = {v["_id"]: v for v in db.vendors.find(
            {"_id": {"$in": [i["vendor_id"] for i in booking["items"]]}}, {"name": 1, "category": 1})}
        row = {"_id": secrets.token_urlsafe(12), "request": asked, "total": booking["total"],
               "lines": lines_of(booking, vendors, services), "status": "open",
               "valid_until": min(days_after(today(), days), booking["event_date"]),
               "made_by": g.get("me", "owner"), "created_at": datetime.now(timezone.utc)}
        note = optional_text(data, "note", 300)
        if note:
            row["note"] = note
        if enquiry_id:
            row["enquiry_id"] = enquiry_id
            db.enquiries.update_one({"_id": ObjectId(enquiry_id), "stage": "new"}, {
                "$set": {"stage": "quoted", "updated_at": row["created_at"]}})
        db.quotes.insert_one(row)
        return jsonify(quote=admin_json(row), quotes=[admin_json(r) for r in db.quotes.find()
                       .sort("created_at", -1).limit(SHOWN)]), 201

    @app.delete("/api/admin/quotes/<key>")
    def admin_withdraw_quote(key):
        found = quote_or_404(key)
        if found["status"] != "open":
            abort(400, "only an open quote can be withdrawn")
        db.quotes.update_one({"_id": key, "status": "open"}, {"$set": {"status": "withdrawn"}})
        return listing()

    @app.get("/api/quotes/<key>")
    def family_quote(key):
        return jsonify(family_json(quote_or_404(key), refunds.words(refunds.rule(db))))

    @app.post("/api/quotes/<key>/accept")
    def family_accept_quote(key):
        if not request.is_json:
            abort(415, "send JSON")
        if not limiter.take(("quote", client_key()), ACCEPTS_PER_HOUR, 3600):
            abort(429, "too many tries: wait an hour and try again")
        found = quote_or_404(key)
        if json_object().get("consent") is not True:
            abort(400, "consent is required: please agree to the privacy notice")
        if status_of(found) == "expired":
            abort(400, "this quote has expired: ask us for a new one")
        if found["status"] != "open":
            abort(400, "this quote was already accepted or withdrawn")
        # Taken first, so a second click cannot make a second booking.
        if not db.quotes.update_one({"_id": key, "status": "open"},
                                    {"$set": {"status": "accepting"}}).modified_count:
            abort(400, "this quote was already accepted or withdrawn")
        try:
            booking = priced({**found["request"], "expected_total": found["total"]})
            booking.update(added_by_admin=True, assigned_to=found["made_by"], quote_id=key)
            for field in ("customer_email", "haldi_date"):
                if found["request"].get(field):
                    booking[field] = found["request"][field]
            try:
                db.bookings.insert_one(booking)
            except DuplicateKeyError:
                abort(400, "one of these vendors has just been booked: ask us for a new quote")
            if rules.blocked_item(db, booking["items"]):
                db.bookings.delete_one({"_id": booking["_id"]})
                abort(400, "a vendor is no longer free that day: ask us for a new quote")
        except Exception:
            db.quotes.update_one({"_id": key}, {"$set": {"status": "open"}})
            raise
        now = datetime.now(timezone.utc)
        db.quotes.update_one({"_id": key}, {"$set": {"status": "accepted",
                                                     "booking_id": booking["_id"],
                                                     "accepted_at": now}})
        if found.get("enquiry_id"):
            db.enquiries.update_one({"_id": ObjectId(found["enquiry_id"])}, {
                "$set": {"stage": "booked", "booking_id": booking["_id"], "updated_at": now},
                "$unset": {"follow_up": ""}})
        notify(booking)
        return jsonify(booking_id=booking["_id"]), 201
