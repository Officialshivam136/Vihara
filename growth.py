"""Pricing extras: discount codes, a discount for bigger bundles and featured vendors.

Every discount comes out of our commission, never out of a vendor's price, and
is never more than the commission on that booking. A featured vendor is shown
first in their service, with a "Featured" label, for a fee the vendor pays us.
"""

import re
from datetime import datetime, timezone

from flask import abort, jsonify

import refunds
from config import today
from forms import json_object, optional_text, parse_date
from security import client_key

CODE = re.compile(r"[A-Z0-9]{3,20}")
TRIES = 30  # code checks an hour from one address, so codes cannot be guessed
MAX_PERCENT = 50
MAX_FLAT = 10**7


def is_featured(vendor):
    return vendor.get("featured_until", "") >= today()


def pricing(db):
    saved = db.settings.find_one({"_id": "site"}) or {}
    tiers = refunds.rule(db)
    return {"bundle_rule": saved.get("bundle_rule"), "featured_fee": saved.get("featured_fee", 0),
            "refund_rule": tiers, "refund_words": refunds.words(tiers)}


def bundle_discount(db, total, count):
    rule = pricing(db)["bundle_rule"]
    if rule and count >= rule["min_services"]:
        return round(total * rule["percent"] / 100), (
            f"{rule['percent']:g}% off for {rule['min_services']} or more services")
    return 0, ""


def code_discount(db, code, total):
    """The amount a code takes off, and the code as stored. Refuses a bad one."""
    code = code.strip().upper()
    found = db.promo_codes.find_one({"_id": code}) if CODE.fullmatch(code) else None
    if found is None or not found["active"]:
        abort(400, "discount_code is not valid: check the spelling")
    if found.get("until") and found["until"] < today():
        abort(400, "discount_code has expired")
    if found.get("max_uses") and found["used"] >= found["max_uses"]:
        abort(400, "discount_code has been used up")
    if total < found.get("min_total", 0):
        abort(400, f"discount_code needs a bundle of at least ₹{found['min_total']:,}")
    amount = (round(total * found["value"] / 100) if found["kind"] == "percent"
              else found["value"])
    words = f"{found['value']:g}% off" if found["kind"] == "percent" else "Discount"
    return amount, code, f"{words} with code {code}"


def discount_for(db, code, total, commission, count):
    """(amount, code or "", words): the better of the code and the bundle rule."""
    bundle, bundle_words = bundle_discount(db, total, count)
    best = (bundle, "", bundle_words)
    if code:
        if not isinstance(code, str):
            abort(400, "discount_code must be text")
        coded = code_discount(db, code, total)
        if coded[0] >= bundle:
            best = coded
    amount, code, words = best
    return min(amount, commission), code, words


def use_code(db, code):
    """Count one use, unless the last one has just gone."""
    query = {"_id": code, "active": True}
    found = db.promo_codes.find_one(query)
    if found and found.get("max_uses"):
        query["used"] = {"$lt": found["max_uses"]}
    if not db.promo_codes.update_one(query, {"$inc": {"used": 1}}).matched_count:
        abort(400, "discount_code has just been used up")


def package_offers(db):
    """Codes tied to a package, shown on its card."""
    rows = db.promo_codes.find({"active": True, "package_key": {"$exists": True}})
    offers = {}
    for row in rows:
        if row.get("until") and row["until"] < today():
            continue
        if row.get("max_uses") and row["used"] >= row["max_uses"]:
            continue
        words = (f"{row['value']:g}% off" if row["kind"] == "percent"
                 else f"₹{row['value']:,} off")
        offers[row["package_key"]] = f"{words} with code {row['_id']}"
    return offers


def code_json(row):
    return {"code": row["_id"], "kind": row["kind"], "value": row["value"],
            "used": row["used"], "active": row["active"],
            **{k: row[k] for k in ("until", "max_uses", "min_total", "package_key", "note")
               if row.get(k)}}


def build_code(data):
    code = data.get("code")
    if not isinstance(code, str) or not CODE.fullmatch(code.strip().upper()):
        abort(400, "code must be 3 to 20 letters or digits")
    kind = data.get("kind")
    if kind not in ("percent", "flat"):
        abort(400, "kind must be percent or flat")
    value = data.get("value")
    top = MAX_PERCENT if kind == "percent" else MAX_FLAT
    if type(value) is not int or not 1 <= value <= top:
        abort(400, f"value must be a whole number from 1 to {top}")
    row = {"_id": code.strip().upper(), "kind": kind, "value": value, "used": 0, "active": True,
           "created_at": datetime.now(timezone.utc)}
    if data.get("until"):
        row["until"] = parse_date(data["until"], "until")
    for field in ("max_uses", "min_total"):
        given = data.get(field)
        if given not in (None, "", 0):
            if type(given) is not int or not 1 <= given <= MAX_FLAT * 10:
                abort(400, f"{field} must be a whole number above 0")
            row[field] = given
    package = optional_text(data, "package_key", 40)
    if package:
        row["package_key"] = package
    note = optional_text(data, "note", 120)
    if note:
        row["note"] = note
    return row


