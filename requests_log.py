"""Families asking about their own details: to see them, correct them, withdraw
their agreement or have them erased (the privacy notice tells them how to ask).

The founder notes each request here when it arrives by phone or email, finds the
family's bookings by phone number, does what was asked and marks it done. A done
request is kept for a year as a record of the answer, then deleted.
"""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import abort, jsonify

from config import today
from forms import check_phone, json_object, optional_text, parse_date, required_text

KINDS = ("see", "correct", "withdraw", "erase")
KEEP_DAYS = 365  # after it is done
SHOWN = 300


def last_ten(phone):
    return "".join(c for c in phone if c.isdigit())[-10:]


def drop_old(db):
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    return db.privacy_requests.delete_many({"done_at": {"$lt": cutoff}}).deleted_count


def register(app, db):
    def bookings_of(phone):
        number = last_ten(phone)
        return [b["_id"] for b in db.bookings.find(
            {"erased_at": None}, {"customer_phone": 1}).sort("created_at", -1)
            if last_ten(b["customer_phone"]) == number]

    def listing():
        rows = list(db.privacy_requests.find().sort([("status", -1), ("received", -1)])
                    .limit(SHOWN))
        return jsonify(requests=[{
            "id": str(r["_id"]), "name": r["name"], "phone": r["phone"], "kind": r["kind"],
            "received": r["received"], "status": r["status"],
            **({"details": r["details"]} if r.get("details") else {}),
            **({"answer": r["answer"]} if r.get("answer") else {}),
            **({"done_on": r["done_at"].date().isoformat()} if r.get("done_at") else {}),
            "bookings": bookings_of(r["phone"]) if r["status"] == "open" else [],
        } for r in rows])

    @app.get("/api/admin/requests")
    def admin_requests():
        return listing()

    @app.post("/api/admin/requests")
    def admin_add_request():
        data = json_object()
        kind = data.get("kind")
        if kind not in KINDS:
            abort(400, "kind must be one of: " + ", ".join(KINDS))
        received = parse_date(data.get("received") or today(), "received")
        if received > today():
            abort(400, "received cannot be in the future")
        details = optional_text(data, "details", 500)
        db.privacy_requests.insert_one({
            "name": required_text(data, "name"),
            "phone": check_phone(required_text(data, "phone", 20), "phone"),
            "kind": kind, "received": received, "status": "open",
            **({"details": details} if details else {}),
            "created_at": datetime.now(timezone.utc),
        })
        return listing(), 201

    @app.patch("/api/admin/requests/<request_id>")
    def admin_answer_request(request_id):
        data = json_object()
        status = data.get("status")
        if status not in ("open", "done"):
            abort(400, "status must be open or done")
        answer = optional_text(data, "answer", 300)
        change = ({"$set": {"status": "done", "done_at": datetime.now(timezone.utc),
                            **({"answer": answer} if answer else {})}}
                  if status == "done" else
                  {"$set": {"status": "open"}, "$unset": {"done_at": "", "answer": ""}})
        found = ObjectId.is_valid(request_id) and db.privacy_requests.update_one(
            {"_id": ObjectId(request_id)}, change).matched_count
        if not found:
            abort(404, "request not found")
        return listing()
