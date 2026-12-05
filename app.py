"""Vihara: Flask app, routes and business rules."""

import hmac
import mimetypes
import os
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from bson import ObjectId
from flask import Flask, abort, jsonify, render_template, request, send_from_directory
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError
from pymongo.uri_parser import parse_uri
from werkzeug.exceptions import HTTPException

import accounts
import db as database
import housekeeping
import mailer as mail
import otp
from cities import BEYOND_CITIES, CITIES, MAIN_CITIES, OTHER_CITIES, city_named
from config import IST, ROOT, load_env_file, today, whole_number
from invoices import KIND_FOR_STATUS, invoice_email
from security import (RateLimiter, SharedRateLimiter, admin_login_from_env, client_key,
                      init_security)

# Windows does not know this file type by itself.
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Change this date whenever templates/privacy.html changes in substance.
NOTICE_VERSION = "2026-12-05-4"
BACKUP_DAYS = 30
STATIC = ROOT / "static"

# One-time codes. Each one sent costs money, so these are tight.
CODES_PER_ADDRESS = 10  # an hour
CODES_PER_PHONE = 3  # an hour
CHECKS_PER_ADDRESS = 30  # an hour
CHECKS_PER_PHONE = 10  # an hour
EMAILS_PER_ADDRESSEE = 5  # a day: nobody's inbox can be filled by typing their address

TOO_MANY = "too many requests from your connection: please try again in an hour"
ACCOUNT_LOOKS_PER_HOUR = 60
MY_BOOKINGS_SHOWN = 50
WRONG_KEY_LIMIT = 10
WRONG_KEY_WINDOW = 15 * 60

# Dates further off are mistakes or abuse. Names and phones are kept until after
# the wedding date, so without a limit they could be kept for ever.
MAX_DAYS_AHEAD = 3 * 365 + 1
MAX_HONEYMOON_DAYS_AFTER = 365
MAX_GUESTS = 100_000

# Vendors registering themselves. Each application waits for the founder, so
# these keep the waiting list from being flooded.
APPLICATIONS_PER_ADDRESS = 5  # an hour
APPLICATIONS_PER_PHONE = 5  # waiting at once: one business may offer several services
APPLICATIONS_WAITING = 500
MAX_ABOUT = 500

# Characters that can reorder the text around them on screen.
DIRECTION_OVERRIDES = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))}

# Long enough that it cannot be guessed by trying keys one after another.
MIN_ADMIN_KEY_LENGTH = 16


