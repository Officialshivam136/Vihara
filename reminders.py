"""Reminders to families, so nobody has to remember to call.

Each part of the payment plan gets one reminder, from two days before it is due
(or the day after, if a run was missed), and a confirmed wedding gets one a week
before. Nothing else is sent: families are not chased again and again. Each goes
once by email (when the family gave an address) and once on WhatsApp (when
WhatsApp is set up), and the booking keeps a record of what went.

Three days after a booking is marked completed, the family is asked once, by
email only, for a review, with their own review link. Not if the team already
made a link for them by hand.

The run is started once a day by Vercel's cron, which calls /api/cron/reminders
with CRON_SECRET, or by hand from the admin page.
"""

import hmac
import os
from datetime import date, datetime, time, timedelta, timezone

from flask import abort, jsonify, render_template, request

import money
import site_settings
import whatsapp as wa
from config import IST, today
from forms import days_after
from invoices import SERVICE_NAMES, nice_day, rupees
from mailer import printable_name
from portal import fingerprint, new_key

PAY_DAYS_BEFORE = 2
PAY_DAYS_AFTER = 1  # a missed run still catches up the next day
WEDDING_DAYS_BEFORE = 7
REVIEW_DAYS_AFTER = 3  # after the booking is marked completed
REVIEW_DAYS_LATE = 7  # a missed run still asks, up to this many days later
PAY_STATUSES = ("pending", "confirmed", "completed")
STALE_SENDING = timedelta(hours=1)  # a run that stopped half way
SHOWN = 40


def wanted(booking):
    """Every reminder this booking should get: key, kind, the days it may go, details."""
    if booking.get("erased_at") or booking["status"] not in PAY_STATUSES:
        return []
    out = []
    for part in money.schedule_json(booking):
        if part["due"]:
            out.append({"key": f"pay:{part['due_date']}:{part['label']}", "kind": "payment",
                        "first": days_after(part["due_date"], -PAY_DAYS_BEFORE),
                        "last": days_after(part["due_date"], PAY_DAYS_AFTER), "part": part})
    if booking["status"] == "confirmed":
        out.append({"key": f"wedding:{booking['event_date']}", "kind": "wedding",
                    "first": days_after(booking["event_date"], -WEDDING_DAYS_BEFORE),
                    "last": days_after(booking["event_date"], -1)})
    # A link made by hand means the family has been asked already.
    if (booking["status"] == "completed" and booking.get("completed_at")
            and not booking.get("review_key")):
        done = booking["completed_at"].astimezone(IST).date().isoformat()
        out.append({"key": f"review:{done}", "kind": "review",
                    "first": days_after(done, REVIEW_DAYS_AFTER),
                    "last": days_after(done, REVIEW_DAYS_AFTER + REVIEW_DAYS_LATE)})
    return out


def sent_on(booking, key):
    return {r["channel"] for r in booking.get("reminders", []) if r["key"] == key
            and r["state"] == "sent"}


def candidates(db, day):
    """Bookings that may need a reminder on or after `day`."""
    start = datetime.combine(date.fromisoformat(day), time(), tzinfo=IST)
    finished = start - timedelta(days=REVIEW_DAYS_AFTER + REVIEW_DAYS_LATE + 1)
    return db.bookings.find({"status": {"$in": list(PAY_STATUSES)}, "erased_at": None, "$or": [
        {"event_date": {"$gte": days_after(day, -(PAY_DAYS_AFTER + 5))}},
        {"status": "completed", "completed_at": {"$gte": finished}}]})


def claim(db, booking_id, key, channel):
    """Mark a reminder as going. False if it went, or is going, already."""
    now = datetime.now(timezone.utc)
    db.bookings.update_one({"_id": booking_id}, {"$pull": {"reminders": {
        "key": key, "channel": channel, "state": "sending", "at": {"$lt": now - STALE_SENDING}}}})
    return db.bookings.update_one(
        {"_id": booking_id,
         "reminders": {"$not": {"$elemMatch": {"key": key, "channel": channel}}}},
        {"$push": {"reminders": {"key": key, "channel": channel, "state": "sending",
                                 "at": now}}}).modified_count == 1


