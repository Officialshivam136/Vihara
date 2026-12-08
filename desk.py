"""Disputes and support: complaints between families and vendors, and questions.

The founder or a staff member notes each one when it arrives by phone, WhatsApp
or email, gives it to someone on the team, adds notes as it moves and closes it
with what was decided. A closed ticket is deleted a year later.
"""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import abort, g, jsonify, request

from forms import check_email, check_phone, json_object, optional_text, required_text
from security import client_key

KINDS = {
    "vendor_complaint": "A family's complaint about a vendor",
    "customer_complaint": "A vendor's complaint about a family",
    "support": "A question or request for help",
}
ISSUES = ("no_show", "cancellation", "quality", "payment", "behaviour", "other")
STATUSES = ("open", "working", "closed")
KEEP_DAYS = 365
SHOWN = 300
MAX_NOTES = 50
CONTACTS_PER_HOUR = 5  # from one internet address


def drop_old(db):
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    return db.tickets.delete_many({"closed_at": {"$lt": cutoff}}).deleted_count


def ticket_json(row, vendors):
    return {
        "id": str(row["_id"]), "kind": row["kind"], "from": row["from"], "name": row["name"],
        "phone": row["phone"], "subject": row["subject"], "status": row["status"],
        "created_at": row["created_at"].isoformat(),
        **{k: row[k] for k in ("issue", "details", "booking_id", "assigned_to", "resolution",
                               "email", "source") if row.get(k)},
        **({"vendor_id": str(row["vendor_id"]),
            "vendor_name": vendors.get(row["vendor_id"], {}).get("name", "Deleted vendor")}
           if row.get("vendor_id") else {}),
        **({"closed_at": row["closed_at"].isoformat()} if row.get("closed_at") else {}),
        "notes": [{"by": n["by"], "at": n["at"].isoformat(), "text": n["text"]}
                  for n in row.get("notes", [])],
    }