def create_app(db=None, commission_percent=None, admin_key=None):
    """Build the app. Tests pass their own database; otherwise use the config."""
    # Static files get an ordinary route below: some hosts treat Flask's own
    # static folder specially.
    app = Flask(__name__, static_folder=None)
    app.json.sort_keys = False
    init_security(app)  # first, so the HTTPS check runs before anything else

    if commission_percent is None:
        commission_percent = os.environ.get("COMMISSION_PERCENT", "10")
    percent = parse_percent(commission_percent)

    if admin_key is None:
        admin_key = os.environ.get("ADMIN_KEY", "")
    if admin_key and len(admin_key) < MIN_ADMIN_KEY_LENGTH:
        raise ValueError(
            f"ADMIN_KEY must be at least {MIN_ADMIN_KEY_LENGTH} characters"
        )
    admin_login = admin_login_from_env(admin_key)
    if not admin_key and not admin_login:
        app.logger.warning("ADMIN_KEY is not set: admin routes will refuse everyone")

    expiry_days = whole_number("PENDING_EXPIRY_DAYS", 7)  # 0: never lapse
    retention_months = whole_number("RETENTION_MONTHS", 12, minimum=1)
    limits = {
        "bookings": whole_number("BOOKINGS_PER_HOUR", 10, minimum=1),
        "per_phone": whole_number("PENDING_PER_PHONE", 3, minimum=1),
    }

    online = os.environ.get("TRUST_PROXY", "").strip() == "1"
    phone_check = otp.from_env(online)
    if online and not app.config["TRUSTED_HOSTS"]:
        raise ValueError("ALLOWED_HOSTS must be set when online: your domain name")
    business = {
        "name": os.environ.get("BUSINESS_NAME", "").strip() or "Vihara",
        "contact": os.environ.get("PRIVACY_CONTACT", "").strip(),
    }
    if online and not business["contact"]:
        raise ValueError("PRIVACY_CONTACT must be set: families need a way to reach you")
    mailer = mail.from_env(online, business["name"])
    sign_in_service = accounts.from_env()
    if sign_in_service and mailer is None:
        # Bookings only keep an email address when we send mail to it.
        raise ValueError("customer sign-in needs email set up: see set_email.py")
    # Where the links in emails point. Never taken from the request, which the
    # sender controls.
    site = os.environ.get("SITE_URL", "").strip().rstrip("/")
    if not site:
        hosts = app.config["TRUSTED_HOSTS"]
        site = f"https://{hosts[0]}" if online else "http://127.0.0.1:5000"

    if db is None:
        uri = os.environ.get("MONGODB_URI", database.DEFAULT_URI)
        if online and not parse_uri(uri)["username"]:
            raise ValueError("MONGODB_URI needs a username and password when online")
        db = database.get_database()
    database.init_db(db)
    housekeeping.run(db, retention_months)

    # Vercel (and SHARED_LIMITS=1) means several copies of the app: count in the
    # database. Otherwise in memory.
    shared = bool(os.environ.get("VERCEL")) or os.environ.get("SHARED_LIMITS") == "1"
    if shared:
        secret = os.environ.get("OTP_SECRET") or admin_key or "wedding-bundle"
        limiter = SharedRateLimiter(db.rate_limits, secret)
    else:
        limiter = RateLimiter()

    @app.before_request
    def keep_house():
        if request.path.startswith("/api/"):
            housekeeping.run(db, retention_months)

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.get("/static/<path:filename>")
    def static_file(filename):
        return send_from_directory(STATIC, filename)

    @app.get("/")
    @app.get("/app")  # where the installed phone app starts
    def home():
        return send_from_directory(STATIC, "index.html")

    @app.get("/sw.js")
    def service_worker():
        # Served from the top level, so that it covers both apps' pages.
        return send_from_directory(STATIC, "sw.js")

    @app.get("/admin")
    def admin_page():
        # The page holds no data: everything it shows needs the admin key.
        return send_from_directory(STATIC, "admin.html")

    @app.get("/credits")
    def photo_credits():
        # The photo licences ask for the authors to be named.
        return send_from_directory(STATIC, "credits.html")

    @app.get("/privacy")
    def privacy_notice():
        return render_template(
            "privacy.html",
            business=business,
            expiry_days=expiry_days,
            retention_months=retention_months,
            backup_days=BACKUP_DAYS,
            version=NOTICE_VERSION,
            phone_check=phone_check is not None,
            whatsapp=phone_check is not None and "whatsapp" in phone_check.channels,
            shared_limits=shared,
            application_days=housekeeping.APPLICATION_DAYS,
            email=mailer is not None,
            accounts=sign_in_service is not None,
        )

    @app.get("/api/settings")
    def settings():
        sign_in = {"admin_login": True} if admin_login else {}
        if sign_in_service:  # both values are meant to be public
            sign_in["accounts"] = {"publishable_key": sign_in_service.publishable_key,
                                   "host": sign_in_service.host}
        # Said only when it is not the usual SMS, so the page can offer the choice.
        if phone_check is not None and phone_check.channels != ("sms",):
            sign_in["code_channels"] = list(phone_check.channels)
        return jsonify(phone_check=phone_check is not None, email=mailer is not None,
                       commission_percent=float(percent), **sign_in)

    @app.get("/api/cities")
    def list_cities():
        return jsonify(main=list(MAIN_CITIES), other=list(OTHER_CITIES),
                       beyond=list(BEYOND_CITIES))

    if phone_check is not None:
        register_phone_check_routes(app, phone_check, limiter)

    @app.get("/api/categories")
    def list_categories():
        return jsonify(categories=list(database.CATEGORIES))

    @app.get("/api/vendors")
    def list_vendors():
        # sorted by rating within each category
        order = [("category", 1), ("rating", -1), ("name", 1)]
        query = vendor_filter(request.args)
        query["hidden"] = {"$ne": True}
        day = request.args.get("date", "").strip()
        if day:
            busy = unavailable_vendor_ids(db, parse_date(day, "date"))
            query["_id"] = {"$nin": list(busy)}
        vendors = db.vendors.find(query).sort(order)
        return jsonify(vendors=[vendor_json(vendor) for vendor in vendors])

    @app.post("/api/bookings")
    def create_booking():
        # Other websites can send plain forms from a family's browser: refuse
        # those before they count against the family's limit.
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        client = client_key()
        # Generous, so a family can correct typing mistakes.
        if not limiter.take(("tries", client), limits["bookings"] * 6, 3600):
            abort(429, TOO_MANY)
        # Counted before saving, so parallel requests cannot slip past.
        if not limiter.take(("saved", client), limits["bookings"], 3600):
            abort(429, TOO_MANY)
        try:
            return save_booking()
        except Exception:
            limiter.give_back(("saved", client))
            raise

    def email_invoice(booking):
        """Send the email that fits the booking's status. True if it went.

        Never raises: a booking must not fail because a mail server did.
        """
        kind = KIND_FOR_STATUS.get(booking["status"])
        address = booking.get("customer_email")
        if mailer is None or kind is None or not address:
            return False
        counted = [("mail", mail.inbox_of(address)), ("mail-all",)]
        if not limiter.take(counted[0], EMAILS_PER_ADDRESSEE, 86400):
            return False
        if not limiter.take(counted[1], mailer.daily_limit, 86400):
            limiter.give_back(counted[0])
            app.logger.warning("EMAIL_DAILY_LIMIT reached: no more emails today")
            return False
        try:
            view = booking_json(booking, vendors_for(db, [booking]))
            mailer.send(address, *invoice_email(
                kind, view, booking["customer_name"], business, site))
        except Exception as error:  # the booking itself is already saved
            for key in counted:  # nothing went, so nothing to count
                limiter.give_back(key)
            # A MailError names only the kind of failure; others might quote details.
            reason = error if isinstance(error, mail.MailError) else type(error).__name__
            app.logger.error("email for a booking was not sent: %s", reason)
            return False
        sent = {"emailed_at": datetime.now(timezone.utc), "emailed_kind": kind}
        db.bookings.update_one({"_id": booking["_id"]}, {"$set": sent})
        booking.update(sent)
        return True

    def save_booking():
        booking = build_booking(
            db, json_object(), percent, limits["per_phone"], phone_check,
            email_required=mailer is not None,
        )
        if expiry_days:
            booking["expires_at"] = booking["created_at"] + timedelta(days=expiry_days)
        try:
            db.bookings.insert_one(booking)
        except DuplicateKeyError as error:
            # Another request took a vendor after our availability check.
            taken = (error.details or {}).get("keyValue", {})
            if "items.vendor_id" not in taken:
                raise
            vendor = db.vendors.find_one({"_id": taken["items.vendor_id"]})
            abort_unavailable(vendor, taken["items.service_date"])
        # Requests sent at the same moment all pass the first count: count again.
        waiting = {"phone_key": booking["phone_key"], "status": "pending"}
        if db.bookings.count_documents(waiting) > limits["per_phone"]:
            db.bookings.delete_one({"_id": booking["_id"]})
            abort_too_many_waiting(limits["per_phone"])
        # A date may have been blocked while we were saving: check once more.
        blocked = blocked_item(db, booking["items"])
        if blocked:
            db.bookings.delete_one({"_id": booking["_id"]})
            vendor = db.vendors.find_one({"_id": blocked["vendor_id"]})
            abort_unavailable(vendor, blocked["service_date"])
        email_invoice(booking)
        return jsonify(booking_json(booking, vendors_for(db, [booking]))), 201

    @app.post("/api/vendor-applications")
    def apply_as_vendor():
        # As for bookings: plain forms from other websites are not counted.
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        client = client_key()
        if not limiter.take(("apply-tries", client), APPLICATIONS_PER_ADDRESS * 8, 3600):
            abort(429, TOO_MANY)
        if not limiter.take(("applied", client), APPLICATIONS_PER_ADDRESS, 3600):
            abort(429, TOO_MANY)
        try:
            return save_application()
        except Exception:
            limiter.give_back(("applied", client))
            raise

    def save_application():
        application = build_application(db, json_object(), percent, phone_check)
        db.vendor_applications.insert_one(application)
        return jsonify(received=True, business=application["name"],
                       reference=str(application["_id"])), 201

    @app.get("/api/bookings/<booking_id>")
    def get_booking(booking_id):
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        return jsonify(booking_json(booking, vendors_for(db, [booking])))

    if sign_in_service:
        origins = {site}
        if online:
            origins |= {f"https://{host}" for host in app.config["TRUSTED_HOSTS"]}
        register_account_routes(app, db, sign_in_service, limiter, origins, online)

    register_admin_routes(app, db, admin_key, limiter, expiry_days, admin_login,
                          email_invoice if mailer else None)
    return app


