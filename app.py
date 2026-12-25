"""Vihara: Flask app, routes and business rules."""

import mimetypes
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from bson import ObjectId
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, send_from_directory
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError
from pymongo.uri_parser import parse_uri
from werkzeug.exceptions import HTTPException

import accounts
import alerts
import content
import work
import db as database
import exports
import housekeeping
import mailer as mail
import offers
import forecast
import quotes
import refunds
import reminders
import whatsapp
import money
import office
import otp
import portal
import articles
import checks
import costs
import desk
import enquiries
import growth
import requests_log
import reviews
import site_settings
import team
from cities import BEYOND_CITIES, CITIES, MAIN_CITIES, OTHER_CITIES, city_named
from config import IST, ROOT, load_env_file, today, whole_number
from forms import (check_email, check_percent, check_phone, check_storable, days_after,
                   json_object, optional_text, parse_date, required_text)
from invoices import (KIND_FOR_STATUS, SERVICE_NAMES, invoice_email, invoice_wording,
                      payout_email, request_email)
from security import (RateLimiter, SharedRateLimiter, admin_login_from_env, client_key,
                      init_security)

# Windows does not know this file type by itself.
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Change this date whenever templates/privacy.html changes in substance.
NOTICE_VERSION = "2026-12-08-1"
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

# Extras a vendor offers on top of their price.
MAX_OPTIONS = 12
MAX_OPTION_NAME = 60
MAX_REFERENCE = 100

