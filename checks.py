"""Checking a vendor's documents before they are listed.

No document is uploaded or kept: the founder sees them on WhatsApp, by email or in
person and ticks each one off here. What stays is who checked what, and when.
A vendor cannot be approved until their ID proof has been checked.

A document that runs out, such as a licence or GST certificate, can carry the
date it expires: the morning email calls it out a month before.
"""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import abort, g, jsonify

from config import today
from forms import json_object, optional_text, parse_date

DOCUMENTS = {
    "id_proof": "Owner's ID proof (PAN, passport, voter ID, driving licence or masked Aadhaar)",
    "business": "Business proof (shop licence, Udyam or trade licence)",
    "gst": "GST certificate (only if registered for GST)",
    "bank": "Bank proof (cancelled cheque or passbook page)",
}
REQUIRED = ("id_proof",)
WARN_DAYS = 30


def documents_json(row):
    done = row.get("documents", {})
    return [{"key": key, "label": label, **({"checked_by": done[key]["by"],
                                              "checked_on": done[key]["on"],
                                              **({"note": done[key]["note"]}
                                                 if done[key].get("note") else {}),
                                              **({"expires": done[key]["expires"]}
                                                 if done[key].get("expires") else {})}
                                             if key in done else {})}
            for key, label in DOCUMENTS.items()]


def running_out(db, day, warn_days=WARN_DAYS):
    """Listed vendors' documents that have run out or will within a month."""
    until = (datetime.fromisoformat(day) + timedelta(days=warn_days)).date().isoformat()
    out = []
    for vendor in db.vendors.find({"hidden": {"$ne": True}, "documents": {"$exists": True}},
                                  {"name": 1, "documents": 1}):
        for key, entry in vendor["documents"].items():
            ends = entry.get("expires")
            if ends and ends <= until and key in DOCUMENTS:
                what = DOCUMENTS[key].split(" (")[0]
                out.append((ends, f"{vendor['name']}: {what} "
                                  + ("ran out on " if ends < day else "runs out on ") + ends))
    return [words for _, words in sorted(out)]


def missing(row):
    return [key for key in REQUIRED if key not in row.get("documents", {})]


def change(collection, row_id, key):
    if key not in DOCUMENTS:
        abort(400, "document must be one of: " + ", ".join(DOCUMENTS))
    data = json_object()
    checked = data.get("checked")
    if type(checked) is not bool:
        abort(400, "checked must be true or false")
    if checked:
        note = optional_text(data, "note", 120)
        expires = data.get("expires")
        expires = parse_date(str(expires), "expires") if expires not in (None, "") else None
        entry = {"by": g.get("who") or "Owner", "on": today(),
                 "at": datetime.now(timezone.utc), **({"note": note} if note else {}),
                 **({"expires": expires} if expires else {})}
        update = {"$set": {f"documents.{key}": entry}}
    else:
        update = {"$unset": {f"documents.{key}": ""}}
    found = ObjectId.is_valid(row_id) and collection.find_one_and_update(
        {"_id": ObjectId(row_id)}, update, return_document=True)
    if not found:
        abort(404, "not found")
    return jsonify(documents=documents_json(found))


def register(app, db):
    @app.put("/api/admin/applications/<application_id>/documents/<key>")
    def admin_check_application_document(application_id, key):
        return change(db.vendor_applications, application_id, key)

    @app.put("/api/admin/vendors/<vendor_id>/documents/<key>")
    def admin_check_vendor_document(vendor_id, key):
        return change(db.vendors, vendor_id, key)