def register_account_routes(app, db, service, limiter, origins, online):
    """The signed-in page, and the one call that needs a Clerk session."""
    @app.get("/account")
    def account_page():
        response = app.make_response(render_template("account.html"))
        response.headers["Content-Security-Policy"] = service.content_security_policy()
        # Clerk's robot check needs to know which site is asking, but no more.
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.get("/api/my/bookings")
    def my_bookings():
        # Each call asks Clerk's servers, so they are counted.
        if not limiter.take(("account", client_key()), ACCOUNT_LOOKS_PER_HOUR, 3600):
            abort(429, TOO_MANY)
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not token or len(token) > 4096:
            abort(401, "please sign in")
        # On this computer the page may be opened as 127.0.0.1 or localhost.
        allowed = origins if online else origins | {request.host_url.rstrip("/")}
        try:
            emails = service.verified_emails(service.user_id(token, allowed))
        except accounts.NotSignedIn:
            abort(401, "please sign in again")
        except accounts.ClerkDown as error:
            app.logger.warning("sign-in check failed: %s", error)
            abort(503, "we could not check your sign-in just now: please try again")
        found = []
        if emails:
            found = list(db.bookings.find({"customer_email": {"$in": emails}})
                         .collation({"locale": "en", "strength": 2})  # ignore capitals
                         .sort("created_at", -1).limit(MY_BOOKINGS_SHOWN))
        vendors = vendors_for(db, found)
        return jsonify(emails=emails,
                       bookings=[booking_json(booking, vendors) for booking in found])


def register_phone_check_routes(app, phone_check, limiter):
    def number_from(data):
        number = phone_check.international(data.get("customer_phone"))
        if number is None:
            abort(400, "customer_phone must be a mobile number we can send a code to")
        return number

    def take_all(counts):
        """Count against every limit, or against none if one is already full."""
        taken = []
        for key, limit, window, message in counts:
            if not limiter.take(key, limit, window):
                for earlier in taken:
                    limiter.give_back(earlier)
                abort(429, message)
            taken.append(key)
        return taken

    def sms_failed(error, channel="sms"):
        app.logger.error("%s", error)  # holds no phone number
        if channel == "whatsapp":
            other = ", or choose SMS" if "sms" in phone_check.channels else ""
            abort(503, f"we could not send the code on WhatsApp: please try again{other}")
        abort(503, "we could not reach the SMS service: please try again shortly")

    @app.post("/api/otp/send")
    def send_code():
        # As for bookings: other websites' plain forms are refused before counting.
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        data = json_object()
        number = number_from(data)
        channel = data.get("channel", phone_check.channels[0])
        if channel not in phone_check.channels:
            abort(400, "channel must be one of: " + ", ".join(phone_check.channels))
        wait = "too many codes requested: please try again in an hour"
        taken = take_all([
            (("code-address", client_key()), CODES_PER_ADDRESS, 3600, wait),
            (("code-phone", number), CODES_PER_PHONE, 3600, wait),
            (("code-all",), phone_check.daily_limit, 86400,
             "we cannot send more codes today: please try again tomorrow"),
        ])
        try:
            phone_check.sender.send(number, channel)
        except otp.OtpError as error:
            for key in taken:
                limiter.give_back(key)
            sms_failed(error, channel)
        return jsonify(sent=True)

    @app.post("/api/otp/verify")
    def verify_code():
        if not request.is_json:
            abort(400, "request body must be a JSON object")
        data = json_object()
        number = number_from(data)
        code = data.get("code")
        code = code.strip() if isinstance(code, str) else ""
        if not re.fullmatch(otp.CODE_PATTERN, code):
            abort(400, "code must be the digits we sent you")
        wait = "too many tries: please try again in an hour"
        take_all([
            (("check-address", client_key()), CHECKS_PER_ADDRESS, 3600, wait),
            (("check-phone", number), CHECKS_PER_PHONE, 3600, wait),
        ])
        try:
            correct = phone_check.sender.check(number, code)
        except otp.OtpError as error:
            sms_failed(error)
        if not correct:
            abort(400, "code is wrong or has expired")
        return jsonify(phone_token=phone_check.issue_token(number))


