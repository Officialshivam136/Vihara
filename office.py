"""The founder's own work on a booking: adding one taken on the phone, changing it,
its payment plan, private notes and the date to call back.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from bson import ObjectId
from flask import abort, g, jsonify
from pymongo.errors import DuplicateKeyError

import db as database
import money
import offers
import reminders
import team
from config import today
from forms import (check_email, check_percent, check_phone, days_after, json_object,
                   optional_text, parse_date, required_text)
from invoices import rupees

MAX_INSTALLMENTS = 12
MAX_NOTES = 50
MAX_NOTE = 500
MAX_DAYS_AHEAD = 3 * 365
HALDI_DAYS = 30  # the haldi and mehndi are at most this long before the wedding
EDITABLE = ("pending", "confirmed")


@dataclass
class Rules:
    """The booking rules that live in app.py."""

    build_booking: Callable
    unavailable: Callable
    blocked_item: Callable
    chosen_options: Callable
    serves_of: Callable
    admin_json: Callable
    percent: Callable  # the usual commission rate now
    notify: Callable = lambda booking: None  # tells the vendors of a new request


def private_json(booking):
    """Added to what the admin page sees of a booking."""
    extra = {}
    if booking.get("added_by_admin"):
        extra["added_by_admin"] = True
    if booking.get("notes"):
        extra["notes"] = [{"id": n["id"], "text": n["text"], "by": n["by"],
                           "at": n["at"].isoformat()} for n in booking["notes"]]
    if booking.get("follow_up"):
        extra["follow_up"] = booking["follow_up"]
    if booking.get("assigned_to"):
        extra["assigned_to"] = booking["assigned_to"]
    if booking.get("haldi_date"):
        extra["haldi_date"] = booking["haldi_date"]
    extra["haldi_day"] = money.haldi_day(booking)  # written down, or the usual one
    sent = [r for r in booking.get("reminders", []) if r["state"] == "sent"]
    if sent:
        extra["reminders"] = [{"about": reminders.key_about(r["key"]), "channel": r["channel"],
                               "at": r["at"].isoformat()} for r in sent]
    if "review_key" in booking:
        extra["review_link"] = True
    return extra


def haldi_fits(day, event_date):
    return days_after(event_date, -HALDI_DAYS) <= day <= event_date


def check_haldi(value, event_date):
    """The haldi and mehndi date: on or before the wedding, within a month of it."""
    day = parse_date(str(value), "haldi_date")
    if not haldi_fits(day, event_date):
        abort(400, f"haldi_date must be on or up to {HALDI_DAYS} days before the wedding")
    return day


def check_amount(value, field, lowest=1):
    if type(value) is not int or not lowest <= value <= 10**12:
        abort(400, f"{field} must be a whole number of rupees"
                   + (" above 0" if lowest else ""))
    return value


def new_items(db, rules, booking, data, city, event_date):
    """The booking's items after the change, and the vendors on it by id.

    A vendor who stays keeps the price, extras and commission rate agreed when
    they were booked, unless something else is asked for.
    """
    old = {item["vendor_id"]: item for item in booking["items"]}
    requested = data.get("items")
    if requested is None:
        requested = [{"vendor_id": str(vendor_id)} for vendor_id in old]
    if not isinstance(requested, list) or not 1 <= len(requested) <= len(database.CATEGORIES):
        abort(400, "items must list at least one vendor")
    ids = []
    for entry in requested:
        value = entry.get("vendor_id") if isinstance(entry, dict) else None
        if not isinstance(value, str) or not ObjectId.is_valid(value):
            abort(400, "each item needs a valid vendor_id")
        ids.append(ObjectId(value))
    vendors = {v["_id"]: v for v in db.vendors.find({"_id": {"$in": ids}})}

    gross = sum(item["price"] for item in booking["items"])
    usual_here = ((booking["commission"] + booking.get("discount", 0)) * 100 / gross
                  if gross else 0)
    moved = event_date != booking["event_date"]
    items, categories = [], set()
    for entry, vendor_id in zip(requested, ids):
        vendor = vendors.get(vendor_id)
        if vendor is None:
            abort(400, f"vendor {vendor_id} does not exist")
        if vendor["category"] in categories:
            abort(400, f"a bundle can only have one {vendor['category']}")
        categories.add(vendor["category"])
        before = old.get(vendor_id)
        if before is None and vendor.get("hidden"):
            abort(400, f"{vendor['name']} is no longer taking bookings")
        if (before is None or city != booking["city"]) and city.casefold() not in {
                c.casefold() for c in rules.serves_of(vendor)}:
            abort(400, f"{vendor['name']} does not operate in {city}")

        kept = before.get("options", []) if before else []
        if before is None:
            extras = rules.chosen_options(entry, vendor)
        elif "option_ids" in entry:
            # what they had, as it was then, or anything the vendor offers now
            offered = {o["id"]: o for o in [*vendor.get("options", []), *kept]}
            wanted = entry["option_ids"]
            if (not isinstance(wanted, list) or len(set(map(str, wanted))) != len(wanted)
                    or not all(isinstance(w, str) and w in offered for w in wanted)):
                abort(400, f"{vendor['name']} no longer offers an extra you chose")
            extras = [offered[w] for w in wanted]
        else:
            extras = kept
        had = before.get("package") if before else None
        package = offers.chosen_package(entry, vendor, kept=had)
        new_package = bool(package) and package["id"] != (had or {}).get("id")
        if entry.get("price") is not None:
            own = check_amount(entry["price"], f"price of {vendor['name']}")
        elif new_package:
            own = package["price"]
        elif before:
            own = before["price"] - sum(o["price"] for o in kept)
        else:
            own = vendor["price"]

        day = entry.get("service_date") or ""
        honeymoon = vendor["category"] == "honeymoon"
        if not day and before and (not moved or honeymoon):
            day = before["service_date"]
            if honeymoon and not event_date <= day <= days_after(event_date, 365):
                day = event_date
        day = parse_date(str(day or event_date), "service_date")
        if not honeymoon and day != event_date:
            abort(400, "service_date can only differ from event_date for a honeymoon")
        if honeymoon and not event_date <= day <= days_after(event_date, 365):
            abort(400, "honeymoon service_date must be within a year after the wedding")

        if "commission_percent" in data:
            rate = check_percent(data["commission_percent"])
        elif before:
            rate = before.get("rate", usual_here)
        else:
            rate = vendor.get("commission_percent", rules.percent())
        # What the vendor said stands while their part is unchanged.
        said = {}
        if before and before.get("answer") and before["service_date"] == day and not new_package:
            said = {key: before[key] for key in ("answer", "answered_at", "answer_note")
                    if key in before}
        items.append({"vendor_id": vendor_id, "service_date": day,
                      "price": own + sum(o["price"] for o in extras),
                      "rate": round(float(rate), 6),
                      **({"package": package} if package else {}),
                      **({"options": extras} if extras else {}), **said})
    cuts = money.commission_cuts([i["price"] for i in items], [i["rate"] for i in items])
    for item, cut in zip(items, cuts):
        item["cut"] = cut
    return items, vendors


def change_booking(db, rules, booking, data):
    """The database update for editing a booking."""
    if booking.get("erased_at"):
        abort(400, "the family's details have been erased")
    if booking["status"] not in EDITABLE:
        hint = ("move it back to confirmed first" if booking["status"] == "completed"
                else "reopen it first")
        abort(400, f"a {booking['status']} booking cannot be changed: {hint}")
    asked_money = {"discount", "commission_percent"} & set(data) or any(
        isinstance(e, dict) and e.get("price") is not None for e in data.get("items") or [])
    if asked_money and not team.sees_money():
        abort(403, "your sign-in cannot change prices: ask a manager")

    changes, unset = {}, {}
    if "customer_name" in data:
        changes["customer_name"] = required_text(data, "customer_name")
    if "customer_phone" in data:
        phone = check_phone(required_text(data, "customer_phone"), "customer_phone")
        if phone != booking["customer_phone"]:
            changes["customer_phone"] = phone
            changes["phone_key"] = "".join(c for c in phone if c.isdigit())[-10:]
            unset["phone_verified"] = ""  # nobody checked the new one
    if "customer_email" in data:
        if data["customer_email"] in (None, ""):
            unset["customer_email"] = ""
        else:
            changes["customer_email"] = check_email(data, "customer_email")
    if "guests" in data:
        guests = data["guests"]
        if guests in (None, ""):
            unset["guests"] = ""
        elif type(guests) is not int or not 1 <= guests <= 100_000:
            abort(400, "guests must be a whole number from 1 to 100000")
        else:
            changes["guests"] = guests

    taken = []
    if {"items", "event_date", "city", "discount", "commission_percent"} & set(data):
        event_date = booking["event_date"]
        if "event_date" in data:
            event_date = parse_date(required_text(data, "event_date"), "event_date")
            if event_date != booking["event_date"]:
                if event_date < today():
                    abort(400, "event_date cannot be in the past")
                if event_date > days_after(today(), MAX_DAYS_AHEAD):
                    abort(400, "event_date cannot be more than 3 years ahead")
        city = required_text(data, "city") if "city" in data else booking["city"]
        items, vendors = new_items(db, rules, booking, data, city, event_date)
        if city != booking["city"]:
            served = rules.serves_of(vendors[items[0]["vendor_id"]])
            city = next(c for c in served if c.casefold() == city.casefold())

        # only what this booking does not already hold needs to be free
        held = {(i["vendor_id"], i["service_date"]) for i in booking["items"]}
        for item in items:
            if (item["vendor_id"], item["service_date"]) in held:
                continue
            if item["vendor_id"] in rules.unavailable(db, item["service_date"]):
                abort(400, f"{vendors[item['vendor_id']]['name']} is not available on "
                           f"{item['service_date']}")
            taken.append(item)

        discount = booking.get("discount", 0)
        if "discount" in data:
            discount = check_amount(data["discount"] or 0, "discount", lowest=0)
        commission = sum(i["cut"] for i in items)
        if discount > commission:
            abort(400, f"discount cannot be more than your commission of {rupees(commission)}: "
                       "to give more, lower a vendor's price")
        total = sum(i["price"] for i in items) - discount
        changes.update(items=items, city=city, event_date=event_date, total=total,
                       commission=commission - discount)
        if discount:
            changes["discount"] = discount
        else:
            unset["discount"] = ""

        added = booking.get("gst", {}).get("added", 0)
        gst = booking.get("gst")
        if gst:
            _, tax = money.gst_figures(total, gst["rate"], gst["mode"])
            added = tax if gst["mode"] == "extra" else 0
            changes["gst"] = {**gst, "added": added}
        check_money(booking, changes, total + added, vendors)

    wedding = changes.get("event_date", booking["event_date"])
    if data.get("haldi_date") not in (None, ""):
        haldi = check_haldi(data["haldi_date"], wedding)
        if haldi != booking.get("haldi_date"):
            changes["haldi_date"] = haldi
    elif "haldi_date" in data and booking.get("haldi_date"):
        unset["haldi_date"] = ""
    elif booking.get("haldi_date") and not haldi_fits(booking["haldi_date"], wedding):
        # The wedding moved away from it: back to the usual two days before.
        unset["haldi_date"] = ""

    if not changes and not unset:
        abort(400, "nothing to change")
    changes["edited_at"] = datetime.now(timezone.utc)
    return {"$set": changes, **({"$unset": unset} if unset else {})}, taken


def check_money(booking, changes, payable, vendors):
    """Money already recorded must still add up after the change."""
    refuse = lambda text: abort(400, text if team.sees_money() else
                                "money recorded on this booking does not allow that: "
                                "ask a manager")
    if money.paid_on(booking) > payable:
        refuse(f"{rupees(money.paid_on(booking))} has been received, which is more than the "
               "new amount: record a refund first")
    shares = money.vendor_shares({**booking, **changes})
    for vendor_id in {p["vendor_id"] for p in booking.get("payouts", [])}:
        sent = money.paid_to(booking, vendor_id)
        if sent and shares.get(vendor_id, 0) < sent:
            vendor = vendors.get(vendor_id)
            name = vendor["name"] if vendor else "a vendor being removed"
            refuse(f"{rupees(sent)} has been sent to {name}, which is more than they would "
                   "then be due: strike that payment out first")


def unchanged(booking):
    """A filter that matches only if the booking is as it was read."""
    same = {"_id": booking["_id"], "status": booking["status"], "items": booking["items"]}
    for field in ("paid", "paid_out"):
        same[field] = booking[field] if field in booking else {"$exists": False}
    return same


def build_schedule(value, payable):
    if not isinstance(value, list) or len(value) > MAX_INSTALLMENTS:
        abort(400, f"installments must be a list of at most {MAX_INSTALLMENTS}")
    parts = []
    for given in value:
        if not isinstance(given, dict):
            abort(400, "installments must each have a label, due_date and amount")
        parts.append({
            "label": required_text(given, "label", 60),
            "due_date": parse_date(required_text(given, "due_date"), "due_date"),
            "amount": check_amount(given.get("amount"), "amount"),
        })
    if sum(p["amount"] for p in parts) > payable:
        abort(400, f"the parts add up to more than {rupees(payable)}")
    return sorted(parts, key=lambda p: p["due_date"])


def register(app, db, rules):
    def booking_or_404(booking_id):
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        return booking

    def reply(booking_id, status=200):
        return jsonify(rules.admin_json(booking_or_404(booking_id))), status

    @app.post("/api/admin/bookings")
    def admin_add_booking():
        """One taken on the phone or in person."""
        data = json_object()
        if data.get("consent") is not True:
            abort(400, "consent is required: ask the family before saving their details")
        booking = rules.build_booking(db, data, rules.percent(), 10**6)
        if data.get("customer_email"):
            booking["customer_email"] = check_email(data, "customer_email")
        if data.get("haldi_date"):
            booking["haldi_date"] = check_haldi(data["haldi_date"], booking["event_date"])
        booking["added_by_admin"] = True
        # Whoever takes the call looks after the family, until it is handed on.
        booking["assigned_to"] = g.me
        try:
            db.bookings.insert_one(booking)
        except DuplicateKeyError:
            abort(400, "one of these vendors has just been booked: reload and try again")
        blocked = rules.blocked_item(db, booking["items"])
        if blocked:
            db.bookings.delete_one({"_id": booking["_id"]})
            abort(400, "a vendor has just blocked that date: reload and try again")
        rules.notify(booking)
        return reply(booking["_id"], 201)

    @app.patch("/api/admin/bookings/<booking_id>")
    def admin_edit_booking(booking_id):
        booking = booking_or_404(booking_id)
        update, taken = change_booking(db, rules, booking, json_object())
        try:
            saved = db.bookings.update_one(unchanged(booking), update).matched_count
        except DuplicateKeyError:
            abort(400, "one of these vendors has just been booked: reload and try again")
        if not saved:
            abort(400, "booking was changed by someone else, reload and try again")
        if rules.blocked_item(db, taken):  # blocked while we were saving
            db.bookings.replace_one({"_id": booking_id}, booking)
            abort(400, "a vendor has just blocked that date: reload and try again")
        return reply(booking_id)

    @app.put("/api/admin/bookings/<booking_id>/schedule")
    def admin_set_schedule(booking_id):
        booking = booking_or_404(booking_id)
        if booking["status"] == "cancelled":
            abort(400, "a cancelled booking has nothing to pay")
        parts = build_schedule(json_object().get("installments"), money.payable(booking))
        update = {"$set": {"schedule": parts}} if parts else {"$unset": {"schedule": ""}}
        db.bookings.update_one({"_id": booking_id}, update)
        return reply(booking_id)

    def still_known(booking_id):
        booking = booking_or_404(booking_id)
        if booking.get("erased_at"):
            abort(400, "the family's details have been erased")
        return booking

    @app.post("/api/admin/bookings/<booking_id>/notes")
    def admin_add_note(booking_id):
        still_known(booking_id)
        text = optional_text(json_object(), "text", MAX_NOTE)
        if not text:
            abort(400, "text is required")
        note = {"id": secrets.token_hex(6), "text": text, "by": g.who,
                "at": datetime.now(timezone.utc)}
        saved = db.bookings.update_one(
            {"_id": booking_id, f"notes.{MAX_NOTES - 1}": {"$exists": False}},
            {"$push": {"notes": note}}).matched_count
        if not saved:
            abort(400, f"a booking can have at most {MAX_NOTES} notes")
        return reply(booking_id, 201)

    @app.delete("/api/admin/bookings/<booking_id>/notes/<note_id>")
    def admin_delete_note(booking_id, note_id):
        found = db.bookings.update_one(
            {"_id": booking_id}, {"$pull": {"notes": {"id": note_id}}}).modified_count
        if not found:
            abort(404, "note not found")
        return reply(booking_id)

    @app.put("/api/admin/bookings/<booking_id>/follow-up")
    def admin_set_follow_up(booking_id):
        still_known(booking_id)
        day = json_object().get("date")
        if day in (None, ""):
            update = {"$unset": {"follow_up": ""}}
        else:
            update = {"$set": {"follow_up": parse_date(str(day), "date")}}
        db.bookings.update_one({"_id": booking_id}, update)
        return reply(booking_id)
