"""Checking a vendor's documents before they are listed.

No document is uploaded or kept: the founder sees them on WhatsApp, by email or in
person and ticks each one off here. What stays is who checked what, and when.
A vendor cannot be approved until their ID proof has been checked.
"""

from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, g, jsonify

from config import today
from forms import json_object, optional_text

DOCUMENTS = {
    "id_proof": "Owner's ID proof (PAN, passport, voter ID, driving licence or masked Aadhaar)",
    "business": "Business proof (shop licence, Udyam or trade licence)",
    "gst": "GST certificate (only if registered for GST)",
    "bank": "Bank proof (cancelled cheque or passbook page)",
}
REQUIRED = ("id_proof",)


def documents_json(row):
    done = row.get("documents", {})
    return [{"key": key, "label": label, **({"checked_by": done[key]["by"],
                                              "checked_on": done[key]["on"],
                                              **({"note": done[key]["note"]}
                                                 if done[key].get("note") else {})}
                                             if key in done else {})}
            for key, label in DOCUMENTS.items()]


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
        entry = {"by": g.get("who") or "Owner", "on": today(),
                 "at": datetime.now(timezone.utc), **({"note": note} if note else {})}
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