def register_admin_routes(app, db, admin_key, limiter, expiry_days, admin_login,
                          email_invoice=None):
    @app.before_request
    def require_admin_key():
        # Checked by path, so no /api/admin/ route can be added without it.
        if not request.path.startswith("/api/admin"):
            return
        # Every attempt counts until the key proves right, to stop guessing.
        given = request.headers.get("X-Admin-Key", "")
        # No key is not a guess. Counting it would let any website the founder
        # visits lock them out of their own admin page.
        if not given:
            abort(401, "admin key is missing or wrong")
        attempts = ("wrong-key", client_key())
        if not limiter.take(attempts, WRONG_KEY_LIMIT, WRONG_KEY_WINDOW):
            abort(429, "too many wrong keys: try again in 15 minutes")
        key_is_right = bool(admin_key) and hmac.compare_digest(
            given.encode(), admin_key.encode()
        )
        # The same header carries the session of someone who signed in.
        if not key_is_right and not (admin_login and admin_login.accepts(given)):
            abort(401, "admin key is missing or wrong")
        limiter.give_back(attempts)

    if admin_login:
        # Not under /api/admin: it is how a caller gets past that check.
        @app.post("/api/login")
        def sign_in():
            # Other websites can send plain forms from the founder's browser:
            # refuse those before they count towards the lockout.
            if not request.is_json:
                abort(400, "request body must be a JSON object")
            data = json_object()
            # Shares the count of wrong keys, so neither can be guessed freely.
            attempts = ("wrong-key", client_key())
            if not limiter.take(attempts, WRONG_KEY_LIMIT, WRONG_KEY_WINDOW):
                abort(429, "too many wrong tries: try again in 15 minutes")
            if not admin_login.password_is_right(data.get("username"), data.get("password")):
                abort(401, "username or password is wrong")
            limiter.give_back(attempts)
            return jsonify(session=admin_login.issue())

    @app.get("/api/admin/bookings")
    def admin_list_bookings():
        query = {}
        status = request.args.get("status", "").strip()
        if status:
            query["status"] = check_status(status)
        bookings = list(db.bookings.find(query).sort("created_at", -1))
        vendors = vendors_for(db, bookings)
        return jsonify(
            bookings=[admin_booking_json(b, vendors) for b in bookings],
            # always across all bookings, whatever the status filter
            commission_by_month=commission_by_month(db),
        )

    @app.post("/api/admin/bookings/<booking_id>/status")
    def admin_change_status(booking_id):
        status = check_status(json_object().get("status"))
        before = db.bookings.find_one({"_id": booking_id}, {"status": 1})
        booking = change_status(db, booking_id, status, expiry_days)
        extra = {}
        newly_confirmed = status == "confirmed" and before["status"] != "confirmed"
        if newly_confirmed and email_invoice and booking.get("customer_email"):
            extra["email_sent"] = email_invoice(booking)
        return jsonify({**admin_booking_json(booking, vendors_for(db, [booking])), **extra})

    @app.post("/api/admin/bookings/<booking_id>/email")
    def admin_email_invoice(booking_id):
        """Send it again, for a family who did not get it."""
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        if email_invoice is None:
            abort(400, "email is not set up: see set_email.py")
        if not booking.get("customer_email"):
            abort(400, "this booking has no email address")
        if booking["status"] not in KIND_FOR_STATUS:
            abort(400, "a cancelled booking has no invoice")
        if not email_invoice(booking):
            abort(502, "the email was not sent: check the mail settings, "
                       "or try again tomorrow if it was sent several times today")
        return jsonify(admin_booking_json(booking, vendors_for(db, [booking])))

    @app.post("/api/admin/bookings/<booking_id>/erase")
    def admin_erase_booking(booking_id):
        """For a family who asks for their details to be deleted."""
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        if booking["status"] in ("pending", "confirmed"):
            abort(400, "cancel or complete the booking before erasing the details")
        housekeeping.erase(db, {"_id": booking_id, "erased_at": None})
        booking = db.bookings.find_one({"_id": booking_id})
        return jsonify(admin_booking_json(booking, vendors_for(db, [booking])))

    @app.get("/api/admin/applications")
    def admin_list_applications():
        waiting = db.vendor_applications.find().sort("created_at", 1)
        return jsonify(applications=[application_json(a) for a in waiting])

    def application_or_404(application_id):
        found = None
        if ObjectId.is_valid(application_id):
            found = db.vendor_applications.find_one({"_id": ObjectId(application_id)})
        if found is None:
            abort(404, "application not found")
        return found

    @app.post("/api/admin/applications/<application_id>/approve")
    def admin_approve_application(application_id):
        """List the vendor. The application is then no longer kept."""
        application = application_or_404(application_id)
        rating = json_object().get("rating", 0)  # 0: not rated yet
        fields = ("name", "category", "city", "serves", "price", "portfolio_url",
                  "about", "contact_name", "phone", "email")
        vendor = build_vendor(
            {**{k: application[k] for k in fields if k in application}, "rating": rating}
        )
        try:
            db.vendors.insert_one(vendor)
        except DuplicateKeyError:
            abort_already_listed(vendor)
        db.vendor_applications.delete_one({"_id": application["_id"]})
        return jsonify(admin_vendor_json(vendor)), 201

    @app.delete("/api/admin/applications/<application_id>")
    def admin_reject_application(application_id):
        """Turn it down: the applicant's details are deleted."""
        application = application_or_404(application_id)
        db.vendor_applications.delete_one({"_id": application["_id"]})
        return jsonify(rejected=True)

    @app.post("/api/admin/vendors")
    def admin_add_vendor():
        vendor = build_vendor(json_object())
        try:
            db.vendors.insert_one(vendor)
        except DuplicateKeyError:
            abort_already_listed(vendor)
        return jsonify(vendor_json(vendor)), 201

    def vendor_or_404(vendor_id):
        vendor = None
        if ObjectId.is_valid(vendor_id):
            vendor = db.vendors.find_one({"_id": ObjectId(vendor_id)})
        if vendor is None:
            abort(404, "vendor not found")
        return vendor

    def blackouts_json(vendor):
        """The vendor's blocked dates from today onwards."""
        upcoming = db.vendor_blackouts.find(
            {"vendor_id": vendor["_id"], "blocked_date": {"$gte": today()}}
        ).sort("blocked_date", 1)
        return jsonify(
            vendor_id=str(vendor["_id"]),
            blocked_dates=[row["blocked_date"] for row in upcoming],
        )

    @app.get("/api/admin/vendors")
    def admin_list_vendors():
        """Every vendor, including hidden ones."""
        order = [("category", 1), ("name", 1)]
        return jsonify(
            vendors=[admin_vendor_json(v) for v in db.vendors.find().sort(order)]
        )

    @app.patch("/api/admin/vendors/<vendor_id>")
    def admin_edit_vendor(vendor_id):
        vendor = vendor_or_404(vendor_id)
        update = vendor_changes(json_object(), vendor)
        db.vendors.update_one({"_id": vendor["_id"]}, update)
        return jsonify(admin_vendor_json(db.vendors.find_one({"_id": vendor["_id"]})))

    @app.get("/api/admin/vendors/<vendor_id>/blackouts")
    def admin_list_blackouts(vendor_id):
        return blackouts_json(vendor_or_404(vendor_id))

    @app.post("/api/admin/vendors/<vendor_id>/blackouts")
    def admin_block_dates(vendor_id):
        vendor = vendor_or_404(vendor_id)
        block_dates(db, vendor, parse_blackout_dates(json_object().get("dates")))
        return blackouts_json(vendor)

    @app.delete("/api/admin/vendors/<vendor_id>/blackouts/<day>")
    def admin_unblock_date(vendor_id, day):
        vendor = vendor_or_404(vendor_id)
        blackout = {"vendor_id": vendor["_id"], "blocked_date": parse_date(day, "date")}
        if db.vendor_blackouts.delete_one(blackout).deleted_count == 0:
            abort(404, f"{vendor['name']} has not blocked {day}")
        return blackouts_json(vendor)


