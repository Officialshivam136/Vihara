"""What the founder can change about the website without touching code: contact
details, banner words, an offer, packages, extra cities, banner photos and the
usual commission.

Kept in the one settings document, except photos, which have their own collection.
"""

import base64
import binascii
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from bson import Binary, ObjectId
from flask import abort, current_app, has_app_context, jsonify, request

import db as database
from cities import CITIES, city_named
from config import today
from forms import (check_email, check_percent, check_phone, json_object, optional_text,
                   parse_date, required_text)

# The packages offered until the founder changes them.
PACKAGES = [
    {"key": "intimate", "name": "Intimate Wedding", "about": "For close family and friends",
     "budget": 400000, "picture": "package-intimate",
     "services": ["photographer", "caterer", "decorator", "makeup"]},
    {"key": "classic", "name": "Classic Wedding", "about": "The full ceremony, with a venue",
     "budget": 800000, "picture": "package-classic",
     "services": ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi",
                  "invites"]},
    {"key": "premium", "name": "Premium Wedding", "about": "A bigger celebration, with music",
     "budget": 1500000, "picture": "package-premium",
     "services": ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi",
                  "invites", "entertainment"]},
    {"key": "royal", "name": "Royal Wedding", "about": "Every service, and a honeymoon",
     "budget": 2500000, "picture": "package-royal",
     "services": ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi",
                  "invites", "entertainment", "honeymoon"]},
    {"key": "ultra", "name": "Ultra Premium Wedding",
     "about": "The grandest of everything, with a honeymoon",
     "budget": 5000000, "picture": "venues",
     "services": ["venue", "photographer", "caterer", "decorator", "makeup", "mehendi",
                  "invites", "entertainment", "honeymoon"]},
]
PICTURES = ("package-intimate", "package-classic", "package-premium", "package-royal",
            "couple", "decor", "decor-2", "venues", "mehendi", "catering")
MAX_PACKAGES = 8

# Words shown on the website. An empty one means the page keeps its own.
SITE_FIELDS = {"phone": 20, "email": 254, "headline": 60, "lead": 140, "about": 160,
               "offer": 160, "offer_until": 10}
MAX_CITIES = 40  # added by the founder

MAX_PHOTOS = 6
MAX_PHOTO_BYTES = 450 * 1024
PHOTO_BODY_BYTES = MAX_PHOTO_BYTES * 4 // 3 + 4096


def saved(db):
    return db.settings.find_one({"_id": "site"}) or {}


def commission_percent(db, usual):
    """The rate for new bookings: the founder's, or the server's setting."""
    value = saved(db).get("commission_percent")
    return usual if value is None else Decimal(str(value))


def added_cities(db=None):
    """Cities the founder added to the built-in list."""
    if db is None:
        if not has_app_context() or "vihara_db" not in current_app.extensions:
            return []
        db = current_app.extensions["vihara_db"]
    return saved(db).get("cities", [])


def packages(db):
    return saved(db).get("packages") or PACKAGES


def photo_url(photo):
    return f"/photos/{photo['_id']}.jpg"


def site(db):
    """What the public pages need."""
    settings = saved(db)
    words = dict(settings.get("site", {}))
    until = words.pop("offer_until", "")
    if until and until < today():
        words.pop("offer", None)
    elif until and words.get("offer"):
        words["offer_until"] = until
    photos = db.photos.find({}, {"_id": 1}).sort("created_at", 1)
    import growth  # here: growth needs nothing from this module
    offers = growth.package_offers(db)
    packs = [{**pack, **({"offer": offers[pack["key"]]} if pack.get("key") in offers else {})}
             for pack in settings.get("packages") or PACKAGES]
    return {**words, "packages": packs, "photos": [photo_url(p) for p in photos],
            **({"bundle_rule": settings["bundle_rule"]} if settings.get("bundle_rule") else {})}


def build_site(given):
    if not isinstance(given, dict):
        abort(400, "site must be the website details")
    kept = {}
    for name, longest in SITE_FIELDS.items():
        value = optional_text(given, name, longest)
        if value:
            kept[name] = value
    if "phone" in kept:
        check_phone(kept["phone"], "phone")
    if "email" in kept:
        check_email(kept, "email")
    if "offer_until" in kept:
        parse_date(kept["offer_until"], "offer_until")
    return kept


