"""Money received from families, passed on to vendors, GST and invoice numbers.

No money moves through the site. The founder takes and sends it by UPI, bank and
so on, and writes down here what happened. `paid` on a booking is what is held
from the family: received less refunded. `paid_out` is what has gone to vendors.
"""

import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from flask import abort
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from config import IST, today
from invoices import rupees

METHODS = ("upi", "cash", "bank", "card", "cheque")
KINDS = ("received", "refund")
MAX_ENTRIES = 50  # for one booking
# Invoices are made once a booking is confirmed.
INVOICED = ("confirmed", "completed")


def paid_on(booking):
    return booking.get("paid", 0)


def payable(booking):
    """The price, with GST if it is charged on top."""
    return booking["total"] + booking.get("gst", {}).get("added", 0)


# The same, worked out inside the database.
PAYABLE = {"$add": ["$total", {"$ifNull": ["$gst.added", 0]}]}
PAID = {"$ifNull": ["$paid", 0]}


def balance_of(booking):
    """What the family still owes. Nothing is owed on a cancelled booking."""
    if booking["status"] == "cancelled":
        return 0
    return max(payable(booking) - paid_on(booking), 0)


def _round(value):
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def gst_figures(total, rate, mode):
    """(taxable value, tax) in whole rupees for a price of `total`."""
    rate = Decimal(str(rate))
    if mode == "extra":
        return total, _round(total * rate / 100)
    taxable = _round(total * 100 / (100 + rate))
    return taxable, total - taxable