def vendor_filter(args):
    """Turn query parameters into a MongoDB filter. Blank values are ignored."""
    query = {}

    city = args.get("city", "").strip()
    if city:
        # Older records have no list of cities served: they serve their own.
        query["$or"] = [{"serves": city}, {"serves": {"$exists": False}, "city": city}]

    category = args.get("category", "").strip()
    if category:
        if category not in database.CATEGORIES:
            abort(400, "category must be one of: " + ", ".join(database.CATEGORIES))
        query["category"] = category

    max_price = args.get("max_price", "").strip()
    if max_price:
        # At most 12 digits, so the number always fits in a MongoDB integer.
        if not re.fullmatch(r"[0-9]{1,12}", max_price):
            abort(400, "max_price must be a whole number of rupees")
        query["price"] = {"$lte": int(max_price)}

    return query


def parse_date(value, field):
    """Check that value is a real "YYYY-MM-DD" date and return it unchanged."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:  # right shape, impossible date such as 2030-02-30
            pass
    abort(400, f"{field} must be a valid date in YYYY-MM-DD format")


def unavailable_vendor_ids(db, day):
    """Vendors that are blocked, or in a not-cancelled booking, on this date.

    The date that counts for a booking is each item's service_date, not the
    booking's event_date.
    """
    blocked = db.vendor_blackouts.distinct("vendor_id", {"blocked_date": day})
    booked = db.bookings.aggregate(
        [
            {"$match": {"active": True, "items.service_date": day}},
            {"$unwind": "$items"},
            # drop the same booking's items on other dates (e.g. honeymoon)
            {"$match": {"items.service_date": day}},
            {"$group": {"_id": "$items.vendor_id"}},
        ]
    )
    return set(blocked) | {row["_id"] for row in booked}


def json_object():
    try:
        data = request.get_json(silent=True)
    except RecursionError:  # brackets nested thousands deep
        data = None
    if not isinstance(data, dict):
        abort(400, "request body must be a JSON object")
    return data


def check_status(status):
    if status not in database.BOOKING_STATUSES:
        abort(400, "status must be one of: " + ", ".join(database.BOOKING_STATUSES))
    return status


def blocked_item(db, items):
    """The first booking item whose vendor has blocked that date, or None."""
    for item in items:
        blackout = {
            "vendor_id": item["vendor_id"],
            "blocked_date": item["service_date"],
        }
        if db.vendor_blackouts.find_one(blackout):
            return item
    return None


def change_status(db, booking_id, status, expiry_days):
    """Set a booking's status and return the updated booking.

    Cancelling frees the vendors' dates at once. Bringing a cancelled booking
    back is refused if any of its dates has been taken since.
    """
    booking = db.bookings.find_one({"_id": booking_id})
    if booking is None:
        abort(404, "booking not found")
    reviving = booking["status"] == "cancelled" and status != "cancelled"
    working_again = status != booking["status"] and status in ("pending", "confirmed")
    if booking.get("erased_at") and (reviving or working_again):
        abort(400, "cannot reopen: the family's details have been erased")
    changes = {"status": status, "active": status != "cancelled"}
    unset = {}
    if status == "pending" and expiry_days:
        # Back to waiting: the family gets the full time again.
        changes["expires_at"] = datetime.now(timezone.utc) + timedelta(days=expiry_days)
    elif status != "pending":
        unset["expires_at"] = ""
    if reviving:
        unset["expired_at"] = ""
    update = {"$set": changes, **({"$unset": unset} if unset else {})}
    vendors = vendors_for(db, [booking])

    def refuse(item):
        name = vendors[item["vendor_id"]]["name"]
        abort(
            400,
            f"cannot reopen: {name} is no longer available "
            f"on {item['service_date']}",
        )

    if reviving:
        for item in booking["items"]:
            day = item["service_date"]
            if item["vendor_id"] in unavailable_vendor_ids(db, day):
                refuse(item)

    try:
        # Matching on the old status stops two admins overwriting each other.
        result = db.bookings.update_one(
            {"_id": booking_id, "status": booking["status"]},
            update,
        )
    except DuplicateKeyError as error:
        taken = error.details["keyValue"]
        refuse(
            {
                "vendor_id": taken["items.vendor_id"],
                "service_date": taken["items.service_date"],
            }
        )
    if result.matched_count == 0:
        abort(400, "booking was changed by someone else, reload and try again")

    if reviving:
        blocked = blocked_item(db, booking["items"])
        if blocked:  # blocked while we were saving
            db.bookings.update_one(
                {"_id": booking_id},
                {
                    "$set": {"status": "cancelled", "active": False},
                    "$unset": {"expires_at": ""},
                },
            )
            refuse(blocked)

    return db.bookings.find_one({"_id": booking_id})


def build_vendor(data):
    name = required_text(data, "name")
    category = required_text(data, "category")
    if category not in database.CATEGORIES:
        abort(400, "category must be one of: " + ", ".join(database.CATEGORIES))
    city = check_city(required_text(data, "city"))

    vendor = {
        "name": name,
        "category": category,
        "city": city,
        "serves": check_serves(data.get("serves"), category, city),
        "price": check_price(data.get("price")),
        "rating": check_rating(data.get("rating")),
    }
    link = data.get("portfolio_url")
    if link not in (None, ""):
        vendor["portfolio_url"] = check_link(link)
    about = optional_text(data, "about", MAX_ABOUT)
    if about:
        vendor["about"] = about
    contact = optional_text(data, "contact_name")
    if contact:
        vendor["contact_name"] = contact
    phone = optional_text(data, "phone")
    if phone:
        vendor["phone"] = check_phone(phone, "phone")
    if optional_text(data, "email", 254):
        vendor["email"] = check_email(data, "email")
    return vendor


def check_city(value):
    city = city_named(value)
    if city is None:
        abort(400, "city must be a city in Delhi NCR, or Bijnor")
    return city


def check_serves(value, category, city):
    """The cities a vendor works in: always their own. A venue cannot travel."""
    if category == "venue" or value is None:
        return [city]
    if not isinstance(value, list) or len(value) > 2 * len(CITIES):
        abort(400, "serves must be a list of cities")
    chosen = {city}
    for entry in value:
        named = city_named(entry)
        if named is None:
            abort(400, "serves can only list cities in Delhi NCR, or Bijnor")
        chosen.add(named)
    return [name for name in CITIES if name in chosen]


def serves_of(vendor):
    return vendor.get("serves") or [vendor["city"]]


def abort_already_listed(vendor):
    abort(400, f"{vendor['name']} is already a {vendor['category']} in {vendor['city']}")


def build_application(db, data, commission_percent, phone_check=None):
    """Validate a vendor's registration and return the document to store."""
    if data.get("website") not in (None, ""):  # only form fillers write here
        abort(400, "request could not be accepted")
    business = required_text(data, "name")
    contact = required_text(data, "contact_name")
    phone = check_phone(required_text(data, "phone"), "phone")
    check_email(data, "email")  # required of those who register themselves
    required_text(data, "category")
    required_text(data, "city")
    if data.get("consent") is not True:
        abort(400, "consent is required: please agree to the vendor terms")
    if phone_check is not None:
        number = phone_check.international(phone)
        if number is None or not phone_check.token_is_valid(data.get("phone_token"), number):
            abort(400, "phone_token is missing or expired: verify your phone number first")

    vendor = build_vendor({**data, "name": business, "rating": 0})
    del vendor["rating"]  # the founder decides that, if at all

    phone_key = re.sub(r"[^0-9]", "", phone)[-10:]
    if db.vendor_applications.count_documents({"phone_key": phone_key}) >= APPLICATIONS_PER_PHONE:
        abort(400, f"phone already has {APPLICATIONS_PER_PHONE} applications waiting for our call")
    same = {key: vendor[key] for key in ("city", "category", "name")}
    if db.vendors.find_one(same, collation=database.CASE_INSENSITIVE):
        abort_already_listed(vendor)
    if db.vendor_applications.find_one(same, collation=database.CASE_INSENSITIVE):
        abort(400, f"{vendor['name']} has already applied: we will call you")
    if db.vendor_applications.count_documents({}) >= APPLICATIONS_WAITING:
        abort(503, "we have too many applications waiting: please try again next week")

    now = datetime.now(timezone.utc)
    return {
        **vendor,
        "contact_name": contact,
        "phone": phone,
        "phone_key": phone_key,
        **({"phone_verified": True} if phone_check is not None else {}),
        "commission_percent": float(commission_percent),  # what they agreed to
        "consent_at": now,
        "notice_version": NOTICE_VERSION,
        "created_at": now,
    }


