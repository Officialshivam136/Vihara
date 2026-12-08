"""How much a family gets back when they cancel, from how close to the wedding.

The rule is a short list of tiers, such as "60 or more days before: all of it;
30 or more: half". Fewer days than the last tier: nothing. The owner sets it on
the Pricing page; until then the usual rule below is used.

When a booking is cancelled, the days before the wedding and the share that
applies are written on it, so a later change to the rule does not change what a
family was told. The share is of the money they paid us.
"""

from datetime import date

from flask import abort

from config import today
from invoices import rupees

USUAL = [{"days": 60, "percent": 100}, {"days": 30, "percent": 50}]
MAX_TIERS = 5
MAX_DAYS = 730


def rule(db):
    saved = db.settings.find_one({"_id": "site"}, {"refund_rule": 1}) or {}
    return saved.get("refund_rule") or USUAL


def build_rule(value):
    """The tiers as typed, checked and sorted, most days first."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_TIERS \
            or not all(isinstance(tier, dict) for tier in value):
        abort(400, f"refund_rule must list 1 to {MAX_TIERS} tiers, each with days and percent")
    tiers = []
    for tier in value:
        days, percent = tier.get("days"), tier.get("percent")
        if type(days) is not int or not 0 <= days <= MAX_DAYS:
            abort(400, f"days in refund_rule must be whole numbers from 0 to {MAX_DAYS}")
        if type(percent) is not int or not 0 <= percent <= 100:
            abort(400, "percent in refund_rule must be a whole number from 0 to 100")
        tiers.append({"days": days, "percent": percent})
    tiers.sort(key=lambda t: t["days"], reverse=True)
    if len({t["days"] for t in tiers}) != len(tiers):
        abort(400, "refund_rule lists the same number of days twice")
    if any(a["percent"] < b["percent"] for a, b in zip(tiers, tiers[1:])):
        abort(400, "refund_rule must give back less, not more, closer to the wedding")
    return tiers


def days_before(booking, day=None):
    return (date.fromisoformat(booking["event_date"]) - date.fromisoformat(day or today())).days


def percent_for(tiers, days):
    return next((t["percent"] for t in tiers if days >= t["days"]), 0)


def words(tiers):
    """"Full refund 60 or more days before the wedding; ..." for families."""
    parts = []
    for index, tier in enumerate(tiers):
        share = "Full refund" if tier["percent"] == 100 else (
            "No refund" if tier["percent"] == 0 else f"{tier['percent']}% refund")
        if index == 0:
            when = f"{tier['days']} or more days before the wedding"
        else:
            when = f"{tier['days']} to {tiers[index - 1]['days'] - 1} days before"
        parts.append(f"{share} {when}")
    last = tiers[-1]
    if last["days"] > 0:
        parts.append("no refund after that" if last["percent"] else "")
    text = "; ".join(p for p in parts if p)
    return f"If you cancel: {text[0].lower()}{text[1:]}." if text else ""


def terms(tiers, booking, day=None):
    """What is written on a booking when it is cancelled."""
    days = days_before(booking, day)
    return {"day": day or today(), "days_before": days, "percent": percent_for(tiers, days)}


def received(booking):
    return sum(e["amount"] for e in booking.get("payments", [])
               if e["kind"] == "received" and "voided_at" not in e)


def refunded(booking):
    return sum(e["amount"] for e in booking.get("payments", [])
               if e["kind"] == "refund" and "voided_at" not in e)


def refund_json(booking, tiers):
    """For the admin page: what the rule gives back, now or as it was cancelled."""
    if booking["status"] == "cancelled":
        found = booking.get("cancel_terms")
        if not found:  # cancelled before there were rules
            return None
    elif booking["status"] in ("pending", "confirmed"):
        found = terms(tiers, booking)
    else:
        return None
    owed = round(received(booking) * found["percent"] / 100)
    return {**found, "owed": owed, "still_to_refund": max(owed - refunded(booking), 0),
            "words": f"{found['percent']}% of {rupees(received(booking))} paid, "
                     f"cancelled {found['days_before']} days before the wedding"}
