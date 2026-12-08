"""The money to come: what families owe us and what we owe vendors, by week.

From the payment plan of each pending or confirmed booking (and completed ones
still owing), and from each vendor's share still to be paid, due on the day they
work. Anything already late is shown on its own, before the weeks.
"""

from datetime import date, timedelta

from flask import abort, jsonify, request

import money
from config import today

WEEKS = 8
LONGEST = 26


def week_start(day):
    found = date.fromisoformat(day)
    return (found - timedelta(days=found.weekday())).isoformat()  # Mondays


def forecast(db, weeks, day=None):
    day = day or today()
    first = week_start(day)
    starts = [(date.fromisoformat(first) + timedelta(weeks=n)).isoformat() for n in range(weeks)]
    end = (date.fromisoformat(first) + timedelta(weeks=weeks)).isoformat()
    rows = {s: {"week": s, "families": 0, "vendors": 0, "bookings": set()} for s in starts}
    late = {"families": 0, "vendors": 0, "bookings": set()}

    def put(when, key, amount, booking_id):
        if when < day:
            late[key] += amount
            late["bookings"].add(booking_id)
        elif when < end:
            row = rows[week_start(when)]
            row[key] += amount
            row["bookings"].add(booking_id)

    query = {"status": {"$in": ["pending", "confirmed", "completed"]}}
    for booking in db.bookings.find(query):
        for part in money.schedule_json(booking):
            if part["due"] and not booking.get("erased_at"):
                put(part["due_date"], "families", part["due"], booking["_id"])
        if booking["status"] == "pending":
            continue  # vendors are paid once a booking is confirmed
        shares = money.vendor_shares(booking)
        for item in booking["items"]:
            owed = shares[item["vendor_id"]] - money.paid_to(booking, item["vendor_id"])
            if owed > 0:
                put(item["service_date"], "vendors", owed, booking["_id"])

    def done(row):
        return {**{k: v for k, v in row.items() if k != "bookings"},
                "bookings": len(row["bookings"]), "net": row["families"] - row["vendors"]}

    weekly = [done(rows[s]) for s in starts]
    return {"late": done(late), "weeks": weekly,
            "families": sum(w["families"] for w in weekly),
            "vendors": sum(w["vendors"] for w in weekly)}


def register(app, db):
    @app.get("/api/admin/cashflow")
    def admin_cashflow():
        weeks = request.args.get("weeks", str(WEEKS))
        if not weeks.isdigit() or not 1 <= int(weeks) <= LONGEST:
            abort(400, f"weeks must be a whole number from 1 to {LONGEST}")
        return jsonify(forecast(db, int(weeks)))