def application_json(application):
    fields = ("name", "category", "city", "serves", "price", "portfolio_url", "about",
              "contact_name", "phone", "email", "commission_percent")
    return {
        "id": str(application["_id"]),
        **{key: application[key] for key in fields if key in application},
        "phone_verified": application.get("phone_verified", False),
        "created_at": application["created_at"].isoformat(),
    }


# type() rather than isinstance(): true and false must not count as numbers
def check_price(price):
    if type(price) is not int or not 0 < price <= 10**12:
        abort(400, "price must be a whole number of rupees above 0")
    return price


def check_rating(rating):
    # The comparison also refuses NaN and infinity, and copes with huge numbers.
    if type(rating) not in (int, float) or not 0 <= rating <= 5:
        abort(400, "rating must be a number from 0 to 5")
    return rating


def check_link(link):
    """Families click this, so only ordinary web addresses are accepted."""
    link = link.strip() if isinstance(link, str) else ""
    if len(link) > 500 or not re.fullmatch(r"https?://[^\s/?#]+\S*", link):
        abort(400, "portfolio_url must be a web address starting with https://")
    check_storable(link, "portfolio_url")
    return link


def vendor_changes(data, vendor):
    """The update for editing a vendor. Name, category and city are fixed."""
    changes, unset = {}, {}
    if "price" in data:
        changes["price"] = check_price(data["price"])
    if "rating" in data:
        changes["rating"] = check_rating(data["rating"])
    if "serves" in data:
        changes["serves"] = check_serves(data["serves"], vendor["category"], vendor["city"])
    # These can be cleared by sending an empty value.
    optional = {
        "portfolio_url": check_link,
        "about": lambda _: optional_text(data, "about", MAX_ABOUT),
        "contact_name": lambda _: optional_text(data, "contact_name"),
        "phone": lambda _: check_phone(optional_text(data, "phone"), "phone"),
        "email": lambda _: check_email(data, "email"),
    }
    for field, checked in optional.items():
        if field not in data:
            continue
        value = data[field]
        if value is None or (isinstance(value, str) and not value.strip()):
            unset[field] = ""
        else:
            changes[field] = checked(data[field])
    if "hidden" in data:
        if type(data["hidden"]) is not bool:
            abort(400, "hidden must be true or false")
        changes["hidden"] = data["hidden"]
    if not changes and not unset:
        abort(400, "give at least one of price, rating, portfolio_url, hidden, "
                   "serves, about, contact_name, phone, email")
    update = {"$set": changes} if changes else {}
    if unset:
        update["$unset"] = unset
    return update


def parse_blackout_dates(value):
    if not isinstance(value, list) or not value:
        abort(400, "dates must be a list with at least one date")
    if len(value) > 366:
        abort(400, "dates can list at most 366 dates at a time")
    days = sorted({parse_date(str(entry), "dates") for entry in value})
    if days[0] < today():
        abort(400, "dates cannot be in the past")
    return days


