"""A vendor's own page: their bookings, what they have been paid, the dates they
cannot work, and photos of their work.

There is no password. The founder gives each vendor a private link holding a long
random key, and can replace it or turn it off. Only a fingerprint of the key is
kept. The page shows nothing about who the families are.

Dates a vendor blocks take effect at once. Photos they send, and changes to what
they offer (packages, extras, their words and links), wait until the founder has
looked at them, so nothing blurred, wrong or unsuitable reaches families.

A new request shows here too, for the vendor to accept or decline. Once every
vendor in a request has accepted, it is confirmed.
"""

import hashlib
import secrets
from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, jsonify, request, send_from_directory

import money
import offers
import work
from config import IST, ROOT, today
from forms import json_object, optional_text, parse_date
from security import client_key

WRONG_LINKS = 20  # an hour, from one address
LOOKS = 120
CHANGES = 60  # an hour, by one vendor
# What a vendor may change about themselves, after the founder agrees.
PROFILE_FIELDS = ("about", "drive_url", "portfolio_url", "price", "packages", "options")
MAX_NOTE = 200


def fingerprint(key):
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def new_key():
    return secrets.token_urlsafe(24)


def profile(vendor):
    """What families see of what they offer."""
    return {"price": vendor["price"], "about": vendor.get("about", ""),
            "drive_url": vendor.get("drive_url", ""),
            "portfolio_url": vendor.get("portfolio_url", ""),
            "packages": vendor.get("packages", []), "options": vendor.get("options", [])}


def proposed(vendor):
    """Their profile as it will be once the founder agrees, or None."""
    proposal = vendor.get("proposal")
    if not proposal:
        return None
    shown = profile(vendor)
    for field in proposal.get("unset", []):
        shown[field] = [] if field in ("packages", "options") else ""
    shown.update(proposal.get("set", {}))
    return {**shown, "sent_at": proposal["sent_at"].isoformat()}


