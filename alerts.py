"""The morning email to the team: what needs doing today.

The owner gets the whole business, at the address written in Settings. A staff
member with an email address gets their own: a manager sees what the owner sees,
and someone who takes bookings sees only the bookings given to them. Each person
gets it at most once a day, and only when there is something in it.

It goes with the daily cron that sends the family reminders, or by hand from the
admin page.
"""

from datetime import datetime, timedelta, timezone

from flask import g, jsonify, render_template
from pymongo.errors import DuplicateKeyError

import checks
import money
import site_settings
from config import IST, today
from invoices import rupees
from mailer import printable_name

LAPSING_DAYS = 2  # a request that lapses within this many days is called out
SHOWN = 8  # lines under each heading; the rest are counted


def family(booking):
    return printable_name(booking.get("customer_name") or "A family")


def line(booking, words):
    return f"{family(booking)} ({booking['_id']}): {words}"


def booking_sections(bookings, day):
    """What one person's bookings need today, as [(heading, [line])]."""
    now = datetime.now(timezone.utc)
    waiting, lapsing, declined, calls, overdue = [], [], [], [], []
    for booking in bookings:
        if booking.get("erased_at"):
            continue
        status = booking["status"]
        if status == "pending":
            answered = sum(1 for i in booking["items"] if i.get("answer") == "accepted")
            waiting.append(line(booking, f"wedding on {booking['event_date']}, "
                                         f"{answered} of {len(booking['items'])} vendors accepted"))
            ends = booking.get("expires_at")
            if ends is not None:
                if ends.tzinfo is None:
                    ends = ends.replace(tzinfo=timezone.utc)
                if ends <= now + timedelta(days=LAPSING_DAYS):
                    lapsing.append(line(booking, "lapses on "
                                        + ends.astimezone(IST).date().isoformat()))
            for item in booking["items"]:
                if item.get("answer") == "declined":
                    note = f": {item['answer_note']}" if item.get("answer_note") else ""
                    declined.append(line(booking, f"a vendor for {item['service_date']} "
                                                  f"declined{note}"))
        if status in ("pending", "confirmed") and booking.get("follow_up") \
                and booking["follow_up"] <= day:
            calls.append(line(booking, "call back" + (
                "" if booking["follow_up"] == day else f", since {booking['follow_up']}")))
        if status in ("pending", "confirmed", "completed"):
            for part in money.schedule_json(booking):
                if part["due"] and part["due_date"] < day:
                    overdue.append(line(booking, f"{part['label']}, {rupees(part['due'])} "
                                                 f"due since {part['due_date']}"))
    return [("Requests waiting for vendors", waiting),
            ("Lapsing soon", lapsing),
            ("Vendors who declined", declined),
            ("Calls for today", calls),
            ("Payments overdue", overdue)]


def business_sections(db, day):
    """What only a manager or the owner looks after."""
    changes = [f"{v['name']} sent changes to what they offer"
               for v in db.vendors.find({"proposal": {"$exists": True}}, {"name": 1})]
    photos = [f"{v['name']}: {len(v['waiting_photos'])} photos to look at"
              for v in db.vendors.find({"waiting_photos.0": {"$exists": True}},
                                       {"name": 1, "waiting_photos": 1})]
    applications = db.vendor_applications.count_documents({})
    payouts = []
    names = {v["_id"]: v["name"] for v in db.vendors.find({}, {"name": 1})}
    for booking in db.bookings.find({"status": {"$in": ["confirmed", "completed"]}}):
        shares = money.vendor_shares(booking)
        for item in booking["items"]:
            if item["service_date"] > day:
                continue
            due = shares[item["vendor_id"]] - money.paid_to(booking, item["vendor_id"])
            if due > 0:
                payouts.append(f"{names.get(item['vendor_id'], 'A vendor')}: {rupees(due)} "
                               f"for {item['service_date']} ({booking['_id']})")
    return [("Vendor changes to check", changes),
            ("Photos to check", photos),
            ("Vendor applications", [f"{applications} waiting"] if applications else []),
            ("Vendors to pay", payouts),
            ("Vendor documents running out", checks.running_out(db, day))]


def enquiry_calls(db, day, role, me):
    """Families who asked but have not booked, due a call today or earlier."""
    query = {"stage": {"$in": ["new", "quoted"]}, "follow_up": {"$lte": day}}
    if role == "bookings":
        query["assigned_to"] = me
    return [f"{printable_name(e['name'])}: {e['stage']}, "
            + ("call today" if e["follow_up"] == day else f"call since {e['follow_up']}")
            for e in db.enquiries.find(query).sort("follow_up", 1)]


def compose(db, day, role, me):
    """The sections for one person, only those with something in them."""
    query = {"status": {"$in": ["pending", "confirmed", "completed"]}}
    if role == "bookings":
        query["assigned_to"] = me
    sections = booking_sections(db.bookings.find(query), day)
    sections.insert(4, ("Enquiries to call back", enquiry_calls(db, day, role, me)))
    if role != "bookings":
        sections += business_sections(db, day)
    return [{"heading": heading, "lines": lines[:SHOWN],
             "more": max(len(lines) - SHOWN, 0), "count": len(lines)}
            for heading, lines in sections if lines]


def people(db):
    """Everyone who gets the email: (who, name, role, address)."""
    out = []
    owner = site_settings.get(db).get("alerts_email")
    if owner:
        out.append(("owner", "Owner", "owner", owner))
    for member in db.staff.find({"active": True, "email": {"$exists": True}}):
        out.append((str(member["_id"]), member["name"], member["role"], member["email"]))
    return out


def message(business, name, day, sections):
    context = {"business": business, "name": printable_name(name), "day": day,
               "sections": sections}
    total = sum(s["count"] for s in sections)
    subject = f"{business['name']}: {total} {'thing' if total == 1 else 'things'} to do today"
    return (subject, render_template("alerts.txt", **context),
            render_template("alerts.html", **context))


def run(db, day, send_email, business, log):
    """Send today's email to everyone who has not had it. Counts what happened."""
    counts = {"sent": 0, "nothing": 0, "already": 0, "failed": 0}
    for who, name, role, address in people(db):
        sections = compose(db, day, role, who)
        if not sections:
            counts["nothing"] += 1
            continue
        mark = {"_id": f"{day}:{who}", "at": datetime.now(timezone.utc)}
        try:
            db.alerts_sent.insert_one(mark)
        except DuplicateKeyError:
            counts["already"] += 1
            continue
        if send_email(address, message(business, name, day, sections), "a morning email"):
            counts["sent"] += 1
        else:
            db.alerts_sent.delete_one({"_id": mark["_id"]})
            counts["failed"] += 1
            log("the morning email was not sent to one of the team")
    return counts


def register(app, db, send_email, business):
    def go():
        if send_email is None:
            return {"sent": 0, "nothing": 0, "already": 0, "failed": 0, "off": True}
        return run(db, today(), send_email, business, app.logger.error)

    @app.get("/api/admin/alerts")
    def admin_alerts():
        """What the morning email holds for whoever is asking, and who gets one."""
        role = g.get("role", "owner")
        me = g.get("me", "owner")
        return jsonify(email=send_email is not None,
                       sections=compose(db, today(), role, me),
                       people=[{"name": name, "role": role} for _, name, role, _ in people(db)],
                       sent_today=db.alerts_sent.count_documents(
                           {"_id": {"$regex": f"^{today()}:"}}))

    @app.post("/api/admin/alerts/run")
    def admin_run_alerts():
        return jsonify(go())

    return go if send_email else None

