"""Enquiries: families who called or messaged but have not booked yet.

Each has a stage (new, quoted, booked, lost), a date to call back and where the
family heard of us, so the reports can show which channels bring bookings. One
that was booked names its booking. Whoever notes an enquiry looks after it until
it is handed on. An enquiry not touched for a year is deleted.

A family who fills in the booking form on the site, agrees to the privacy
notice and then stops is noted here too, to be called back the next day. If
they book after all, that enquiry is marked booked.
"""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import abort, g, jsonify, request

from config import today
from forms import check_phone, json_object, optional_text, parse_date, required_text
from security import client_key

STAGES = ("new", "quoted", "booked", "lost")
SOURCES = {
    "instagram": "Instagram", "facebook": "Facebook", "google": "Google",
    "referral": "Referral", "website": "Our website", "whatsapp": "WhatsApp",
    "walk_in": "Walk-in", "vendor": "A vendor", "other": "Other",
}
KEEP_DAYS = 365
MAX_NOTES = 50
SHOWN = 500
OPEN = ("new", "quoted")
STARTED_PER_HOUR = 5


def drop_old(db):
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    return db.enquiries.delete_many({"updated_at": {"$lt": cutoff}}).deleted_count


def digits(phone):
    """The last ten digits, to match the same number typed two ways."""
    return "".join(c for c in phone if c.isdigit())[-10:]


def enquiry_json(row):
    return {
        "id": str(row["_id"]), "name": row["name"], "phone": row["phone"],
        "stage": row["stage"], "source": row["source"],
        "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat(),
        **{k: row[k] for k in ("city", "wedding_date", "budget", "follow_up", "booking_id",
                               "assigned_to", "lost_reason", "details") if row.get(k)},
        "notes": [{"by": n["by"], "at": n["at"].isoformat(), "text": n["text"]}
                  for n in row.get("notes", [])],
    }


def by_source(db, rows, sees_money):
    """For each channel: how many asked, how many booked, and what those earned."""
    booked_ids = [r["booking_id"] for r in rows if r.get("booking_id")]
    earned = {b["_id"]: b for b in db.bookings.find(
        {"_id": {"$in": booked_ids}}, {"commission": 1, "status": 1})}
    out = {}
    for row in rows:
        entry = out.setdefault(row["source"], {"source": row["source"],
                                               "name": SOURCES[row["source"]], "enquiries": 0,
                                               "booked": 0, "lost": 0, "open": 0,
                                               "commission": 0})
        entry["enquiries"] += 1
        if row["stage"] == "booked":
            entry["booked"] += 1
            booking = earned.get(row.get("booking_id"))
            if booking and booking["status"] in ("confirmed", "completed"):
                entry["commission"] += booking["commission"]
        elif row["stage"] == "lost":
            entry["lost"] += 1
        else:
            entry["open"] += 1
    rows_out = sorted(out.values(), key=lambda e: (-e["booked"], -e["enquiries"]))
    for entry in rows_out:
        decided = entry["booked"] + entry["lost"]
        entry["rate"] = round(100 * entry["booked"] / decided) if decided else None
        if not sees_money:
            del entry["commission"]
    return rows_out


def build(data, existing=None):
    """The fields of a new or changed enquiry. Only those given are checked."""
    out, unset = {}, {}
    creating = existing is None
    if creating or "name" in data:
        out["name"] = required_text(data, "name", 80)
    if creating or "phone" in data:
        out["phone"] = check_phone(required_text(data, "phone", 20), "phone")
        out["phone_key"] = digits(out["phone"])
    if creating or "source" in data:
        source = data.get("source")
        if source not in SOURCES:
            abort(400, "source must be one of: " + ", ".join(SOURCES))
        out["source"] = source
    if "stage" in data or creating:
        stage = data.get("stage", "new")
        if stage not in STAGES:
            abort(400, "stage must be one of: " + ", ".join(STAGES))
        out["stage"] = stage
    for field, longest in (("city", 60), ("details", 500), ("lost_reason", 200)):
        if field in data:
            value = optional_text(data, field, longest)
            if value:
                out[field] = value
            elif not creating:
                unset[field] = ""
    for field in ("wedding_date", "follow_up"):
        if field in data:
            value = data[field]
            if value in (None, ""):
                if not creating:
                    unset[field] = ""
            else:
                out[field] = parse_date(str(value), field)
    if "budget" in data:
        budget = data["budget"]
        if budget in (None, ""):
            if not creating:
                unset["budget"] = ""
        elif type(budget) is not int or not 0 < budget <= 10**10:
            abort(400, "budget must be a whole number of rupees above 0")
        else:
            out["budget"] = budget
    if "booking_id" in data:
        value = optional_text(data, "booking_id", 40)
        if value:
            out["booking_id"] = value
        elif not creating:
            unset["booking_id"] = ""
    stage = out.get("stage") or (existing or {}).get("stage")
    if stage == "lost" and not (out.get("lost_reason") or (
            existing or {}).get("lost_reason") and "lost_reason" not in unset):
        abort(400, "lost_reason is required: say why the family did not book")
    if stage == "booked" and not (out.get("booking_id") or (
            existing or {}).get("booking_id") and "booking_id" not in unset):
        abort(400, "booking_id is required: give the booking this enquiry became")
    # A booked or lost enquiry has nobody to call back.
    if stage in ("booked", "lost"):
        out.pop("follow_up", None)
        if (existing or {}).get("follow_up"):
            unset["follow_up"] = ""
    return out, unset