def build_packages(value):
    """The whole list of packages. A package keeps its key when edited."""
    if not isinstance(value, list) or not all(isinstance(p, dict) for p in value):
        abort(400, "packages must be a list")
    if not 1 <= len(value) <= MAX_PACKAGES:
        abort(400, f"packages must number from 1 to {MAX_PACKAGES}")
    chosen, keys, names = [], set(), set()
    for given in value:
        name = required_text(given, "name", 40)
        if name.casefold() in names:
            abort(400, f"packages lists {name} twice")
        names.add(name.casefold())
        about = required_text(given, "about", 80)
        budget = given.get("budget")
        if type(budget) is not int or not 0 < budget <= 10**9:
            abort(400, f"budget of {name} must be a whole number of rupees above 0")
        services = given.get("services")
        if (not isinstance(services, list) or not services
                or not all(s in database.CATEGORIES for s in services)):
            abort(400, f"services of {name} must list at least one category")
        picture = given.get("picture")
        if picture not in PICTURES:
            abort(400, "picture must be one of: " + ", ".join(PICTURES))
        key = given.get("key")
        if not (isinstance(key, str) and re.fullmatch(r"[a-z]{1,30}", key) and key not in keys):
            key = re.sub(r"[^a-z]", "", name.lower())[:24] or "package"
            while key in keys:
                key = (key + secrets.choice("abcdefghjkmnpqrstuvwxyz"))[:30]
        keys.add(key)
        chosen.append({"key": key, "name": name, "about": about, "budget": budget,
                       "picture": picture,
                       "services": [c for c in database.CATEGORIES if c in services]})
    return chosen


def build_cities(db, value):
    """The cities added to the built-in ones."""
    if not isinstance(value, list) or len(value) > MAX_CITIES:
        abort(400, f"cities must be a list of at most {MAX_CITIES} names")
    chosen = []
    for entry in value:
        name = " ".join(entry.split()) if isinstance(entry, str) else ""
        if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,39}", name):
            abort(400, "cities must be names of 2 to 40 letters")
        if city_named(name):
            abort(400, f"{city_named(name)} is already on the list")
        if name.casefold() in {c.casefold() for c in chosen}:
            abort(400, f"cities lists {name} twice")
        chosen.append(name)
    for old in added_cities(db):
        if old.casefold() not in {c.casefold() for c in chosen}:
            used = {"$or": [{"city": old}, {"serves": old}]}
            if db.vendors.find_one(used) or db.vendor_applications.find_one(used):
                abort(400, f"{old} cannot be removed: a vendor there is listed or waiting")
    return chosen


def read_photo(data):
    """The bytes of an uploaded JPEG."""
    text = data.get("data")
    if not isinstance(text, str):
        abort(400, "data must be a JPEG picture")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        abort(400, "data must be a JPEG picture")
    if not raw.startswith(b"\xff\xd8\xff") or not raw.rstrip(b"\0").endswith(b"\xff\xd9"):
        abort(400, "data must be a JPEG picture")
    if len(raw) > MAX_PHOTO_BYTES:
        abort(400, f"the picture must be under {MAX_PHOTO_BYTES // 1024} KB")
    return raw


def register(app, db, usual_percent):
    app.extensions["vihara_db"] = db

    @app.get("/api/site")
    def public_site():
        return jsonify(site(db))

    @app.get("/photos/<photo_id>.jpg")
    def banner_photo(photo_id):
        photo = None
        if ObjectId.is_valid(photo_id):
            photo = db.photos.find_one({"_id": ObjectId(photo_id)})
        if photo is None:
            abort(404, "photo not found")
        response = app.response_class(bytes(photo["data"]), mimetype="image/jpeg")
        # A photo never changes: a new one gets a new address.
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    def content_json():
        settings = saved(db)
        photos = db.photos.find({}, {"_id": 1}).sort("created_at", 1)
        return jsonify(
            site=settings.get("site", {}),
            packages=settings.get("packages") or PACKAGES,
            pictures=list(PICTURES),
            cities=settings.get("cities", []),
            built_in_cities=len(CITIES),
            photos=[{"id": str(p["_id"]), "url": photo_url(p)} for p in photos],
            commission_percent=float(commission_percent(db, usual_percent)),
        )

    @app.get("/api/admin/content")
    def admin_content():
        return content_json()

    @app.patch("/api/admin/content")
    def admin_change_content():
        data = json_object()
        changes = {}
        if "site" in data:
            changes["site"] = build_site(data["site"])
        if "packages" in data:
            changes["packages"] = build_packages(data["packages"])
        if "cities" in data:
            changes["cities"] = build_cities(db, data["cities"])
        if "commission_percent" in data:
            changes["commission_percent"] = check_percent(data["commission_percent"])
        if not changes:
            abort(400, "give at least one of site, packages, cities, commission_percent")
        db.settings.update_one({"_id": "site"}, {"$set": changes}, upsert=True)
        return content_json()

    @app.post("/api/admin/photos")
    def admin_add_photo():
        # Pictures are bigger than anything else the site accepts.
        request.max_content_length = PHOTO_BODY_BYTES
        raw = read_photo(json_object())
        if db.photos.count_documents({}) >= MAX_PHOTOS:
            abort(400, f"at most {MAX_PHOTOS} photos: remove one first")
        db.photos.insert_one({"data": Binary(raw), "created_at": datetime.now(timezone.utc)})
        return content_json(), 201

    @app.delete("/api/admin/photos/<photo_id>")
    def admin_delete_photo(photo_id):
        if (not ObjectId.is_valid(photo_id)
                or not db.photos.delete_one({"_id": ObjectId(photo_id)}).deleted_count):
            abort(404, "photo not found")
        return content_json()