def settle(db, booking_id, key, channel, went):
    if went:
        db.bookings.update_one(
            {"_id": booking_id},
            {"$set": {"reminders.$[r].state": "sent",
                      "reminders.$[r].at": datetime.now(timezone.utc)}},
            array_filters=[{"r.key": key, "r.channel": channel}])
    else:  # tried again on the next run, while it is still timely
        db.bookings.update_one({"_id": booking_id},
                               {"$pull": {"reminders": {"key": key, "channel": channel}}})


def vendor_lines(db, booking):
    ids = [item["vendor_id"] for item in booking["items"]]
    names = {v["_id"]: v for v in db.vendors.find({"_id": {"$in": ids}}, {"name": 1, "category": 1})}
    return [(SERVICE_NAMES.get(names[i["vendor_id"]]["category"], "Service"),
             f"{names[i['vendor_id']]['name']}, {nice_day(i['service_date'])}")
            for i in booking["items"] if i["vendor_id"] in names]


def email_for(db, booking, reminder, business, link=None):
    """(subject, text, html) for one reminder. `link` is the family's review link."""
    name = printable_name(booking["customer_name"])
    if reminder["kind"] == "review":
        title = "How did your vendors do?"
        opening = ("We hope your wedding was everything you wished for. Would you tell other "
                   "families how your vendors did? It takes a minute, and we read every review.")
        rows = [("Booking ID", booking["_id"]), *vendor_lines(db, booking)]
        closing = "This is the only time we will ask."
    elif reminder["kind"] == "payment":
        part = reminder["part"]
        title = f"{part['label']} of {rupees(part['due'])} due on {nice_day(part['due_date'])}"
        opening = (f"This is a gentle reminder that the {part['label'].lower()} for your "
                   f"wedding booking is due on {nice_day(part['due_date'])}.")
        rows = [("Booking ID", booking["_id"]), ("Wedding", nice_day(booking["event_date"])),
                ("Due now", rupees(part["due"])), ("Due on", nice_day(part["due_date"])),
                ("Whole booking", rupees(money.payable(booking))),
                ("Paid so far", rupees(money.paid_on(booking)))]
        closing = "Please pay as agreed with us. If you have already paid, thank you, and please ignore this."
    else:
        title = f"Your wedding on {nice_day(booking['event_date'])} is a week away"
        opening = (f"Your wedding on {nice_day(booking['event_date'])} is a week away. "
                   "These are the vendors booked through us:")
        rows = [("Booking ID", booking["_id"]), *vendor_lines(db, booking)]
        closing = "If anything has changed, tell us now so we can let your vendors know."
    context = {"business": business, "name": name, "title": title, "opening": opening,
               "rows": rows, "closing": closing, "link": link,
               "colour": site_settings.colours(site_settings.get(db)["theme"])["accent"]}
    return (f"{business['name']}: {title}", render_template("reminder.txt", **context),
            render_template("reminder.html", **context))


def whatsapp_values(db, booking, reminder):
    """What fills the template, in the order the README gives."""
    name = printable_name(booking["customer_name"]) or "there"
    if reminder["kind"] == "payment":
        part = reminder["part"]
        return [name, part["label"], rupees(part["due"]), booking["_id"], nice_day(part["due_date"])]
    vendors = "; ".join(f"{service}: {who}" for service, who in vendor_lines(db, booking))
    return [name, nice_day(booking["event_date"]), booking["_id"], vendors[:500]]


def review_link(db, booking, site):
    """A new review link for the family, kept as a fingerprint like one made by hand."""
    key = new_key()
    db.bookings.update_one({"_id": booking["_id"]}, {"$set": {"review_key": fingerprint(key)}})
    return f"{site}/review#{key}", fingerprint(key)