def gst_json(booking):
    """The GST on this booking as it appears on the invoice, or None."""
    gst = booking.get("gst")
    if not gst:
        return None
    taxable, tax = gst_figures(booking["total"], gst["rate"], gst["mode"])
    rate = Decimal(str(gst["rate"]))
    if gst["tax_type"] == "cgst_sgst":
        parts = [("CGST", rate / 2, tax // 2), ("SGST", rate / 2, tax - tax // 2)]
    else:
        parts = [("IGST", rate, tax)]
    return {
        **{key: gst[key] for key in
           ("rate", "mode", "tax_type", "gstin", "legal_name", "address")},
        **({"sac": gst["sac"]} if gst.get("sac") else {}),
        "taxable": taxable,
        "tax": tax,
        "parts": [{"name": f"{name} {percent.normalize():f}%", "amount": amount}
                  for name, percent, amount in parts],
    }


def set_gst(db, booking_id, gst):
    """Put GST on a booking's invoice, or take it off with None."""
    added = gst["added"] if gst else 0
    query = {
        "_id": booking_id,
        "status": {"$ne": "cancelled"},
        # what has been received must not come to more than the new amount
        "$expr": {"$lte": [PAID, {"$add": ["$total", added]}]},
    }
    update = {"$set": {"gst": gst}} if gst else {"$unset": {"gst": ""}}
    if not db.bookings.update_one(query, update).matched_count:
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        if booking["status"] == "cancelled":
            abort(400, "a cancelled booking has no invoice")
        abort(400, f"{rupees(paid_on(booking))} has been received, which is more than "
                   "the amount would then be: record a refund first")
    return db.bookings.find_one({"_id": booking_id})


def invoice_number(booking):
    return f"VH-{booking['invoice_seq']:05d}" if "invoice_seq" in booking else None


def record(db, booking_id, entry):
    """Add a payment or a refund. Returns the booking as it is now.

    The limits are part of the update itself, so two entries saved at the same
    moment cannot take more than the total or give back more than is held.
    """
    amount = entry["amount"]
    stored = {
        "id": secrets.token_hex(6),
        **entry,
        "recorded_at": datetime.now(timezone.utc),
    }
    query = {"_id": booking_id, f"payments.{MAX_ENTRIES - 1}": {"$exists": False}}
    update = {"$push": {"payments": stored}}
    if entry["kind"] == "received":
        query["status"] = {"$ne": "cancelled"}
        query["$expr"] = {"$lte": [{"$add": [PAID, amount]}, PAYABLE]}
        update["$inc"] = {"paid": amount}
        # A family who has paid something is not left to lapse.
        update["$unset"] = {"expires_at": ""}
    else:
        query["paid"] = {"$gte": amount}
        update["$inc"] = {"paid": -amount}
    saved = db.bookings.update_one(query, update).matched_count
    booking = db.bookings.find_one({"_id": booking_id})
    if booking is None:
        abort(404, "booking not found")
    if not saved:
        refuse(booking, entry["kind"])
    return booking


def refuse(booking, kind):
    if len(booking.get("payments", [])) >= MAX_ENTRIES:
        abort(400, f"a booking can have at most {MAX_ENTRIES} money entries")
    if kind == "refund":
        abort(400, f"only {rupees(paid_on(booking))} is held, so no more than that "
                   "can be refunded")
    if booking["status"] == "cancelled":
        abort(400, "a cancelled booking cannot receive money: reopen it first")
    abort(400, f"amount is more than the balance of {rupees(balance_of(booking))}")


def void(db, booking_id, entry_id, expiry_days):
    """Strike out an entry made by mistake. It stays on record, not counted."""
    booking = db.bookings.find_one({"_id": booking_id})
    if booking is None:
        abort(404, "booking not found")
    entry = next((e for e in booking.get("payments", []) if e["id"] == entry_id), None)
    if entry is None:
        abort(404, "entry not found")
    if "voided_at" in entry:
        abort(400, "this entry is already struck out")
    amount = entry["amount"]
    query = {
        "_id": booking_id,
        "payments": {"$elemMatch": {"id": entry_id, "voided_at": {"$exists": False}}},
    }
    if entry["kind"] == "received":
        query["paid"] = {"$gte": amount}
        change = -amount
    else:
        query["$expr"] = {"$lte": [{"$add": ["$paid", amount]}, PAYABLE]}
        change = amount
    saved = db.bookings.update_one(query, {
        "$set": {"payments.$.voided_at": datetime.now(timezone.utc)},
        "$inc": {"paid": change},
    }).matched_count
    if not saved:
        abort(400, "strike out the later entry first: without this one the sums "
                   "would not add up")
    # Nothing held after all: a waiting request can lapse again.
    if expiry_days:
        db.bookings.update_one(
            {"_id": booking_id, "status": "pending", "paid": 0, "expires_at": {"$exists": False},
             "added_by_admin": {"$ne": True}},
            {"$set": {"expires_at": datetime.now(timezone.utc) + timedelta(days=expiry_days)}},
        )
    return db.bookings.find_one({"_id": booking_id})


# ---------- passing money on to vendors ----------

def commission_cuts(prices, rates):
    """The commission on each price in whole rupees, at its rate in percent.

    The cuts add up to the rounded total, and the odd rupees go where the most
    was rounded away.
    """
    exact = [Decimal(price) * Decimal(str(rate)) / 100 for price, rate in zip(prices, rates)]
    cuts = [int(value) for value in exact]
    spare = _round(sum(exact)) - sum(cuts)
    for i in sorted(range(len(cuts)), key=lambda i: cuts[i] - exact[i])[:spare]:
        cuts[i] += 1
    return cuts


def vendor_shares(booking):
    """What each vendor is due: their price less the commission on it.

    A discount given to the family comes out of the commission, so it does not
    change these. Bookings made before each item kept its own commission split
    the whole in proportion to the prices.
    """
    items = booking["items"]
    if all("cut" in item for item in items):
        return {item["vendor_id"]: item["price"] - item["cut"] for item in items}
    gross = sum(item["price"] for item in items)
    if not gross:
        return {item["vendor_id"]: 0 for item in items}
    exact = [booking["commission"] * item["price"] for item in items]
    cuts = [value // gross for value in exact]
    spare = booking["commission"] - sum(cuts)
    for i in sorted(range(len(items)), key=lambda i: -(exact[i] % gross))[:spare]:
        cuts[i] += 1
    return {item["vendor_id"]: item["price"] - cut for item, cut in zip(items, cuts)}


# The usual plan: a fifth when the booking comes in, half at the haldi and mehndi,
# and the rest a few days after the wedding. Families hear from us only then.
STANDARD_PLAN = (("Booking advance", 20), ("Haldi and mehndi", 50), ("After the wedding", 30))
HALDI_DAYS_BEFORE = 2  # when no haldi and mehndi date is written down
AFTER_WEDDING_DAYS = 3


def _day(value, count=0):
    return (date.fromisoformat(value) + timedelta(days=count)).isoformat()


def booked_day(booking):
    """The day in India the booking came in."""
    created = booking.get("created_at")
    if created is None:
        return today()
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created.astimezone(IST).date().isoformat()


def haldi_day(booking):
    return booking.get("haldi_date") or _day(booking["event_date"], -HALDI_DAYS_BEFORE)


def standard_parts(booking):
    """The usual plan for this booking, worked out from what it costs now."""
    total = payable(booking)
    if total <= 0:
        return []
    booked = booked_day(booking)
    days = [booked, max(haldi_day(booking), booked),
            _day(booking["event_date"], AFTER_WEDDING_DAYS)]
    amounts = [total * percent // 100 for _, percent in STANDARD_PLAN[:-1]]
    amounts.append(total - sum(amounts))
    return [{"label": f"{label} ({percent}%)", "due_date": day, "amount": amount}
            for (label, percent), day, amount in zip(STANDARD_PLAN, days, amounts)]


def plan_parts(booking):
    """The plan written for this booking, or else the usual one."""
    return booking.get("schedule") or standard_parts(booking)


def schedule_json(booking):
    """The payment plan, with how much of each part the money received covers."""
    left, rows = paid_on(booking), []
    for part in plan_parts(booking):
        covered = min(left, part["amount"])
        left -= covered
        due = 0 if booking["status"] == "cancelled" else part["amount"] - covered
        rows.append({"label": part["label"], "due_date": part["due_date"],
                     "amount": part["amount"], "due": due,
                     **({"overdue": True} if due and part["due_date"] < today() else {})})
    return rows


def paid_to(booking, vendor_id):
    return sum(p["amount"] for p in booking.get("payouts", [])
               if p["vendor_id"] == vendor_id and "voided_at" not in p)


def record_payouts(db, booking_id, splits, details, names):
    """Write down money sent to one or more vendors, all of it or none.

    `splits` is [(vendor_id, amount)]; `details` is the date and how it was sent.
    Nobody is given more than their share, and together they are not given more
    than has been received from the family.
    """
    booking = db.bookings.find_one({"_id": booking_id})
    if booking is None:
        abort(404, "booking not found")
    if booking["status"] == "pending":
        abort(400, "confirm the booking before paying its vendors")
    shares = vendor_shares(booking)
    for vendor_id, amount in splits:
        if vendor_id not in shares:
            abort(400, "that vendor is not part of this booking")
        left = shares[vendor_id] - paid_to(booking, vendor_id)
        if amount > left:
            abort(400, f"{names[vendor_id]} is due {rupees(max(left, 0))} more, "
                       f"not {rupees(amount)}")
    total = sum(amount for _, amount in splits)
    held = paid_on(booking) - booking.get("paid_out", 0)
    if total > held:
        abort(400, f"only {rupees(max(held, 0))} of the family's money is left to share")
    if len(booking.get("payouts", [])) + len(splits) > MAX_ENTRIES * 2:
        abort(400, "this booking has too many payout entries")

    now = datetime.now(timezone.utc)
    entries = [{"id": secrets.token_hex(6), "vendor_id": vendor_id, "amount": amount,
                **details, "recorded_at": now} for vendor_id, amount in splits]
    # Only if nothing was paid out or refunded while we were checking.
    saved = db.bookings.update_one(
        {"_id": booking_id,
         "paid_out": booking["paid_out"] if "paid_out" in booking else {"$exists": False},
         "$expr": {"$gte": [PAID, booking.get("paid_out", 0) + total]}},
        {"$push": {"payouts": {"$each": entries}}, "$inc": {"paid_out": total}},
    ).matched_count
    if not saved:
        abort(400, "the money on this booking has just changed: reload and try again")
    return db.bookings.find_one({"_id": booking_id})


def find_payout(booking, entry_id):
    entry = next((p for p in booking.get("payouts", []) if p["id"] == entry_id), None)
    if entry is None:
        abort(404, "entry not found")
    return entry


def void_payout(db, booking_id, entry_id):
    booking = db.bookings.find_one({"_id": booking_id})
    if booking is None:
        abort(404, "booking not found")
    entry = find_payout(booking, entry_id)
    saved = db.bookings.update_one(
        {"_id": booking_id,
         "payouts": {"$elemMatch": {"id": entry_id, "voided_at": {"$exists": False}}}},
        {"$set": {"payouts.$.voided_at": datetime.now(timezone.utc)},
         "$inc": {"paid_out": -entry["amount"]}},
    ).matched_count
    if not saved:
        abort(400, "this entry is already struck out")
    return db.bookings.find_one({"_id": booking_id})


def number_invoice(db, booking):
    """Give a confirmed booking its invoice number, once and for good."""
    if "invoice_seq" in booking or booking["status"] not in INVOICED:
        return booking
    for _ in range(20):
        last = db.bookings.find_one({"invoice_seq": {"$exists": True}}, {"invoice_seq": 1},
                                    sort=[("invoice_seq", DESCENDING)])
        try:
            db.bookings.update_one(
                {"_id": booking["_id"], "invoice_seq": {"$exists": False}},
                {"$set": {"invoice_seq": last["invoice_seq"] + 1 if last else 1,
                          "invoiced_at": datetime.now(timezone.utc)}},
            )
        except DuplicateKeyError:  # another invoice took that number just now
            continue
        return db.bookings.find_one({"_id": booking["_id"]})
    abort(503, "could not number the invoice: please try again")


def entry_json(entry):
    return {
        **{key: entry[key] for key in ("id", "kind", "amount", "method", "date")},
        **({"reference": entry["reference"]} if entry.get("reference") else {}),
        "voided": "voided_at" in entry,
    }


def payout_json(entry):
    return {
        **entry_json({**entry, "kind": "payout"}),
        "vendor_id": str(entry["vendor_id"]),
        **({"emailed": True} if "emailed_at" in entry else {}),
    }


def money_json(booking):
    """For the founder only."""
    number = invoice_number(booking)
    gst = gst_json(booking)
    schedule = schedule_json(booking)
    paid_out = booking.get("paid_out", 0)
    return {
        "payable": payable(booking),
        "paid": paid_on(booking),
        "balance": balance_of(booking),
        "payments": [entry_json(e) for e in booking.get("payments", [])],
        "paid_out": paid_out,
        "held": paid_on(booking) - paid_out,  # not yet passed on
        "vendor_money": [
            {"vendor_id": str(vendor_id), "share": share,
             "paid": paid_to(booking, vendor_id),
             "due": max(share - paid_to(booking, vendor_id), 0)}
            for vendor_id, share in vendor_shares(booking).items()
        ],
        "payouts": [payout_json(p) for p in booking.get("payouts", [])],
        "plan": "own" if booking.get("schedule") else "standard",
        **({"schedule": schedule,
            "overdue": sum(p["due"] for p in schedule if p.get("overdue"))} if schedule else {}),
        **({"gst": gst} if gst else {}),
        **({"invoice_number": number} if number else {}),
    }