def vendor_view(db, vendor):
    """Requests waiting for them, their confirmed and completed bookings, and any
    they were sent money for."""
    vendor_id = vendor["_id"]
    query = {"items.vendor_id": vendor_id,
             "$or": [{"status": {"$in": ["pending", "confirmed", "completed"]}},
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
            **({"package": offers.package_json(item["package"])} if item.get("package") else {}),
            **({"answer": item["answer"]} if item.get("answer") else {}),
            **({"confirm_by": booking["expires_at"].astimezone(IST).date().isoformat()}
               if booking["status"] == "pending" and "expires_at" in booking else {}),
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
    # Every date they are booked on, pending ones too: those cannot be blocked.
    taken = sorted({item["service_date"]
                    for booking in db.bookings.find({"active": True, "items.vendor_id": vendor_id},
                                                    {"items": 1})
                    for item in booking["items"]
                    if item["vendor_id"] == vendor_id and item["service_date"] >= today()})
    blocked = [row["blocked_date"] for row in db.vendor_blackouts.find(
        {"vendor_id": vendor_id, "blocked_date": {"$gte": today()}}).sort("blocked_date", 1)]
    return {"name": vendor["name"], "category": vendor["category"], "bookings": rows,
            "booked_dates": taken, "blocked_dates": blocked,
            "work_photos": work.urls(vendor.get("work_photos")),
            "waiting_photos": work.urls(vendor.get("waiting_photos")),
            "max_photos": work.MAX_WORK_PHOTOS,
            "profile": profile(vendor), "proposed": proposed(vendor)}


def register(app, db, limiter, site, block_dates, parse_blackout_dates, vendor_changes,
             confirm):
    """`vendor_changes` checks a change to a vendor as the admin page does;
    `confirm(booking_id)` confirms a booking and tells the family."""
    @app.get("/vendor")
    def vendor_page():
        return send_from_directory(ROOT / "static", "vendor.html")

    def the_vendor():
        """The vendor whose link this is, or a refusal."""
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
        if request.method != "GET" and not limiter.take(("vendor-changes", str(vendor["_id"])),
                                                        CHANGES, 3600):
            abort(429, "too many changes: please try again in an hour")
        return vendor

    def fresh(vendor):
        return jsonify(vendor_view(db, db.vendors.find_one({"_id": vendor["_id"]})))

    @app.get("/api/vendor/me")
    def vendor_me():
        return jsonify(vendor_view(db, the_vendor()))

    @app.post("/api/vendor/blackouts")
    def vendor_block_dates():
        vendor = the_vendor()
        block_dates(db, vendor, parse_blackout_dates(json_object().get("dates")))
        return fresh(vendor)

    @app.delete("/api/vendor/blackouts/<day>")
    def vendor_unblock_date(day):
        vendor = the_vendor()
        blackout = {"vendor_id": vendor["_id"], "blocked_date": parse_date(day, "date")}
        if db.vendor_blackouts.delete_one(blackout).deleted_count == 0:
            abort(404, f"{day} is not blocked")
        return fresh(vendor)

    @app.post("/api/vendor/bookings/<booking_id>/answer")
    def vendor_answer(booking_id):
        """Accept or decline a request. Once all its vendors accept, it is confirmed."""
        vendor = the_vendor()
        data = json_object()
        answer = data.get("answer")
        if answer not in ("accepted", "declined"):
            abort(400, "answer must be accepted or declined")
        note = optional_text(data, "note", MAX_NOTE)
        said = {"items.$[mine].answer": answer,
                "items.$[mine].answered_at": datetime.now(timezone.utc)}
        update = {"$set": {**said, **({"items.$[mine].answer_note": note} if note else {})}}
        if not note:
            update["$unset"] = {"items.$[mine].answer_note": ""}
        found = db.bookings.update_one(
            {"_id": booking_id, "status": "pending", "items.vendor_id": vendor["_id"]}, update,
            array_filters=[{"mine.vendor_id": vendor["_id"]}]).matched_count
        if not found:
            abort(400, "this request is no longer waiting for an answer")
        booking = db.bookings.find_one({"_id": booking_id})
        if answer == "accepted" and all(i.get("answer") == "accepted" for i in booking["items"]):
            try:
                confirm(booking_id)
            except Exception as error:  # a date clash: the founder sorts it out
                app.logger.warning("an accepted request was not confirmed: %s",
                                   getattr(error, "description", type(error).__name__))
        return fresh(vendor)

    @app.put("/api/vendor/profile")
    def vendor_propose():
        """Ask for changes to what families see. They wait for the founder."""
        vendor = the_vendor()
        data = json_object()
        wanted = {field: data[field] for field in PROFILE_FIELDS if field in data}
        if not wanted:
            abort(400, "give at least one of: " + ", ".join(PROFILE_FIELDS))
        # Each change is checked as if made now, and kept only where it differs.
        update = vendor_changes(wanted, vendor)
        changes = {k: v for k, v in update.get("$set", {}).items() if vendor.get(k) != v}
        removed = [k for k in update.get("$unset", {}) if k in vendor]
        if not changes and not removed:
            db.vendors.update_one({"_id": vendor["_id"]}, {"$unset": {"proposal": ""}})
            return fresh(vendor)
        db.vendors.update_one({"_id": vendor["_id"]}, {"$set": {"proposal": {
            "set": changes, "unset": removed, "sent_at": datetime.now(timezone.utc)}}})
        return fresh(vendor)

    @app.delete("/api/vendor/profile")
    def vendor_withdraw():
        vendor = the_vendor()
        db.vendors.update_one({"_id": vendor["_id"]}, {"$unset": {"proposal": ""}})
        return fresh(vendor)

    @app.post("/api/vendor/photos")
    def vendor_send_photo():
        request.max_content_length = work.MAX_WORK_PHOTO_BYTES * 4 // 3 + 4096
        vendor = the_vendor()
        data = json_object()
        if data.get("photo_rights") is not True:
            abort(400, "photo_rights is required: confirm the photo is your own work "
                       "and the people in it agreed")
        raw = work.read_photo(data.get("data"))
        if len(vendor.get("waiting_photos") or []) >= work.MAX_WORK_PHOTOS:
            abort(400, f"{work.MAX_WORK_PHOTOS} photos are already waiting for us to look at")
        [name] = work.store(db, [raw], vendor_id=vendor["_id"])
        saved = db.vendors.update_one(
            {"_id": vendor["_id"], f"waiting_photos.{work.MAX_WORK_PHOTOS - 1}": {"$exists": False}},
            {"$push": {"waiting_photos": name}}).matched_count
        if not saved:
            work.forget(db, [name])
            abort(400, f"{work.MAX_WORK_PHOTOS} photos are already waiting for us to look at")
        return fresh(vendor), 201

    @app.delete("/api/vendor/photos/<name>")
    def vendor_remove_photo(name):
        """One waiting for us, or one families see."""
        vendor = the_vendor()
        for field in ("waiting_photos", "work_photos"):
            if name in (vendor.get(field) or []):
                db.vendors.update_one({"_id": vendor["_id"]}, {"$pull": {field: name}})
                work.forget(db, [name])
                return fresh(vendor)
        abort(404, "photo not found")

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

    @app.post("/api/admin/vendors/<vendor_id>/proposal")
    def admin_accept_proposal(vendor_id):
        """Families see the vendor's changes from now on."""
        vendor = vendor_or_404(vendor_id)
        proposal = vendor.get("proposal")
        if not proposal:
            abort(404, "nothing is waiting")
        # Checked again against the vendor as they are now.
        asked = {**proposal.get("set", {}), **{field: None for field in proposal.get("unset", [])}}
        update = vendor_changes(asked, vendor)
        update.setdefault("$unset", {})["proposal"] = ""
        db.vendors.update_one({"_id": vendor["_id"], "proposal.sent_at": proposal["sent_at"]},
                              update)
        return jsonify(ok=True)

    @app.delete("/api/admin/vendors/<vendor_id>/proposal")
    def admin_turn_down_proposal(vendor_id):
        vendor = vendor_or_404(vendor_id)
        if not vendor.get("proposal"):
            abort(404, "nothing is waiting")
        db.vendors.update_one({"_id": vendor["_id"]}, {"$unset": {"proposal": ""}})
        return jsonify(ok=True)

    def waiting(vendor, name):
        if name not in (vendor.get("waiting_photos") or []):
            abort(404, "photo not found")

    @app.post("/api/admin/vendors/<vendor_id>/waiting-photos/<name>")
    def admin_approve_photo(vendor_id, name):
        """Families see it from now on."""
        vendor = vendor_or_404(vendor_id)
        waiting(vendor, name)
        moved = db.vendors.update_one(
            {"_id": vendor["_id"], "waiting_photos": name,
             f"work_photos.{work.MAX_WORK_PHOTOS - 1}": {"$exists": False}},
            {"$pull": {"waiting_photos": name}, "$push": {"work_photos": name}}).matched_count
        if not moved:
            abort(400, f"{vendor['name']} already shows {work.MAX_WORK_PHOTOS} photos: "
                       "remove one first")
        return jsonify(vendor_photos(db.vendors.find_one({"_id": vendor["_id"]})))

    @app.delete("/api/admin/vendors/<vendor_id>/waiting-photos/<name>")
    def admin_turn_down_photo(vendor_id, name):
        vendor = vendor_or_404(vendor_id)
        waiting(vendor, name)
        db.vendors.update_one({"_id": vendor["_id"]}, {"$pull": {"waiting_photos": name}})
        work.forget(db, [name])
        return jsonify(vendor_photos(db.vendors.find_one({"_id": vendor["_id"]})))


def vendor_photos(vendor):
    return {"work_photos": work.urls(vendor.get("work_photos")),
            "waiting_photos": work.urls(vendor.get("waiting_photos"))}
