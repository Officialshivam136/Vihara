"""A vendor's own page: their bookings and what they have been paid.

There is no password. The founder gives each vendor a private link holding a long
random key, and can replace it or turn it off. Only a fingerprint of the key is
kept. The page shows nothing about who the families are.
"""

import hashlib
import secrets

from bson import ObjectId
from flask import abort, jsonify, request, send_from_directory

import money
from config import ROOT
from security import client_key

WRONG_LINKS = 20  # an hour, from one address
LOOKS = 120


def fingerprint(key):
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def new_key():
    return secrets.token_urlsafe(24)


def vendor_view(db, vendor):
    """Their confirmed and completed bookings, and any they were sent money for."""
    vendor_id = vendor["_id"]
    query = {"items.vendor_id": vendor_id,
             "$or": [{"status": {"$in": ["confirmed", "completed"]}},
                     {"payouts.vendor_id": vendor_id}]}
    rows = []
    for booking in db.bookings.find(query):
        item = next(i for i in booking["items"] if i["vendor_id"] == vendor_id)
        share = money.vendor_shares(booking)[vendor_id]
        paid = money.paid_to(booking, vendor_id)
        working = booking["status"] in ("confirmed", "completed")
        rows.append({
            "booking_id": booking["_id"],
            "status": booking["status"],
            "date": item["service_date"],
            "city": booking["city"],
            **({"guests": booking["guests"]} if "guests" in booking else {}),
            "price": item["price"],
            "extras": [o["name"] for o in item.get("options", [])],
            "commission": item["price"] - share,
            "share": share,
            "paid": paid,
            "due": max(share - paid, 0) if working else 0,
            "payments": [
                {"date": p["date"], "method": p["method"], "amount": p["amount"],
                 **({"reference": p["reference"]} if p.get("reference") else {})}
                for p in booking.get("payouts", [])
                if p["vendor_id"] == vendor_id and "voided_at" not in p
            ],
        })
    rows.sort(key=lambda r: r["date"])
    return {"name": vendor["name"], "category": vendor["category"], "bookings": rows}


def register(app, db, limiter, site):
    @app.get("/vendor")
    def vendor_page():
        return send_from_directory(ROOT / "static", "vendor.html")

    @app.get("/api/vendor/me")
    def vendor_me():
        who = client_key()
        key = request.headers.get("X-Vendor-Key", "")
        if not key:
            abort(401, "open the private link we sent you")
        if not limiter.take(("vendor-looks", who), LOOKS, 3600):
            abort(429, "too many tries: please try again in an hour")
        if not limiter.take(("vendor-wrong", who), WRONG_LINKS, 3600):
            abort(429, "too many tries: please try again in an hour")
        vendor = db.vendors.find_one({"portal_key": fingerprint(key)})
        if vendor is None:
            abort(401, "this link no longer works: ask us for a new one")
        limiter.give_back(("vendor-wrong", who))
        return jsonify(vendor_view(db, vendor))

    def vendor_or_404(vendor_id):
        vendor = db.vendors.find_one({"_id": ObjectId(vendor_id)}) \
            if ObjectId.is_valid(vendor_id) else None
        if vendor is None:
            abort(404, "vendor not found")
        return vendor

    @app.post("/api/admin/vendors/<vendor_id>/link")
    def admin_make_link(vendor_id):
        """A new link. Any earlier one stops working."""
        vendor = vendor_or_404(vendor_id)
        key = new_key()
        db.vendors.update_one({"_id": vendor["_id"]},
                              {"$set": {"portal_key": fingerprint(key)}})
        # The key sits after "#", which browsers never send to a server's logs.
        return jsonify(url=f"{site}/vendor#{key}"), 201

    @app.delete("/api/admin/vendors/<vendor_id>/link")
    def admin_end_link(vendor_id):
        vendor = vendor_or_404(vendor_id)
        db.vendors.update_one({"_id": vendor["_id"]}, {"$unset": {"portal_key": ""}})
        return jsonify(ended=True)