def build_pricing(data):
    changes, unset = {}, {}
    if "featured_fee" in data:
        fee = data["featured_fee"]
        if type(fee) is not int or not 0 <= fee <= MAX_FLAT:
            abort(400, "featured_fee must be a whole number of rupees")
        changes["featured_fee"] = fee
    if "refund_rule" in data:
        if data["refund_rule"] is None:  # back to the usual rule
            unset["refund_rule"] = ""
        else:
            changes["refund_rule"] = refunds.build_rule(data["refund_rule"])
    if "bundle_rule" in data:
        rule = data["bundle_rule"]
        if rule is None:
            unset["bundle_rule"] = ""
        else:
            if not isinstance(rule, dict):
                abort(400, "bundle_rule must give min_services and percent")
            count, percent = rule.get("min_services"), rule.get("percent")
            if type(count) is not int or not 2 <= count <= 9:
                abort(400, "min_services must be from 2 to 9")
            if type(percent) not in (int, float) or not 0 < percent <= MAX_PERCENT \
                    or round(percent, 2) != percent:
                abort(400, f"percent must be above 0 and at most {MAX_PERCENT}")
            changes["bundle_rule"] = {"min_services": count, "percent": percent}
    if not changes and not unset:
        abort(400, "nothing to change")
    return {**({"$set": changes} if changes else {}), **({"$unset": unset} if unset else {})}


def register(app, db, limiter, vendor_or_404):
    @app.get("/api/pricing")
    def public_pricing():
        found = pricing(db)
        return jsonify(bundle_rule=found["bundle_rule"], refund_words=found["refund_words"])

    @app.post("/api/discount")
    def check_discount():
        """What a code would take off a bundle, before the family sends it."""
        if not limiter.take(("discount", client_key()), TRIES, 3600):
            abort(429, "too many tries: please try again in an hour")
        data = json_object()
        total, count = data.get("total"), data.get("services")
        if type(total) is not int or total < 0 or type(count) is not int or count < 1:
            abort(400, "total and services must be whole numbers")
        amount, code, words = discount_for(db, data.get("code") or "", total, total, count)
        return jsonify(discount=amount, code=code, words=words)

    def admin_listing():
        rows = db.promo_codes.find().sort("created_at", -1)
        featured = []
        for vendor in db.vendors.find({"featured_log": {"$exists": True}}):
            for entry in vendor["featured_log"]:
                featured.append({"vendor_id": str(vendor["_id"]), "vendor_name": vendor["name"],
                                 "from": entry["from"], "until": entry["until"],
                                 "fee": entry["fee"]})
        featured.sort(key=lambda f: f["from"], reverse=True)
        return jsonify(codes=[code_json(r) for r in rows], **pricing(db), featured=featured)

    @app.get("/api/admin/promos")
    def admin_promos():
        return admin_listing()

    @app.post("/api/admin/promos")
    def admin_add_promo():
        row = build_code(json_object())
        if db.promo_codes.find_one({"_id": row["_id"]}):
            abort(400, "code already exists: choose another")
        db.promo_codes.insert_one(row)
        return admin_listing(), 201

    @app.patch("/api/admin/promos/<code>")
    def admin_switch_promo(code):
        active = json_object().get("active")
        if type(active) is not bool:
            abort(400, "active must be true or false")
        if not db.promo_codes.update_one({"_id": code}, {"$set": {"active": active}}).matched_count:
            abort(404, "code not found")
        return admin_listing()

    @app.patch("/api/admin/pricing")
    def admin_change_pricing():
        db.settings.update_one({"_id": "site"}, build_pricing(json_object()), upsert=True)
        return admin_listing()

    @app.post("/api/admin/vendors/<vendor_id>/featured")
    def admin_feature_vendor(vendor_id):
        vendor = vendor_or_404(vendor_id)
        data = json_object()
        until = parse_date(data.get("until") or "", "until")
        if until < today():
            abort(400, "until cannot be in the past")
        fee = data.get("fee", 0)
        if type(fee) is not int or not 0 <= fee <= MAX_FLAT:
            abort(400, "fee must be a whole number of rupees")
        entry = {"from": today(), "until": until, "fee": fee,
                 "at": datetime.now(timezone.utc)}
        db.vendors.update_one({"_id": vendor["_id"]},
                              {"$set": {"featured_until": until}, "$push": {"featured_log": entry}})
        return admin_listing(), 201

    @app.delete("/api/admin/vendors/<vendor_id>/featured")
    def admin_unfeature_vendor(vendor_id):
        vendor = vendor_or_404(vendor_id)
        db.vendors.update_one({"_id": vendor["_id"]}, {"$unset": {"featured_until": ""}})
        return admin_listing()