# What the founder keeps about a vendor to pay them: how each must look, and
# whether it is written in capitals.
PRIVATE_VENDOR_FIELDS = {
    "upi_id": (r"[A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9.-]{1,40}", "a UPI ID, like name@bank",
               False),
    "bank_holder": (r".{2,100}", "the name on the account", False),
    "bank_account": (r"[0-9]{6,20}", "an account number of 6 to 20 digits", False),
    "bank_ifsc": (r"[A-Z]{4}0[A-Z0-9]{6}", "an IFSC code, like HDFC0001234", True),
    "pan": (r"[A-Z]{5}[0-9]{4}[A-Z]", "a PAN, like ABCDE1234F", True),
}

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
    whatsapp_sender = whatsapp.from_env(online)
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

    # The theme chosen in the admin page. Asked for again each time, so a change
    # shows at once.
    def themed(body, mimetype):
        response = app.response_class(body, mimetype=mimetype)
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/theme.css")
    def theme_colours():
        return themed(site_settings.theme_css(site_settings.get(db)["theme"]), "text/css")

    @app.get("/theme/<name>")
    def theme_logo(name):
        if name not in site_settings.LOGOS:
            abort(404, "not found")
        return themed(site_settings.logo_svg(name, site_settings.get(db)["theme"]),
                      "image/svg+xml")

    @app.get("/")
    @app.get("/app")  # where the installed phone app starts
    def home():
        return send_from_directory(STATIC, "index.html")

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(STATIC / "icons", "app-192.png", mimetype="image/png")

    @app.get("/health")
    def health():
        try:
            db.command("ping")
            return jsonify(ok=True, db=True)
        except PyMongoError:
            return jsonify(ok=False, db=False), 503

    @app.get("/robots.txt")
    def robots_txt():
        base = (site or request.url_root).rstrip("/")
        body = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /admin\n"
            "Disallow: /api/\n"
            "Disallow: /vendor/\n"
            "Disallow: /quote/\n"
            "Disallow: /review/\n"
            "Disallow: /account\n"
            "Disallow: /health\n"
            f"Sitemap: {base}/sitemap.xml\n"
        )
        return Response(body, mimetype="text/plain")

    CITY_SLUGS = (
        ("delhi-wedding-vendors", "Delhi"),
        ("noida-wedding-vendors", "Noida"),
        ("gurugram-wedding-vendors", "Gurugram"),
        ("ghaziabad-wedding-vendors", "Ghaziabad"),
        ("faridabad-wedding-vendors", "Faridabad"),
        ("bijnor-wedding-vendors", "Bijnor"),
    )
    CATEGORY_META = {
        "photographer": ("Photographers", "photography"),
        "caterer": ("Caterers", "catering"),
        "decorator": ("Decorators", "decor"),
        "venue": ("Venues", "venues"),
        "makeup": ("Makeup artists", "makeup"),
        "entertainment": ("Entertainment", "entertainment"),
        "invites": ("Invites & gifting", "invites"),
        "mehendi": ("Mehendi artists", "mehendi"),
        "honeymoon": ("Honeymoon partners", "honeymoon"),
    }

    @app.get("/sitemap.xml")
    def sitemap_xml():
        base = (site or request.url_root).rstrip("/")
        pages = ["/", "/app", "/contact", "/privacy", "/terms", "/credits",
                 *[f"/{slug}" for slug, _ in CITY_SLUGS]]
        urls = "".join(f"<url><loc>{base}{path}</loc></url>" for path in pages)
        xml = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
               f"{urls}</urlset>")
        return Response(xml, mimetype="application/xml")

    @app.get("/terms")
    def terms_page():
        return render_template(
            "terms.html",
            business=business,
            site_url=(site or request.url_root).rstrip("/"),
            expiry_days=expiry_days,
            retention_months=retention_months,
        )

    def render_city_page(slug, city):
        vendors = list(db.vendors.find(
            {"hidden": {"$ne": True}, "$or": [{"city": city}, {"serves": city}]},
            {"name": 1, "category": 1, "city": 1, "price": 1, "rating": 1, "featured_until": 1},
        ).sort([("category", 1), ("rating", -1), ("name", 1)]))
        vendors.sort(key=lambda v: (v["category"], not growth.is_featured(v)))
        def _inr(amount):
            s = str(int(amount or 0))
            if len(s) <= 3:
                return f"₹{s}"
            head, tail = s[:-3], s[-3:]
            groups = []
            while len(head) > 2:
                groups.append(head[-2:])
                head = head[:-2]
            if head:
                groups.append(head)
            return f"₹{','.join(reversed(groups))},{tail}"

        grouped = {}
        for v in vendors:
            cat = v["category"]
            title, photo = CATEGORY_META.get(cat, (cat.title(), "venues"))
            grouped.setdefault(cat, {"title": title, "vendors": []})["vendors"].append({
                "id": str(v["_id"]),
                "name": v["name"],
                "city": v["city"],
                "price": v["price"],
                "price_text": _inr(v["price"]),
                "rating": v.get("rating") or 0,
                "featured": growth.is_featured(v),
                "photo": photo,
            })
        return render_template(
            "city.html",
            business=business,
            site_url=(site or request.url_root).rstrip("/"),
            slug=slug,
            city=city,
            count=len(vendors),
            groups=list(grouped.values()),
            city_links=CITY_SLUGS,
        )

    for _slug, _city in CITY_SLUGS:
        app.add_url_rule(
            f"/{_slug}",
            endpoint=f"city_{_slug}",
            view_func=lambda s=_slug, c=_city: render_city_page(s, c),
            methods=["GET"],
        )

    @app.get("/services")
    @app.get("/vendors")
    def go_services():
        return redirect("/app#/services", code=302)

    @app.get("/services/<category>")
    def go_service_category(category):
        if not re.fullmatch(r"[a-z0-9-]+", category):
            abort(404, "not found")
        return redirect(f"/app#/services/{category}", code=302)

    @app.get("/packages")
    def go_packages():
        return redirect("/app#packages", code=302)

    @app.get("/package/<key>")
    def go_package_detail(key):
        if not re.fullmatch(r"[a-z0-9-]+", key):
            abort(404, "not found")
        return redirect(f"/app#/package/{key}", code=302)

    @app.get("/bundle")
    def go_bundle():
        return redirect("/app#/bundle", code=302)

    @app.get("/join")
    def go_join():
        return redirect("/app#/join", code=302)

    @app.get("/my-booking")
    def go_my_booking():
        return redirect("/app#/my-booking", code=302)

    @app.get("/tips")
    def go_tips():
        return redirect("/app#/tips", code=302)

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

    @app.get("/contact")
    def contact_page():
        return send_from_directory(STATIC, "contact.html")

    @app.get("/quote/<key>")
    def quote_page(key):  # the page reads the quote itself
        return send_from_directory(STATIC, "quote.html")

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
            reminders_on_whatsapp=whatsapp_sender is not None,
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
                       commission_percent=float(content.commission_percent(db, percent)),
                       **sign_in)

    @app.get("/api/cities")
    def list_cities():
        return jsonify(main=list(MAIN_CITIES), other=list(OTHER_CITIES),
                       beyond=[*BEYOND_CITIES, *content.added_cities(db)])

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
        # Featured vendors first within their service; the sort keeps the rest in order.
        vendors = sorted(db.vendors.find(query).sort(order),
                         key=lambda v: (v["category"], not growth.is_featured(v)))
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
            if kind == "invoice":
                booking.update(money.number_invoice(db, booking))
            view = booking_json(booking, vendors_for(db, [booking]))
            mailer.send(address, *invoice_email(
                kind, view, booking["customer_name"], business, site,
                number=money.invoice_number(booking),
                dated=invoice_date(booking, kind),
                money=money.money_json(booking),
                colour=site_settings.colours(site_settings.get(db)["theme"])["accent"],
                cancel_words=refunds.words(refunds.rule(db))))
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

    def email_payout(booking, entry, vendor):
        """Tell a vendor what was sent to them. True if it went. Never raises."""
        address = vendor.get("email")
        if mailer is None or not address:
            return False
        counted = [("mail", mail.inbox_of(address)), ("mail-all",)]
        if not limiter.take(counted[0], EMAILS_PER_ADDRESSEE, 86400):
            return False
        if not limiter.take(counted[1], mailer.daily_limit, 86400):
            limiter.give_back(counted[0])
            return False
        try:
            mailer.send(address, *payout_email(booking, entry, vendor, business))
        except Exception as error:
            for key in counted:
                limiter.give_back(key)
            reason = error if isinstance(error, mail.MailError) else type(error).__name__
            app.logger.error("email for a payout was not sent: %s", reason)
            return False
        db.bookings.update_one(
            {"_id": booking["_id"], "payouts.id": entry["id"]},
            {"$set": {"payouts.$.emailed_at": datetime.now(timezone.utc)}},
        )
        return True

    def email_requests(booking):
        """Tell each vendor in a new booking request about it. Never raises."""
        if mailer is None:
            return
        ids = {item["vendor_id"] for item in booking["items"]}
        for vendor in db.vendors.find({"_id": {"$in": list(ids)}}):
            if vendor.get("email"):
                try:
                    message = request_email(booking, vendor, business)
                except Exception as error:
                    app.logger.error("a request email was not made: %s", type(error).__name__)
                    continue
                email_reminder(vendor["email"], message, "a request email")

    def confirm_answered(booking_id):
        """Every vendor accepted: the booking is confirmed and the family told."""
        booking = change_status(db, booking_id, "confirmed", expiry_days)
        if booking.get("customer_email"):
            email_invoice(booking)

    def email_reminder(address, message, what="a reminder email"):
        """An email made by another part of the app. True if it went. Never raises."""
        counted = [("mail", mail.inbox_of(address)), ("mail-all",)]
        if not limiter.take(counted[0], EMAILS_PER_ADDRESSEE, 86400):
            return False
        if not limiter.take(counted[1], mailer.daily_limit, 86400):
            limiter.give_back(counted[0])
            app.logger.warning("EMAIL_DAILY_LIMIT reached: no more emails today")
            return False
        try:
            mailer.send(address, *message)
        except Exception as error:
            for key in counted:
                limiter.give_back(key)
            reason = error if isinstance(error, mail.MailError) else type(error).__name__
            app.logger.error("%s was not sent: %s", what, reason)
            return False
        return True

    def save_booking():
        booking = build_booking(
            db, json_object(), content.commission_percent(db, percent),
            limits["per_phone"], phone_check, email_required=mailer is not None,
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
        email_requests(booking)
        enquiries.booked_from_checkout(db, booking)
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
        # Photos of their work may come with it, so the body can be larger.
        request.max_content_length = work.WORK_BODY_BYTES
        data = json_object()
        application = build_application(
            db, data, content.commission_percent(db, percent), phone_check)
        photos = work.read_photos(data)
        application["_id"] = ObjectId()
        if photos:
            application["work_photos"] = work.store(db, photos, application_id=application["_id"])
        try:
            db.vendor_applications.insert_one(application)
        except Exception:
            work.forget(db, application.get("work_photos"))
            raise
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
                          email_invoice if mailer else None, business,
                          email_payout if mailer else None, percent,
                          phone_check=phone_check)
    content.register(app, db, percent)
    exports.register(app, db)
    portal.register(app, db, limiter, site, block_dates, parse_blackout_dates,
                    vendor_changes, confirm_answered)
    morning = alerts.register(app, db, email_reminder if mailer else None, business)
    reminders.register(app, db, email_reminder if mailer else None, whatsapp_sender, business,
                       also=morning, site=site)
    reviews.register(app, db, limiter, site)
    requests_log.register(app, db)
    desk.register(app, db)
    desk.register_contact(app, db, limiter)
    enquiries.register(app, db)
    costs.register(app, db, commission_by_month)
    articles.register(app, db)
    booking_rules = office.Rules(
        build_booking=build_booking, unavailable=unavailable_vendor_ids,
        blocked_item=blocked_item, chosen_options=chosen_options, serves_of=serves_of,
        admin_json=lambda booking: admin_booking_json(booking, vendors_for(db, [booking])),
        percent=lambda: content.commission_percent(db, percent),
        notify=email_requests)
    office.register(app, db, booking_rules)
    quotes.register(app, db, booking_rules, limiter, SERVICE_NAMES, notify=email_requests)
    enquiries.register_checkout(app, db, limiter)
    forecast.register(app, db)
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
                          email_invoice=None, business=None, email_payout=None,
                          usual_percent=None, phone_check=None):
    staff = team.Team(db, admin_login)
    app.before_request(team.require(staff, admin_key, limiter,
                                    (WRONG_KEY_LIMIT, WRONG_KEY_WINDOW)))
    team.register(app, db, staff, limiter, (WRONG_KEY_LIMIT, WRONG_KEY_WINDOW),
                  phone_check=phone_check if admin_login else None,
                  owner_phone=team.owner_phone_from_env(phone_check))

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
            commission_by_month=commission_by_month(db) if team.sees_money() else [],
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

    @app.get("/api/admin/bookings/<booking_id>/refund")
    def admin_refund_preview(booking_id):
        """What the cancellation rule would give back if it were cancelled today."""
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        tiers = refunds.rule(db)
        return jsonify(refund=refunds.refund_json(booking, tiers), rule=refunds.words(tiers))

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

    def admin_booking(booking):
        return jsonify(admin_booking_json(booking, vendors_for(db, [booking])))

    @app.post("/api/admin/bookings/<booking_id>/payments")
    def admin_record_payment(booking_id):
        """Money taken or given back outside the site."""
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        entry = build_payment(json_object(), booking)
        return admin_booking(money.record(db, booking_id, entry)), 201

    @app.post("/api/admin/bookings/<booking_id>/payments/<entry_id>/void")
    def admin_void_payment(booking_id, entry_id):
        return admin_booking(money.void(db, booking_id, entry_id, expiry_days))

    @app.post("/api/admin/bookings/<booking_id>/invoice")
    def admin_invoice(booking_id):
        """The invoice to show or print. A POST: it may give it its number."""
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        kind = KIND_FOR_STATUS.get(booking["status"])
        if kind is None:
            abort(400, "a cancelled booking has no invoice")
        booking = money.number_invoice(db, booking)
        wording = invoice_wording(kind, money.paid_on(booking), money.balance_of(booking),
                                  gst="gst" in booking)
        return jsonify(
            kind=kind,
            title=wording["title"],
            payment_note=wording["payment"],
            tax_note=wording["tax_note"],
            cancel_note=refunds.words(refunds.rule(db)),
            dated=invoice_date(booking, kind),
            business=business,
            services=SERVICE_NAMES,
            booking=admin_booking_json(booking, vendors_for(db, [booking])),
        )

    def booking_or_404(booking_id):
        booking = db.bookings.find_one({"_id": booking_id})
        if booking is None:
            abort(404, "booking not found")
        return booking

    @app.put("/api/admin/bookings/<booking_id>/gst")
    def admin_add_gst(booking_id):
        booking = booking_or_404(booking_id)
        gst = build_gst(json_object(), booking, site_settings.get(db)["invoice"])
        return admin_booking(money.set_gst(db, booking_id, gst))

    @app.delete("/api/admin/bookings/<booking_id>/gst")
    def admin_remove_gst(booking_id):
        return admin_booking(money.set_gst(db, booking_id, None))

    @app.post("/api/admin/bookings/<booking_id>/payouts")
    def admin_record_payouts(booking_id):
        """Money sent to the vendors of a booking, outside the site."""
        booking = booking_or_404(booking_id)
        splits, details = build_payouts(json_object(), booking)
        names = {i: v["name"] for i, v in vendors_for(db, [booking]).items()}
        return admin_booking(
            money.record_payouts(db, booking_id, splits, details, names)), 201

    @app.post("/api/admin/bookings/<booking_id>/payouts/<entry_id>/void")
    def admin_void_payout(booking_id, entry_id):
        return admin_booking(money.void_payout(db, booking_id, entry_id))

    @app.post("/api/admin/bookings/<booking_id>/payouts/<entry_id>/email")
    def admin_email_payout(booking_id, entry_id):
        booking = booking_or_404(booking_id)
        entry = money.find_payout(booking, entry_id)
        if "voided_at" in entry:
            abort(400, "this entry is struck out")
        if email_payout is None:
            abort(400, "email is not set up: see set_email.py")
        vendor = db.vendors.find_one({"_id": entry["vendor_id"]})
        if not vendor.get("email"):
            abort(400, "this vendor has no email address: add it under Vendors")
        if not email_payout(booking, entry, vendor):
            abort(502, "the email was not sent: check the mail settings, "
                       "or try again tomorrow if it was sent several times today")
        return admin_booking(booking_or_404(booking_id))

    @app.get("/api/admin/settings")
    def admin_get_settings():
        return jsonify(
            **site_settings.get(db),
            refund_words=refunds.words(refunds.rule(db)),
            themes=[{"key": key, "name": name} for key, (name, _) in
                    site_settings.THEMES.items()],
        )

    @app.patch("/api/admin/settings")
    def admin_change_settings():
        changes = build_settings(json_object())
        db.settings.update_one({"_id": "site"}, {"$set": changes}, upsert=True)
        return admin_get_settings()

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
        if checks.missing(application):
            abort(400, "check their ID proof before approving: tick it under Documents")
        rating = json_object().get("rating", 0)  # 0: not rated yet
        fields = ("name", "category", "city", "serves", "price", "portfolio_url",
                  "drive_url", "about", "contact_name", "phone", "email")
        vendor = build_vendor(
            {**{k: application[k] for k in fields if k in application}, "rating": rating}
        )
        if application.get("work_photos"):
            vendor["work_photos"] = application["work_photos"]
        vendor["documents"] = application["documents"]
        agreed = application.get("commission_percent")
        if agreed is not None and agreed != float(content.commission_percent(db, usual_percent)):
            vendor["commission_percent"] = float(agreed)
        try:
            db.vendors.insert_one(vendor)
        except DuplicateKeyError:
            abort_already_listed(vendor)
        work.hand_over(db, application, vendor["_id"])
        db.vendor_applications.delete_one({"_id": application["_id"]})
        return jsonify(admin_vendor_json(vendor)), 201

    @app.delete("/api/admin/applications/<application_id>")
    def admin_reject_application(application_id):
        """Turn it down: the applicant's details are deleted."""
        application = application_or_404(application_id)
        db.vendor_applications.delete_one({"_id": application["_id"]})
        work.forget(db, application.get("work_photos"))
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
        try:
            db.vendors.update_one({"_id": vendor["_id"]}, update)
        except DuplicateKeyError:
            abort_already_listed({**vendor, **update.get("$set", {})})
        return jsonify(admin_vendor_json(db.vendors.find_one({"_id": vendor["_id"]})))

    @app.delete("/api/admin/vendors/<vendor_id>")
    def admin_delete_vendor(vendor_id):
        """Only one nobody ever booked: bookings and their invoices name them."""
        vendor = vendor_or_404(vendor_id)
        # Hidden first, so no booking can arrive between the check and the delete.
        db.vendors.update_one({"_id": vendor["_id"]}, {"$set": {"hidden": True}})
        if db.bookings.find_one({"items.vendor_id": vendor["_id"]}):
            db.vendors.update_one({"_id": vendor["_id"]},
                                  {"$set": {"hidden": vendor.get("hidden", False)}})
            abort(400, f"{vendor['name']} has bookings, so cannot be deleted: hide them instead")
        db.vendor_blackouts.delete_many({"vendor_id": vendor["_id"]})
        db.vendors.delete_one({"_id": vendor["_id"]})
        work.forget(db, [*(vendor.get("work_photos") or []), *(vendor.get("waiting_photos") or [])])
        return jsonify(deleted=True)

    work.register(app, db, vendor_or_404)
    growth.register(app, db, limiter, vendor_or_404)
    checks.register(app, db)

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
    # When it was first confirmed: how long families waited, for the reports.
    if status == "confirmed" and "confirmed_at" not in booking:
        changes["confirmed_at"] = datetime.now(timezone.utc)
    unset = {}
    # When the work was done: the family is asked for a review a few days later.
    if status == "completed" and booking["status"] != "completed":
        changes["completed_at"] = datetime.now(timezone.utc)
    # What the cancellation rule gives back, as it stood that day.
    if status == "cancelled" and booking["status"] != "cancelled":
        changes["cancel_terms"] = refunds.terms(refunds.rule(db), booking)
    if (status == "pending" and expiry_days and not money.paid_on(booking)
            and not booking.get("added_by_admin")):
        # Back to waiting: the family gets the full time again.
        changes["expires_at"] = datetime.now(timezone.utc) + timedelta(days=expiry_days)
    elif status != "pending":
        unset["expires_at"] = ""
    if reviving:
        unset["expired_at"] = ""
        unset["cancel_terms"] = ""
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
    drive = data.get("drive_url")
    if drive not in (None, ""):
        vendor["drive_url"] = work.check_drive(drive)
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
    packages = offers.build_packages(data.get("packages"), [])
    if packages:
        # Listed from the price of the cheapest.
        vendor["packages"] = packages
        vendor["price"] = packages[0]["price"]
    return vendor