def register(app, db):
    def team_ids():
        return {"owner", *(str(s["_id"]) for s in db.staff.find({"active": True}, {"_id": 1}))}

    def listing(code=200):
        rows = list(db.enquiries.find().sort("updated_at", -1).limit(SHOWN))
        sees = g.get("role", "owner") != "bookings"
        return jsonify(enquiries=[enquiry_json(r) for r in rows],
                       by_source=by_source(db, list(db.enquiries.find(
                           {}, {"source": 1, "stage": 1, "booking_id": 1})), sees),
                       sources=SOURCES, stages=list(STAGES)), code

    def enquiry_or_404(enquiry_id):
        found = db.enquiries.find_one({"_id": ObjectId(enquiry_id)}) \
            if ObjectId.is_valid(enquiry_id) else None
        if found is None:
            abort(404, "enquiry not found")
        return found

    def check_booking(changes):
        if changes.get("booking_id") and not db.bookings.find_one(
                {"_id": changes["booking_id"]}, {"_id": 1}):
            abort(400, "booking_id was not found")

    def check_assigned(data, changes, unset):
        if "assigned_to" not in data:
            return
        to = data["assigned_to"]
        if to in (None, ""):
            unset["assigned_to"] = ""
        elif to in team_ids():
            changes["assigned_to"] = to
        else:
            abort(400, "assigned_to must be someone on the team")

    @app.get("/api/admin/enquiries")
    def admin_enquiries():
        return listing()

    @app.post("/api/admin/enquiries")
    def admin_add_enquiry():
        data = json_object()
        if data.get("consent") is not True:
            abort(400, "consent is required: ask the family before saving their details")
        row, _ = build(data)
        check_booking(row)
        unset = {}
        row["assigned_to"] = g.get("me", "owner")
        check_assigned(data, row, unset)
        if unset:
            row.pop("assigned_to", None)
        now = datetime.now(timezone.utc)
        row.update(created_at=now, updated_at=now, notes=[])
        db.enquiries.insert_one(row)
        return listing(201)

    @app.patch("/api/admin/enquiries/<enquiry_id>")
    def admin_change_enquiry(enquiry_id):
        found = enquiry_or_404(enquiry_id)
        data = json_object()
        changes, unset = build(data, found)
        check_booking(changes)
        check_assigned(data, changes, unset)
        if not changes and not unset:
            abort(400, "nothing to change")
        changes["updated_at"] = datetime.now(timezone.utc)
        db.enquiries.update_one({"_id": found["_id"]},
                                {"$set": changes, **({"$unset": unset} if unset else {})})
        g.activity_ref = str(found["_id"])
        return listing()

    @app.post("/api/admin/enquiries/<enquiry_id>/notes")
    def admin_enquiry_note(enquiry_id):
        found = enquiry_or_404(enquiry_id)
        if len(found.get("notes", [])) >= MAX_NOTES:
            abort(400, f"an enquiry can have at most {MAX_NOTES} notes")
        text = required_text(json_object(), "text", 500)
        note = {"by": g.get("who") or "Owner", "at": datetime.now(timezone.utc), "text": text}
        db.enquiries.update_one({"_id": found["_id"]}, {
            "$push": {"notes": note}, "$set": {"updated_at": note["at"]}})
        return listing(201)

    @app.delete("/api/admin/enquiries/<enquiry_id>")
    def admin_delete_enquiry(enquiry_id):
        found = enquiry_or_404(enquiry_id)
        db.enquiries.delete_one({"_id": found["_id"]})
        return listing()


def tomorrow():
    return (datetime.fromisoformat(today()) + timedelta(days=1)).date().isoformat()


def booked_from_checkout(db, booking):
    """A family noted when they stopped at the booking form has now booked."""
    db.enquiries.update_many(
        {"phone_key": booking["phone_key"], "checkout": True, "stage": {"$in": list(OPEN)}},
        {"$set": {"stage": "booked", "booking_id": booking["_id"],
                  "updated_at": datetime.now(timezone.utc)},
         "$unset": {"follow_up": ""}})


def register_checkout(app, db, limiter):
    @app.post("/api/checkout/started")
    def checkout_started():
        """The family agreed to the notice on the booking form, but has not sent it yet."""
        if not request.is_json:
            abort(415, "send JSON")
        data = json_object()
        if data.get("website") not in (None, ""):
            return jsonify(ok=True)  # a form filler: nothing is kept
        if data.get("consent") is not True:
            abort(400, "consent is required: please agree to the privacy notice")
        if not limiter.take(("started", client_key()), STARTED_PER_HOUR, 3600):
            return jsonify(ok=True)
        name = required_text(data, "customer_name", 80)
        phone = check_phone(required_text(data, "customer_phone", 20), "customer_phone")
        key = digits(phone)
        # Already booked, or already being called: nothing new to note.
        if db.bookings.find_one({"phone_key": key, "status": {"$in": ["pending", "confirmed"]}},
                                {"_id": 1})                 or db.enquiries.find_one({"phone_key": key, "stage": {"$in": list(OPEN)}},
                                         {"_id": 1}):
            return jsonify(ok=True)
        services = data.get("services")
        wanted = ", ".join(s for s in services if isinstance(s, str))[:200]             if isinstance(services, list) else ""
        now = datetime.now(timezone.utc)
        row = {"name": name, "phone": phone, "phone_key": key, "stage": "new",
               "source": "website", "checkout": True, "follow_up": tomorrow(),
               "details": "Started a booking on the website and stopped"
                          + (f": {wanted}" if wanted else ""),
               "created_at": now, "updated_at": now, "notes": []}
        city = optional_text(data, "city", 60)
        if city:
            row["city"] = city
        day = data.get("event_date")
        if isinstance(day, str) and day:
            try:
                row["wedding_date"] = parse_date(day, "event_date")
            except Exception:  # a half-typed date is not worth stopping for
                pass
        db.enquiries.insert_one(row)
        return jsonify(ok=True)