def register(app, db):
    def team_names():
        return ["Owner", *[s["name"] for s in db.staff.find({"active": True}).sort("name", 1)]]

    def listing():
        rows = list(db.tickets.find().sort([("status", -1), ("created_at", -1)]).limit(SHOWN))
        ids = {r["vendor_id"] for r in rows if r.get("vendor_id")}
        vendors = {v["_id"]: v for v in db.vendors.find({"_id": {"$in": list(ids)}}, {"name": 1})}
        # open, working, closed
        rows.sort(key=lambda r: STATUSES.index(r["status"]))
        return jsonify(tickets=[ticket_json(r, vendors) for r in rows], team=team_names())

    def ticket_or_404(ticket_id):
        found = db.tickets.find_one({"_id": ObjectId(ticket_id)}) \
            if ObjectId.is_valid(ticket_id) else None
        if found is None:
            abort(404, "ticket not found")
        return found

    @app.get("/api/admin/tickets")
    def admin_tickets():
        return listing()

    @app.post("/api/admin/tickets")
    def admin_add_ticket():
        data = json_object()
        kind = data.get("kind")
        if kind not in KINDS:
            abort(400, "kind must be one of: " + ", ".join(KINDS))
        row = {
            "kind": kind,
            "from": "vendor" if kind == "customer_complaint" else data.get("from", "family"),
            "name": required_text(data, "name"),
            "phone": check_phone(required_text(data, "phone", 20), "phone"),
            "subject": required_text(data, "subject", 120),
            "status": "open",
            "created_at": datetime.now(timezone.utc),
            "notes": [],
        }
        if row["from"] not in ("family", "vendor"):
            abort(400, "from must be family or vendor")
        if kind != "support":
            issue = data.get("issue")
            if issue not in ISSUES:
                abort(400, "issue must be one of: " + ", ".join(ISSUES))
            row["issue"] = issue
        details = optional_text(data, "details", 1000)
        if details:
            row["details"] = details
        booking_id = optional_text(data, "booking_id", 40)
        if booking_id:
            if not db.bookings.find_one({"_id": booking_id}, {"_id": 1}):
                abort(400, "booking_id was not found")
            row["booking_id"] = booking_id
        vendor_id = data.get("vendor_id") or ""
        if vendor_id:
            if not (isinstance(vendor_id, str) and ObjectId.is_valid(vendor_id)
                    and db.vendors.find_one({"_id": ObjectId(vendor_id)}, {"_id": 1})):
                abort(400, "vendor_id was not found")
            row["vendor_id"] = ObjectId(vendor_id)
        elif kind != "support":
            abort(400, "vendor_id is required: choose the vendor it is about")
        assigned = optional_text(data, "assigned_to", 60)
        if assigned:
            if assigned not in team_names():
                abort(400, "assigned_to must be someone on the team")
            row["assigned_to"] = assigned
        db.tickets.insert_one(row)
        return listing(), 201

    @app.patch("/api/admin/tickets/<ticket_id>")
    def admin_change_ticket(ticket_id):
        ticket = ticket_or_404(ticket_id)
        data = json_object()
        changes, unset = {}, {}
        if "assigned_to" in data:
            assigned = optional_text(data, "assigned_to", 60)
            if assigned and assigned not in team_names():
                abort(400, "assigned_to must be someone on the team")
            if assigned:
                changes["assigned_to"] = assigned
            else:
                unset["assigned_to"] = ""
        if "status" in data:
            status = data["status"]
            if status not in STATUSES:
                abort(400, "status must be open, working or closed")
            changes["status"] = status
            if status == "closed":
                resolution = required_text(data, "resolution", 500)
                changes.update(resolution=resolution, closed_at=datetime.now(timezone.utc))
            elif ticket["status"] == "closed":
                unset.update(resolution="", closed_at="")
        if not changes and not unset:
            abort(400, "nothing to change")
        db.tickets.update_one({"_id": ticket["_id"]},
                              {**({"$set": changes} if changes else {}),
                               **({"$unset": unset} if unset else {})})
        return listing()

    @app.post("/api/admin/tickets/<ticket_id>/notes")
    def admin_ticket_note(ticket_id):
        ticket = ticket_or_404(ticket_id)
        if len(ticket.get("notes", [])) >= MAX_NOTES:
            abort(400, f"a ticket can have at most {MAX_NOTES} notes")
        text = required_text(json_object(), "text", 500)
        note = {"by": g.get("who") or "Owner", "at": datetime.now(timezone.utc), "text": text}
        db.tickets.update_one({"_id": ticket["_id"]}, {"$push": {"notes": note}})
        return listing(), 201


def register_contact(app, db, limiter):
    """The contact form on the site: each message opens a support ticket."""
    @app.post("/api/contact")
    def contact_us():
        # Plain forms from other websites are refused, as for bookings.
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        data = json_object()
        if not limiter.take(("contact", client_key()), CONTACTS_PER_HOUR, 3600):
            abort(429, "too many messages: please try again in an hour, or phone us")
        # A field people never see: only automated form fillers write in it.
        if data.get("website"):
            return jsonify(received=True), 201
        sender = data.get("from", "family")
        if sender not in ("family", "vendor"):
            abort(400, "from must be family or vendor")
        # Typed in a box with several lines: the first line names the ticket.
        raw = data.get("message")
        first = raw.strip().splitlines()[0] if isinstance(raw, str) and raw.strip() else ""
        message = optional_text(data, "message", 1000)
        if not message:
            abort(400, "message is required")
        row = {
            "kind": "support", "from": sender, "source": "website",
            "name": required_text(data, "name", 80),
            "phone": check_phone(required_text(data, "phone", 20), "phone"),
            "subject": optional_text(data, "subject", 120) or " ".join(first.split())[:120],
            "details": message,
            "status": "open", "created_at": datetime.now(timezone.utc), "notes": [],
        }
        if optional_text(data, "email", 254):
            row["email"] = check_email(data, "email")
        booking_id = optional_text(data, "booking_id", 40)
        if booking_id:
            if not db.bookings.find_one({"_id": booking_id}, {"_id": 1}):
                abort(400, "booking_id was not found: check it, or leave it empty")
            row["booking_id"] = booking_id
        db.tickets.insert_one(row)
        return jsonify(received=True), 201