def check_city(value):
    city = city_named(value, content.added_cities())
    if city is None:
        abort(400, "city must be a city in Delhi NCR, or Bijnor")
    return city


def check_serves(value, category, city):
    """The cities a vendor works in: always their own. A venue cannot travel."""
    if category == "venue" or value is None:
        return [city]
    added = content.added_cities()
    if not isinstance(value, list) or len(value) > 2 * (len(CITIES) + len(added)):
        abort(400, "serves must be a list of cities")
    chosen = {city}
    for entry in value:
        named = city_named(entry, added)
        if named is None:
            abort(400, "serves can only list cities in Delhi NCR, or Bijnor")
        chosen.add(named)
    return [name for name in (*CITIES, *added) if name in chosen]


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
        **({"drive_url": application["drive_url"]} if application.get("drive_url") else {}),
        "work_photos": work.urls(application.get("work_photos")),
        "phone_verified": application.get("phone_verified", False),
        "documents": checks.documents_json(application),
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
    """The update for editing a vendor. The category is fixed."""
    changes, unset = {}, {}
    if "name" in data:
        changes["name"] = required_text(data, "name")
    if "city" in data:
        changes["city"] = check_city(required_text(data, "city"))
        # the cities served always include where they are based
        data = {**data, "serves": data.get("serves", serves_of(vendor))}
        vendor = {**vendor, "city": changes["city"]}
    if "price" in data:
        changes["price"] = check_price(data["price"])
    if "rating" in data:
        changes["rating"] = check_rating(data["rating"])
    if "serves" in data:
        changes["serves"] = check_serves(data["serves"], vendor["category"], vendor["city"])
    # These can be cleared by sending an empty value.
    optional = {
        "portfolio_url": check_link,
        "drive_url": work.check_drive,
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
    for field, (pattern, wanted, upper) in PRIVATE_VENDOR_FIELDS.items():
        if field not in data:
            continue
        value = optional_text(data, field)
        value = value.replace(" ", "") if field != "bank_holder" else value
        value = value.upper() if upper else value
        if not value:
            unset[field] = ""
        elif not re.fullmatch(pattern, value):
            abort(400, f"{field} must be {wanted}")
        else:
            changes[field] = value
    if "agreement_date" in data:
        signed = optional_text(data, "agreement_date")
        if not signed:
            unset["agreement_date"] = ""
        else:
            changes["agreement_date"] = parse_date(signed, "agreement_date")
    if "commission_percent" in data:
        if data["commission_percent"] in (None, ""):  # back to the usual rate
            unset["commission_percent"] = ""
        else:
            changes["commission_percent"] = float(check_percent(data["commission_percent"]))
    if "options" in data:
        options = build_options(data["options"], vendor.get("options", []))
        if options:
            changes["options"] = options
        else:
            unset["options"] = ""
    # With packages, the vendor is listed from the price of the cheapest.
    packages = vendor.get("packages", [])
    if "packages" in data:
        packages = offers.build_packages(data["packages"], packages)
        if packages:
            changes["packages"] = packages
        else:
            unset["packages"] = ""
    if packages:
        cheapest = min(p["price"] for p in packages)
        if "price" in data and changes["price"] != cheapest:
            abort(400, "price comes from the cheapest package: change the packages instead")
        if vendor.get("price") != cheapest or "packages" in data:
            changes["price"] = cheapest
    if "hidden" in data:
        if type(data["hidden"]) is not bool:
            abort(400, "hidden must be true or false")
        changes["hidden"] = data["hidden"]
    if not changes and not unset:
        abort(400, "give at least one of name, city, price, rating, portfolio_url, drive_url, "
                   "hidden, serves, about, contact_name, phone, email, options, packages, "
                   "commission_percent, agreement_date, " + ", ".join(PRIVATE_VENDOR_FIELDS))
    update = {"$set": changes} if changes else {}
    if unset:
        update["$unset"] = unset
    return update


def build_options(value, existing):
    """The vendor's whole list of extras. An extra keeps its id when edited."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        abort(400, "options must be a list of extras, each with a name and a price")
    if len(value) > MAX_OPTIONS:
        abort(400, f"options can list at most {MAX_OPTIONS} extras")
    unused = {option["id"] for option in existing}
    options, names = [], set()
    for entry in value:
        name = optional_text(entry, "name", MAX_OPTION_NAME)
        if not name:
            abort(400, "every extra needs a name")
        if name.casefold() in names:
            abort(400, f"options lists {name} twice")
        names.add(name.casefold())
        price = entry.get("price")
        if type(price) is not int or not 0 <= price <= 10**9:
            abort(400, f"price of {name} must be a whole number of rupees, 0 if it is free")
        known = entry.get("id")
        if isinstance(known, str) and known in unused:
            unused.discard(known)
        else:
            known = secrets.token_hex(4)
        options.append({"id": known, "name": name, "price": price})
    return options


def chosen_options(item, vendor):
    """The extras asked for with this vendor, as the vendor lists them now."""
    wanted = item.get("option_ids")
    if wanted is None:
        return []
    if (not isinstance(wanted, list) or len(wanted) > MAX_OPTIONS
            or not all(isinstance(entry, str) for entry in wanted)
            or len(set(wanted)) != len(wanted)):
        abort(400, "option_ids must be a list of different extras")
    options = [o for o in vendor.get("options", []) if o["id"] in wanted]
    if len(options) != len(wanted):
        abort(400, f"{vendor['name']} no longer offers an extra you chose")
    return options


def build_payment(data, booking):
    """One entry of money received or refunded, as typed by the founder."""
    kind = data.get("kind", "received")
    if kind not in money.KINDS:
        abort(400, "kind must be one of: " + ", ".join(money.KINDS))
    amount = data.get("amount")
    if type(amount) is not int or not 0 < amount <= 10**12:
        abort(400, "amount must be a whole number of rupees above 0")
    method = data.get("method")
    if method not in money.METHODS:
        abort(400, "method must be one of: " + ", ".join(money.METHODS))
    day = parse_date(required_text(data, "date"), "date")
    if day > today():
        abort(400, "date cannot be in the future")
    asked = booking["created_at"].astimezone(IST).date().isoformat()
    if day < days_after(asked, -366):
        abort(400, "date cannot be more than a year before the request was made")
    reference = optional_text(data, "reference", MAX_REFERENCE)
    return {"kind": kind, "amount": amount, "method": method, "date": day,
            **({"reference": reference} if reference else {})}


def invoice_date(booking, kind):
    """A numbered invoice keeps its date; a pro forma is dated the day it is made."""
    if kind == "invoice" and "invoiced_at" in booking:
        return booking["invoiced_at"].astimezone(IST).date().isoformat()
    return today()


def build_gst(data, booking, business):
    """GST for one booking's invoice, from the founder's saved details."""
    if not all(business.get(name) for name in site_settings.NEEDED_FOR_GST):
        abort(400, "add your business name, address and GSTIN under Settings first")
    rate = check_gst_rate(data.get("rate"))
    mode = data.get("mode")
    if mode not in site_settings.GST_MODES:
        abort(400, "mode must be one of: " + ", ".join(site_settings.GST_MODES))
    tax_type = data.get("tax_type")
    if tax_type not in site_settings.TAX_TYPES:
        abort(400, "tax_type must be one of: " + ", ".join(site_settings.TAX_TYPES))
    _, tax = money.gst_figures(booking["total"], rate, mode)
    return {
        "rate": rate, "mode": mode, "tax_type": tax_type,
        "added": tax if mode == "extra" else 0,
        **{name: business[name] for name in site_settings.TEXT_FIELDS if business.get(name)},
    }


def check_gst_rate(rate):
    if (type(rate) not in (int, float) or not 0 < rate <= site_settings.MAX_GST_RATE
            or round(rate, 2) != rate):
        abort(400, f"rate must be a percentage above 0, at most {site_settings.MAX_GST_RATE}")
    return rate


def build_settings(data):
    """The settings the founder changed: the theme, the GST details or both."""
    changes = {}
    if "theme" in data:
        if data["theme"] not in list(site_settings.THEMES):
            abort(400, "theme must be one of: " + ", ".join(site_settings.THEMES))
        changes["theme"] = data["theme"]
    if "invoice" in data:
        given = data["invoice"]
        if not isinstance(given, dict):
            abort(400, "invoice must be the GST details")
        kept = {}
        for name, longest in site_settings.TEXT_FIELDS.items():
            value = optional_text(given, name, longest)
            if value:
                kept[name] = value
        if "gstin" in kept:
            kept["gstin"] = kept["gstin"].upper()
            if not site_settings.GSTIN.fullmatch(kept["gstin"]):
                abort(400, "gstin must be the 15 characters of your GST number")
        if "sac" in kept and not re.fullmatch(r"[0-9]{4,8}", kept["sac"]):
            abort(400, "sac must be 4 to 8 digits")
        if given.get("rate") not in (None, ""):
            kept["rate"] = check_gst_rate(given["rate"])
        for name, allowed in (("mode", site_settings.GST_MODES),
                              ("tax_type", site_settings.TAX_TYPES)):
            if given.get(name) not in (None, ""):
                if given[name] not in allowed:
                    abort(400, f"{name} must be one of: " + ", ".join(allowed))
                kept[name] = given[name]
        changes["invoice"] = kept
    if "alerts_email" in data:
        given = data["alerts_email"]
        changes["alerts_email"] = (check_email(data, "alerts_email")
                                   if isinstance(given, str) and given.strip() else "")
    if not changes:
        abort(400, "give at least one of theme, invoice, alerts_email")
    return changes


def build_payouts(data, booking):
    """([(vendor id, amount)], how it was sent) from the sharing form."""
    splits = data.get("splits")
    if not isinstance(splits, list) or not splits or len(splits) > len(booking["items"]):
        abort(400, "splits must list the vendors paid, each once")
    chosen = []
    for split in splits:
        vendor_id = split.get("vendor_id") if isinstance(split, dict) else None
        if not isinstance(vendor_id, str) or not ObjectId.is_valid(vendor_id):
            abort(400, "splits must name a vendor of this booking")
        amount = split.get("amount")
        if type(amount) is not int or not 0 < amount <= 10**12:
            abort(400, "amount must be a whole number of rupees above 0")
        chosen.append((ObjectId(vendor_id), amount))
    if len({vendor_id for vendor_id, _ in chosen}) != len(chosen):
        abort(400, "splits must list the vendors paid, each once")
    # the date, method and reference follow the same rules as money received
    entry = build_payment({**data, "kind": "received", "amount": 1}, booking)
    return chosen, {key: entry[key] for key in ("method", "date", "reference") if key in entry}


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
        extras = chosen_options(requested, vendor)
        package = offers.chosen_package(requested, vendor)
        base = package["price"] if package else vendor["price"]
        items.append(
            {
                "vendor_id": vendor["_id"],
                "service_date": service_date(requested, vendor, event_date),
                "price": base + sum(extra["price"] for extra in extras),
                "rate": float(vendor.get("commission_percent", commission_percent)),
                **({"package": package} if package else {}),
                **({"options": extras} if extras else {}),
            }
        )

    for item, (_, vendor) in zip(items, chosen):
        day = item["service_date"]
        if vendor["_id"] in unavailable_vendor_ids(db, day):
            abort_unavailable(vendor, day)

    total = sum(item["price"] for item in items)
    cuts = money.commission_cuts([i["price"] for i in items], [i["rate"] for i in items])
    for item, cut in zip(items, cuts):
        item["cut"] = cut
    # What the family saw. A price may have changed while they filled in the form.
    seen = data.get("expected_total")
    if seen is not None and seen != total:
        abort(400, "prices have changed: please check your bundle and send it again")
    # A code or a bigger bundle: it comes out of our commission only.
    discount, code, _ = growth.discount_for(db, data.get("discount_code") or "", total,
                                            sum(cuts), len(items))
    if code:
        growth.use_code(db, code)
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
        "total": total - discount,
        "commission": sum(cuts) - discount,
        **({"discount": discount} if discount else {}),
        **({"promo_code": code} if code else {}),
        "created_at": now,
        "consent_at": now,
        "notice_version": NOTICE_VERSION,
        "phone_key": phone_key,
        **({"phone_verified": True} if phone_check is not None else {}),
        **({"guests": guests} if guests else {}),
        "items": items,
    }


def guest_count(value):
    """How many people are coming, if the family said."""
    if value is None or value == "":
        return None
    if type(value) is not int or not 1 <= value <= MAX_GUESTS:
        abort(400, f"guests must be a whole number from 1 to {MAX_GUESTS}")
    return value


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
    for row, item in zip(shared["items"], booking["items"]):
        if "cut" in item:
            row["cut"], row["rate"] = item["cut"], item["rate"]
        if item.get("package"):
            row["package_id"] = item["package"]["id"]
        if item.get("answer"):  # what the vendor said from their own page
            row["answer"] = item["answer"]
            row["answered_at"] = item["answered_at"].isoformat()
            if item.get("answer_note"):
                row["answer_note"] = item["answer_note"]
    return team.booking_for_role({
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
        **({"confirmed_at": booking["confirmed_at"].isoformat()} if "confirmed_at" in booking else {}),
        **({"completed_at": booking["completed_at"].isoformat()} if "completed_at" in booking else {}),
        **({"refund": refunds.refund_json(booking, [])} if booking.get("cancel_terms") else {}),
        **({"promo_code": booking["promo_code"]} if "promo_code" in booking else {}),
        **money.money_json(booking),
        **office.private_json(booking),
    })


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
        **({"discount": booking["discount"]} if booking.get("discount") else {}),
        **({"gst_added": booking["gst"]["added"], "payable": money.payable(booking)}
           if booking.get("gst", {}).get("added") else {}),
        **({"emailed": True} if "emailed_at" in booking else {}),
        "items": [
            {
                "vendor_id": str(item["vendor_id"]),
                "vendor_name": vendors[item["vendor_id"]]["name"],
                "category": vendors[item["vendor_id"]]["category"],
                "service_date": item["service_date"],
                "price": item["price"],
                **({"package": offers.package_json(item["package"])} if item.get("package") else {}),
                **({"options": [{"name": o["name"], "price": o["price"]}
                                for o in item["options"]]} if item.get("options") else {}),
            }
            for item in booking["items"]
        ],
    }


def admin_vendor_json(vendor):
    fields = ("contact_name", "phone", "email", "commission_percent", "agreement_date",
              *PRIVATE_VENDOR_FIELDS)
    private = {key: vendor[key] for key in fields if key in vendor}
    if "portal_key" in vendor:
        private["has_link"] = True
    return team.vendor_for_role(
        {**vendor_json(vendor), **private, "hidden": vendor.get("hidden", False),
         "documents": checks.documents_json(vendor),
         **({"waiting_photos": work.urls(vendor["waiting_photos"])}
            if vendor.get("waiting_photos") else {}),
         **({"proposal": proposal_json(vendor)} if vendor.get("proposal") else {}),
         **({"featured_until": vendor["featured_until"]} if vendor.get("featured_until") else {})})


def proposal_json(vendor):
    """What the vendor asked to change from their own page, beside what is shown now."""
    proposal = vendor["proposal"]
    return {"changes": proposal.get("set", {}), "removed": proposal.get("unset", []),
            "sent_at": proposal["sent_at"].isoformat()}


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
        **({"featured": True} if growth.is_featured(vendor) else {}),
        **({"portfolio_url": link} if link else {}),
        **({"drive_url": vendor["drive_url"]} if vendor.get("drive_url") else {}),
        **({"work_photos": work.urls(vendor["work_photos"])} if vendor.get("work_photos") else {}),
        **({"about": vendor["about"]} if vendor.get("about") else {}),
        **({"options": vendor["options"]} if vendor.get("options") else {}),
        **({"packages": vendor["packages"]} if vendor.get("packages") else {}),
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
