"""Samples of a vendor's own work: photos they upload and a Google Drive link.

Vendors add them when they register; the founder can add or remove them later.
Families see them once the vendor is listed. A photo has a long random name, so
the photos of someone still waiting for approval cannot be guessed.
"""

import base64
import binascii
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlsplit

from bson import Binary
from flask import abort, request

from forms import check_storable, json_object

MAX_WORK_PHOTOS = 6
MAX_WORK_PHOTO_BYTES = 320 * 1024
# A registration may carry every photo at once, sent as base64 text.
WORK_BODY_BYTES = MAX_WORK_PHOTOS * (MAX_WORK_PHOTO_BYTES * 4 // 3 + 64) + 64 * 1024
DRIVE_HOSTS = ("drive.google.com", "docs.google.com", "photos.google.com", "photos.app.goo.gl")
PHOTO_NAME = re.compile(r"[A-Za-z0-9_-]{22}")


def check_drive(link):
    """A Google Drive (or Google Photos) folder or file, nothing else."""
    link = link.strip() if isinstance(link, str) else ""
    try:
        parts = urlsplit(link)
    except ValueError:
        parts = None
    if (len(link) > 500 or parts is None or parts.scheme != "https" or parts.username
            or parts.password or parts.port or (parts.hostname or "") not in DRIVE_HOSTS
            or re.search(r"\s", link)):
        abort(400, "drive_url must be a Google Drive link starting with https://drive.google.com/")
    check_storable(link, "drive_url")
    return link


def read_photo(text):
    """The bytes of one uploaded JPEG, sent as base64."""
    if not isinstance(text, str):
        abort(400, "each work photo must be a JPEG picture")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        abort(400, "each work photo must be a JPEG picture")
    if not raw.startswith(b"\xff\xd8\xff") or not raw.rstrip(b"\0").endswith(b"\xff\xd9"):
        abort(400, "each work photo must be a JPEG picture")
    if len(raw) > MAX_WORK_PHOTO_BYTES:
        abort(400, f"each work photo must be under {MAX_WORK_PHOTO_BYTES // 1024} KB")
    return raw


def read_photos(data):
    """The photos sent with a registration, checked. They need the rights box."""
    given = data.get("work_photos")
    if given in (None, []):
        return []
    if not isinstance(given, list) or len(given) > MAX_WORK_PHOTOS:
        abort(400, f"work_photos must be a list of at most {MAX_WORK_PHOTOS} pictures")
    if data.get("photo_rights") is not True:
        abort(400, "photo_rights is required: confirm the photos are your own work "
                   "and the people in them agreed")
    return [read_photo(text) for text in given]


def store(db, raws, **owner):
    """Save the photos for an application or a vendor. Their names, in order."""
    now = datetime.now(timezone.utc)
    names = [secrets.token_urlsafe(16) for _ in raws]
    if raws:
        db.work_photos.insert_many([{"_id": name, "data": Binary(raw), "created_at": now, **owner}
                                    for name, raw in zip(names, raws)])
    return names


def urls(names):
    return [f"/work/{name}.jpg" for name in names or []]


def hand_over(db, application, vendor_id):
    """The photos of an approved application now belong to the vendor."""
    names = application.get("work_photos") or []
    if names:
        db.work_photos.update_many({"_id": {"$in": names}},
                                   {"$set": {"vendor_id": vendor_id},
                                    "$unset": {"application_id": ""}})


def forget(db, names):
    if names:
        db.work_photos.delete_many({"_id": {"$in": list(names)}})


def register(app, db, vendor_or_404):
    @app.get("/work/<name>.jpg")
    def work_photo(name):
        photo = db.work_photos.find_one({"_id": name}) if PHOTO_NAME.fullmatch(name) else None
        if photo is None:
            abort(404, "photo not found")
        response = app.response_class(bytes(photo["data"]), mimetype="image/jpeg")
        # A photo never changes: a new one gets a new name.
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    @app.post("/api/admin/vendors/<vendor_id>/work-photos")
    def admin_add_work_photo(vendor_id):
        request.max_content_length = MAX_WORK_PHOTO_BYTES * 4 // 3 + 4096
        vendor = vendor_or_404(vendor_id)
        raw = read_photo(json_object().get("data"))
        names = vendor.get("work_photos") or []
        if len(names) >= MAX_WORK_PHOTOS:
            abort(400, f"at most {MAX_WORK_PHOTOS} photos: remove one first")
        [name] = store(db, [raw], vendor_id=vendor["_id"])
        db.vendors.update_one({"_id": vendor["_id"]}, {"$push": {"work_photos": name}})
        return {"work_photos": urls([*names, name])}, 201

    @app.delete("/api/admin/vendors/<vendor_id>/work-photos/<name>")
    def admin_remove_work_photo(vendor_id, name):
        vendor = vendor_or_404(vendor_id)
        names = vendor.get("work_photos") or []
        if name not in names:
            abort(404, "photo not found")
        db.vendors.update_one({"_id": vendor["_id"]}, {"$pull": {"work_photos": name}})
        forget(db, [name])
        return {"work_photos": urls([n for n in names if n != name])}
