"""Reviews from families whose wedding is done.

Only someone given a booking's review link can write one, and the founder reads
it before families see it. Vendors know booking IDs, so the ID alone is not
enough: the link carries its own random key.
"""

from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, jsonify, request, send_from_directory
from pymongo.errors import DuplicateKeyError

from config import ROOT
from forms import json_object, optional_text
from portal import fingerprint, new_key
from security import client_key

MAX_COMMENT = 500
TRIES = 40  # an hour, from one address
SHOWN = 20
STATUSES = ("waiting", "shown", "hidden")


def public_reviews(db, vendor_id):
    query = {"vendor_id": vendor_id, "status": "shown"}
    stars = [r["stars"] for r in db.reviews.find(query, {"stars": 1})]
    latest = db.reviews.find(query).sort("created_at", -1).limit(SHOWN)
    return {
        "count": len(stars),
        **({"average": round(sum(stars) / len(stars), 1)} if stars else {}),
        # no names: only where and when the wedding was
        "reviews": [{"stars": r["stars"], "city": r["city"], "month": r["month"],
                     **({"comment": r["comment"]} if r.get("comment") else {})}
                    for r in latest],
    }


def register(app, db, limiter, site):
    def names_of(ids):
        return {v["_id"]: v for v in db.vendors.find({"_id": {"$in": list(ids)}})}

    @app.get("/review")
    def review_page():
        return send_from_directory(ROOT / "static", "review.html")

    def booking_for_link():
        who = client_key()
        key = request.headers.get("X-Review-Key", "")
        if not limiter.take(("review", who), TRIES, 3600):
            abort(429, "too many tries: please try again in an hour")
        booking = None
        if key:
            booking = db.bookings.find_one({"review_key": fingerprint(key)})
        if booking is None or booking["status"] != "completed":
            abort(401, "this link no longer works: ask us for a new one")
        return booking

    def to_review(booking):
        vendors = names_of(i["vendor_id"] for i in booking["items"])
        done = {r["vendor_id"] for r in db.reviews.find({"booking_id": booking["_id"]})}
        return jsonify(
            city=booking["city"],
            event_date=booking["event_date"],
            items=[{"vendor_id": str(i["vendor_id"]), "name": vendors[i["vendor_id"]]["name"],
                    "category": vendors[i["vendor_id"]]["category"],
                    "reviewed": i["vendor_id"] in done}
                   for i in booking["items"]],
        )

    @app.get("/api/review")
    def review_form():
        return to_review(booking_for_link())

    @app.post("/api/review")
    def save_reviews():
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        booking = booking_for_link()
        data = json_object()
        if data.get("consent") is not True:
            abort(400, "consent is required: please agree to your review being shown")
        given = data.get("reviews")
        if not isinstance(given, list) or not 1 <= len(given) <= len(booking["items"]):
            abort(400, "reviews must rate at least one vendor of your booking")
        ours = {str(i["vendor_id"]): i["vendor_id"] for i in booking["items"]}
        rows = []
        for review in given:
            vendor_id = review.get("vendor_id") if isinstance(review, dict) else None
            if not isinstance(vendor_id, str) or vendor_id not in ours:
                abort(400, "reviews can only rate vendors of your booking")
            stars = review.get("stars")
            if type(stars) is not int or not 1 <= stars <= 5:
                abort(400, "stars must be from 1 to 5")
            comment = optional_text(review, "comment", MAX_COMMENT)
            rows.append({"booking_id": booking["_id"], "vendor_id": ours[vendor_id],
                         "stars": stars, **({"comment": comment} if comment else {}),
                         "city": booking["city"], "month": booking["event_date"][:7],
                         "status": "waiting", "created_at": datetime.now(timezone.utc)})
        if len({r["vendor_id"] for r in rows}) != len(rows):
            abort(400, "reviews can rate each vendor once")
        for row in rows:
            try:
                db.reviews.insert_one(row)
            except DuplicateKeyError:
                abort(400, "you have already reviewed one of these vendors")
        return to_review(booking), 201

    @app.get("/api/vendors/<vendor_id>/reviews")
    def vendor_reviews(vendor_id):
        vendor = db.vendors.find_one({"_id": ObjectId(vendor_id), "hidden": {"$ne": True}}) \
            if ObjectId.is_valid(vendor_id) else None
        if vendor is None:
            abort(404, "vendor not found")
        return jsonify(public_reviews(db, vendor["_id"]))

    @app.post("/api/admin/bookings/<booking_id>/review-link")
    def admin_review_link(booking_id):
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        if booking["status"] != "completed":
            abort(400, "mark the booking completed first")
        if booking.get("erased_at"):
            abort(400, "the family's details have been erased")
        key = new_key()
        db.bookings.update_one({"_id": booking_id}, {"$set": {"review_key": fingerprint(key)}})
        return jsonify(url=f"{site}/review#{key}"), 201

    def admin_list():
        rows = list(db.reviews.find().sort("created_at", -1).limit(300))
        vendors = names_of(r["vendor_id"] for r in rows)
        return jsonify(reviews=[
            {"id": str(r["_id"]), "booking_id": r["booking_id"], "stars": r["stars"],
             "vendor_id": str(r["vendor_id"]),
             "vendor_name": vendors.get(r["vendor_id"], {}).get("name", "Deleted vendor"),
             "city": r["city"], "month": r["month"], "status": r["status"],
             **({"comment": r["comment"]} if r.get("comment") else {})}
            for r in rows])

    @app.get("/api/admin/reviews")
    def admin_reviews():
        return admin_list()

    @app.patch("/api/admin/reviews/<review_id>")
    def admin_decide_review(review_id):
        """Show it or hide it. The words and stars are never changed."""
        status = json_object().get("status")
        if status not in ("shown", "hidden"):
            abort(400, "status must be shown or hidden")
        found = ObjectId.is_valid(review_id) and db.reviews.update_one(
            {"_id": ObjectId(review_id)}, {"$set": {"status": status}}).matched_count
        if not found:
            abort(404, "review not found")
        return admin_list()