def block_dates(db, vendor, days):
    """Block all the days, or none of them if the vendor is booked on any."""

    def refuse_if_booked():
        wanted = {"vendor_id": vendor["_id"], "service_date": {"$in": days}}
        booking = db.bookings.find_one(
            {"active": True, "items": {"$elemMatch": wanted}}
        )
        if booking is None:
            return
        day = next(
            item["service_date"]
            for item in booking["items"]
            if item["vendor_id"] == vendor["_id"] and item["service_date"] in days
        )
        db.vendor_blackouts.delete_many(
            {"vendor_id": vendor["_id"], "blocked_date": {"$in": added}}
        )
        abort(
            400,
            f"{vendor['name']} is already booked on {day} "
            f"(booking ID {booking['_id']}). Cancel that booking first.",
        )

    added = []  # dates this request blocked, to undo if a booking appears
    refuse_if_booked()
    for day in days:
        key = {"vendor_id": vendor["_id"], "blocked_date": day}
        result = db.vendor_blackouts.update_one(key, {"$setOnInsert": key}, upsert=True)
        if result.upserted_id is not None:
            added.append(day)
    refuse_if_booked()  # a booking may have arrived while we were saving


def commission_by_month(db):
    """Confirmed and completed bookings, grouped by the month of the wedding."""
    rows = db.bookings.aggregate(
        [
            {"$match": {"status": {"$in": ["confirmed", "completed"]}}},
            {
                "$group": {
                    "_id": {"$substrBytes": ["$event_date", 0, 7]},
                    "bookings": {"$sum": 1},
                    "total": {"$sum": "$total"},
                    "commission": {"$sum": "$commission"},
                }
            },
            {"$sort": {"_id": 1}},
        ]
    )
    return [
        {
            "month": row["_id"],
            "bookings": row["bookings"],
            "total": row["total"],
            "commission": row["commission"],
        }
        for row in rows
    ]


def build_booking(db, data, commission_percent, pending_per_phone, phone_check=None,
                  email_required=False):
    """Validate a booking request and return the document to store."""
    # A field people never see: only automated form fillers write in it.
    if data.get("website") not in (None, ""):
        abort(400, "request could not be accepted")
    name = required_text(data, "customer_name")
    phone = check_phone(required_text(data, "customer_phone"), "customer_phone")
    # Not asked for, and so not kept, unless it will be used.
    email = check_email(data, "customer_email") if email_required else None
    city = required_text(data, "city")
    if data.get("consent") is not True:
        abort(400, "consent is required: please agree to the privacy notice")
    # Before anything that depends on the number, such as how many requests it
    # has waiting: only its owner should learn that.
    if phone_check is not None:
        number = phone_check.international(phone)
        if number is None or not phone_check.token_is_valid(data.get("phone_token"), number):
            abort(400, "phone_token is missing or expired: verify your phone number first")

    # Spacing and country code do not make it a different phone.
    phone_key = re.sub(r"[^0-9]", "", phone)[-10:]
    waiting = {"phone_key": phone_key, "status": "pending"}
    if db.bookings.count_documents(waiting) >= pending_per_phone:
        abort_too_many_waiting(pending_per_phone)

    event_date = parse_date(required_text(data, "event_date"), "event_date")
    if event_date < today():
        abort(400, "event_date cannot be in the past")
    if event_date > days_after(today(), MAX_DAYS_AHEAD):
        abort(400, "event_date cannot be more than 3 years ahead")

    guests = guest_count(data.get("guests"))
    chosen = chosen_vendors(db, data.get("items"), city)
    items = []
    for requested, vendor in chosen:
        items.append(
            {
                "vendor_id": vendor["_id"],
                "service_date": service_date(requested, vendor, event_date),
                "price": vendor["price"],
            }
        )

    for item, (_, vendor) in zip(items, chosen):
        day = item["service_date"]
        if vendor["_id"] in unavailable_vendor_ids(db, day):
            abort_unavailable(vendor, day)

    total = sum(item["price"] for item in items)
    # What the family saw. A price may have changed while they filled in the form.
    seen = data.get("expected_total")
    if seen is not None and seen != total:
        abort(400, "prices have changed: please check your bundle and send it again")
    now = datetime.now(timezone.utc)
    return {
        # Random, so nobody can guess another family's booking.
        "_id": secrets.token_urlsafe(12),
        "customer_name": name,
        "customer_phone": phone,
        **({"customer_email": email} if email else {}),
        # the stored spelling, e.g. "Noida": every vendor chosen serves it
        "city": next(c for c in serves_of(chosen[0][1]) if c.casefold() == city.casefold()),
        "event_date": event_date,
        "status": "pending",
        "active": True,
        "total": total,
        "commission": commission_for(total, commission_percent),
        "created_at": now,
        "consent_at": now,
        "notice_version": NOTICE_VERSION,
        "phone_key": phone_key,
        **({"phone_verified": True} if phone_check is not None else {}),
        **({"guests": guests} if guests else {}),
        "items": items,
    }


def check_email(data, field):
    value = required_text(data, field, 254)
    if not mail.is_address(value):
        abort(400, f"{field} must be an email address, like name@gmail.com")
    return value


def check_phone(phone, field):
    digits = sum(char in "0123456789" for char in phone)
    if not re.fullmatch(r"\+?[0-9 -]+", phone) or not 10 <= digits <= 15:
        abort(
            400,
            f"{field} must have 10 to 15 digits "
            "(spaces, dashes and a leading + are allowed)",
        )
    return phone


def guest_count(value):
    """How many people are coming, if the family said."""
    if value is None or value == "":
        return None
    if type(value) is not int or not 1 <= value <= MAX_GUESTS:
        abort(400, f"guests must be a whole number from 1 to {MAX_GUESTS}")
    return value


def required_text(data, field, max_length=100):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        abort(400, f"{field} is required")
    if len(value) > max_length:
        abort(400, f"{field} must be at most {max_length} characters")
    check_storable(value.strip(), field)
    return value.strip()


def optional_text(data, field, max_length=100):
    """Text the sender may leave out. Line breaks become spaces."""
    value = data.get(field)
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        abort(400, f"{field} must be text")
    value = " ".join(value.split())
    if len(value) > max_length:
        abort(400, f"{field} must be at most {max_length} characters")
    check_storable(value, field)
    return value