def run(db, day, send_email, whatsapp, business, log, site=""):
    """Send what is due today. Returns counts of what went and what did not."""
    counts = {"email": 0, "whatsapp": 0, "failed": 0}
    for booking in candidates(db, day):
        for reminder in wanted(booking):
            if not reminder["first"] <= day <= reminder["last"]:
                continue
            ways = []
            if send_email and booking.get("customer_email"):
                ways.append("email")
            number = wa.number_for(booking["customer_phone"])
            if whatsapp and number and reminder["kind"] != "review":  # no template for it
                ways.append("whatsapp")
            for channel in ways:
                if not claim(db, booking["_id"], reminder["key"], channel):
                    continue
                made = None
                try:
                    if channel == "email" and reminder["kind"] == "review":
                        link, made = review_link(db, booking, site)
                        went = send_email(booking["customer_email"],
                                          email_for(db, booking, reminder, business, link))
                    elif channel == "email":
                        went = send_email(booking["customer_email"],
                                          email_for(db, booking, reminder, business))
                    else:
                        whatsapp.send(number, reminder["kind"],
                                      whatsapp_values(db, booking, reminder))
                        went = True
                except Exception as error:  # one failure must not stop the rest
                    reason = error if isinstance(error, wa.WhatsAppError) else type(error).__name__
                    log(f"a {channel} reminder was not sent: {reason}")
                    went = False
                if made and not went:  # asked again on the next run, with a new link
                    db.bookings.update_one({"_id": booking["_id"], "review_key": made},
                                           {"$unset": {"review_key": ""}})
                settle(db, booking["_id"], reminder["key"], channel, went)
                counts[channel if went else "failed"] += 1
    return counts


def overview(db, day, ways):
    """What is due to go in the next fortnight, and what went lately."""
    coming, recent = [], []
    end = days_after(day, 14)
    for booking in candidates(db, day):
        for reminder in wanted(booking):
            if reminder["last"] < day or reminder["first"] > end:
                continue
            left = [w for w in ways(booking) if w not in sent_on(booking, reminder["key"])
                    and (w == "email" or reminder["kind"] != "review")]
            if left:
                coming.append({"booking_id": booking["_id"], "name": booking["customer_name"],
                               "kind": reminder["kind"], "day": max(reminder["first"], day),
                               "about": about(reminder), "channels": left})
    for booking in db.bookings.find({"reminders.state": "sent"},
                                    {"customer_name": 1, "reminders": 1, "erased_at": 1}):
        for r in booking["reminders"]:
            if r["state"] == "sent":
                recent.append({"booking_id": booking["_id"],
                               "name": "Details erased" if booking.get("erased_at")
                               else booking["customer_name"],
                               "about": key_about(r["key"]), "channel": r["channel"],
                               "at": r["at"].isoformat()})
    coming.sort(key=lambda row: row["day"])
    recent.sort(key=lambda row: row["at"], reverse=True)
    return coming, recent[:SHOWN]


def about(reminder):
    if reminder["kind"] == "review":
        return "Asking for a review"
    if reminder["kind"] == "wedding":
        return "Wedding is a week away"
    part = reminder["part"]
    return f"{part['label']}: {rupees(part['due'])} due {nice_day(part['due_date'])}"


def key_about(key):
    kind, _, rest = key.partition(":")
    if kind == "review":
        return "Asked for a review"
    if kind == "wedding":
        return f"Wedding on {nice_day(rest)} is a week away"
    due, _, label = rest.partition(":")
    return f"{label}, due {nice_day(due)}"


def register(app, db, send_email, whatsapp, business, also=None, site=""):
    """`also()` is more work for the daily cron: the team's morning email."""
    secret = os.environ.get("CRON_SECRET", "").strip()

    def ways(booking):
        out = []
        if send_email and booking.get("customer_email"):
            out.append("email")
        if whatsapp and wa.number_for(booking["customer_phone"]):
            out.append("whatsapp")
        return out

    def go():
        return run(db, today(), send_email, whatsapp, business, app.logger.error, site=site)

    @app.get("/api/cron/reminders")
    def cron_reminders():
        """Vercel's daily cron. It sends "Authorization: Bearer <CRON_SECRET>"."""
        given = request.headers.get("Authorization", "")
        if not secret or not hmac.compare_digest(given.encode(), f"Bearer {secret}".encode()):
            abort(404, "not found")
        done = go()
        if also:
            try:
                done["alerts"] = also()
            except Exception as error:
                app.logger.error("the morning email failed: %s", type(error).__name__)
        return jsonify(done)

    @app.get("/api/admin/reminders")
    def admin_reminders():
        coming, recent = overview(db, today(), ways)
        return jsonify(email=send_email is not None, whatsapp=whatsapp is not None,
                       daily=bool(secret), coming=coming, recent=recent)

    @app.post("/api/admin/reminders/run")
    def admin_run_reminders():
        return jsonify(go())