def check_storable(value, field):
    """JSON can carry half of a character pair, which cannot be saved."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        abort(400, f"{field} contains characters that cannot be saved")
    # Line breaks, null bytes and the like. Joiners used in Indian scripts pass.
    if any(unicodedata.category(c) == "Cc" or c in DIRECTION_OVERRIDES for c in value):
        abort(400, f"{field} contains characters that are not allowed")


def chosen_vendors(db, requested, city):
    """Match each requested item to its vendor: one per category, in the city."""
    if not isinstance(requested, list) or not requested:
        abort(400, "items must list at least one vendor")

    ids = []
    for item in requested:
        vendor_id = item.get("vendor_id") if isinstance(item, dict) else None
        if not isinstance(vendor_id, str) or not ObjectId.is_valid(vendor_id):
            abort(400, "each item needs a valid vendor_id")
        ids.append(ObjectId(vendor_id))

    found = {v["_id"]: v for v in db.vendors.find({"_id": {"$in": ids}})}
    chosen = []
    categories = set()
    for item, vendor_id in zip(requested, ids):
        vendor = found.get(vendor_id)
        if vendor is None:
            abort(400, f"vendor {vendor_id} does not exist")
        if vendor.get("hidden"):
            abort(400, f"{vendor['name']} is no longer taking bookings")
        if city.casefold() not in {c.casefold() for c in serves_of(vendor)}:
            abort(400, f"{vendor['name']} does not operate in {city}")
        if vendor["category"] in categories:
            abort(400, f"a bundle can only have one {vendor['category']}")
        categories.add(vendor["category"])
        chosen.append((item, vendor))
    return chosen


def service_date(item, vendor, event_date):
    """The day the vendor works. Only a honeymoon may differ from the wedding."""
    value = item.get("service_date")
    if value is None or value == "":
        return event_date
    day = parse_date(str(value), "service_date")
    if vendor["category"] != "honeymoon":
        if day != event_date:
            abort(400, "service_date can only differ from event_date for a honeymoon")
    elif day < event_date:
        abort(400, "honeymoon service_date cannot be before event_date")
    elif day > days_after(event_date, MAX_HONEYMOON_DAYS_AFTER):
        abort(400, "honeymoon service_date cannot be more than 1 year after event_date")
    return day


def days_after(day, count):
    try:
        return (date.fromisoformat(day) + timedelta(days=count)).isoformat()
    except OverflowError:  # close to the year 9999
        return date.max.isoformat()


def abort_too_many_waiting(limit):
    abort(400, f"customer_phone already has {limit} requests waiting for our call")


def abort_unavailable(vendor, day):
    abort(400, f"{vendor['name']} is not available on {day}")


def parse_percent(value):
    try:
        percent = Decimal(str(value).strip())
    except InvalidOperation:
        percent = Decimal(-1)
    if not percent.is_finite() or not 0 <= percent <= 100:
        raise ValueError(f"COMMISSION_PERCENT must be from 0 to 100, got {value!r}")
    return percent


def commission_for(total, percent):
    """Commission in whole rupees; half a rupee rounds up."""
    exact = Decimal(total) * percent / 100
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def vendors_for(db, bookings):
    """The vendors used by these bookings, by id."""
    ids = list({item["vendor_id"] for b in bookings for item in b["items"]})
    return {v["_id"]: v for v in db.vendors.find({"_id": {"$in": ids}})}


def admin_booking_json(booking, vendors):
    shared = booking_json(booking, vendors)
    for row, item in zip(shared["items"], booking["items"]):
        phone = vendors[item["vendor_id"]].get("phone")
        if phone:  # so the founder can ring them
            row["vendor_phone"] = phone
    return {
        **shared,
        "customer_name": booking["customer_name"],
        "customer_phone": booking["customer_phone"],
        **({"customer_email": booking["customer_email"]} if "customer_email" in booking else {}),
        **({"emailed_at": booking["emailed_at"].isoformat(),
            "emailed_kind": booking["emailed_kind"]} if "emailed_at" in booking else {}),
        "erased": "erased_at" in booking,
        **({"phone_verified": True} if booking.get("phone_verified") else {}),
        "commission": booking["commission"],
        "created_at": booking["created_at"].isoformat(),
    }


def booking_json(booking, vendors):
    """What anyone with the booking ID sees: no name, phone, email or commission."""
    waiting = {}
    if "expires_at" in booking:
        waiting["confirm_by"] = booking["expires_at"].astimezone(IST).date().isoformat()
    if "expired_at" in booking:
        waiting["lapsed"] = True
    return {
        "id": booking["_id"],
        "status": booking["status"],
        **waiting,
        "city": booking["city"],
        "event_date": booking["event_date"],
        **({"guests": booking["guests"]} if "guests" in booking else {}),
        "total": booking["total"],
        **({"emailed": True} if "emailed_at" in booking else {}),
        "items": [
            {
                "vendor_id": str(item["vendor_id"]),
                "vendor_name": vendors[item["vendor_id"]]["name"],
                "category": vendors[item["vendor_id"]]["category"],
                "service_date": item["service_date"],
                "price": item["price"],
            }
            for item in booking["items"]
        ],
    }


def admin_vendor_json(vendor):
    private = {key: vendor[key] for key in ("contact_name", "phone", "email") if key in vendor}
    return {**vendor_json(vendor), **private, "hidden": vendor.get("hidden", False)}


def vendor_json(vendor):
    link = vendor.get("portfolio_url")
    return {
        "id": str(vendor["_id"]),
        "name": vendor["name"],
        "category": vendor["category"],
        "city": vendor["city"],
        "serves": serves_of(vendor),
        "price": vendor["price"],
        "rating": vendor["rating"],
        **({"portfolio_url": link} if link else {}),
        **({"about": vendor["about"]} if vendor.get("about") else {}),
    }


def start_app():
    """create_app() with settings from .env and a clear database error."""
    load_env_file()
    try:
        return create_app()
    except OperationFailure as error:
        raise SystemExit(f"MongoDB refused the request ({error.code}). "
                         "Check the login in .env.") from None
    except PyMongoError:
        raise SystemExit("Cannot reach MongoDB. If you use this project's own "
                         "server, run: python mongo_local.py start") from None


if __name__ == "__main__":
    # Said outright: otherwise a stray FLASK_DEBUG setting would switch on the
    # debugger, which can run any code typed into an error page.
    start_app().run(debug=False, load_dotenv=False)
