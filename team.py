"""Who is using the admin page, what they may do, and a record of what was done.

The owner signs in with the admin key or the username and password from the
server's settings. The owner can add staff, who are one of:

    manager    everything except settings, staff, backups and the activity log
    bookings   bookings, notes and blocked dates, with no money shown

Every admin route is listed in ROUTES. One that is not listed is the owner's only.
"""

import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, g, jsonify, request
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash

from forms import check_email, check_phone, json_object, required_text
from security import MIN_PASSWORD_LENGTH, SESSION_SECONDS, client_key, hash_password

STAFF_ROLES = ("manager", "bookings")
TRUST_SECONDS = 30 * 86400  # a device that typed a code is trusted this long
PENDING_SECONDS = 10 * 60  # to type the code after the password
CODES_PER_PERSON = 5  # an hour
CODE_CHECKS_PER_PERSON = 10  # an hour
RANK = {"bookings": 1, "manager": 2, "owner": 3}
MAX_TARGET = 500

BOOKING = "/api/admin/bookings/<booking_id>"
VENDOR = "/api/admin/vendors/<vendor_id>"

# (method, route): (the least role that may use it, what the activity log says)
ROUTES = {
    ("GET", "/api/admin/me"): ("bookings", None),
    ("GET", "/api/admin/bookings"): ("bookings", None),
    ("POST", "/api/admin/bookings"): ("bookings", "added a booking"),
    ("PATCH", BOOKING): ("bookings", "changed a booking"),
    ("POST", f"{BOOKING}/status"): ("bookings", "changed a booking's status"),
    ("POST", f"{BOOKING}/notes"): ("bookings", "added a note"),
    ("DELETE", f"{BOOKING}/notes/<note_id>"): ("bookings", "deleted a note"),
    ("PUT", f"{BOOKING}/follow-up"): ("bookings", "set a follow-up date"),
    ("PUT", f"{BOOKING}/assign"): ("bookings", "handed a booking to someone"),
    ("GET", "/api/admin/vendors"): ("bookings", None),
    ("GET", f"{VENDOR}/blackouts"): ("bookings", None),
    ("POST", f"{VENDOR}/blackouts"): ("bookings", "blocked a date"),
    ("DELETE", f"{VENDOR}/blackouts/<day>"): ("bookings", "unblocked a date"),

    ("POST", f"{BOOKING}/email"): ("manager", "emailed an invoice"),
    ("GET", f"{BOOKING}/refund"): ("manager", None),
    ("POST", f"{BOOKING}/erase"): ("manager", "erased a family's details"),
    ("POST", f"{BOOKING}/payments"): ("manager", "recorded money from a family"),
    ("POST", f"{BOOKING}/payments/<entry_id>/void"): ("manager", "struck out a money entry"),
    ("POST", f"{BOOKING}/invoice"): ("manager", None),  # looking at it
    ("PUT", f"{BOOKING}/gst"): ("manager", "put GST on an invoice"),
    ("DELETE", f"{BOOKING}/gst"): ("manager", "took GST off an invoice"),
    ("PUT", f"{BOOKING}/schedule"): ("manager", "changed a payment plan"),
    ("POST", f"{BOOKING}/payouts"): ("manager", "recorded money sent to vendors"),
    ("POST", f"{BOOKING}/payouts/<entry_id>/void"): ("manager", "struck out a vendor payment"),
    ("POST", f"{BOOKING}/payouts/<entry_id>/email"): ("manager", "emailed a vendor receipt"),
    ("POST", f"{BOOKING}/review-link"): ("manager", "made a review link"),
    ("GET", "/api/admin/applications"): ("manager", None),
    ("POST", "/api/admin/applications/<application_id>/approve"): ("manager",
                                                                   "approved a vendor"),
    ("DELETE", "/api/admin/applications/<application_id>"): ("manager", "rejected a vendor"),
    ("POST", "/api/admin/vendors"): ("manager", "added a vendor"),
    ("PATCH", VENDOR): ("manager", "changed a vendor"),
    ("DELETE", VENDOR): ("manager", "deleted a vendor"),
    ("POST", f"{VENDOR}/work-photos"): ("manager", "added a photo of a vendor's work"),
    ("DELETE", f"{VENDOR}/work-photos/<name>"): ("manager", "removed a photo of a vendor's work"),
    ("POST", f"{VENDOR}/link"): ("manager", "made a vendor's private link"),
    ("POST", f"{VENDOR}/waiting-photos/<name>"): ("manager", "approved a vendor's photo"),
    ("DELETE", f"{VENDOR}/waiting-photos/<name>"): ("manager", "turned down a vendor's photo"),
    ("POST", f"{VENDOR}/proposal"): ("manager", "approved a vendor's changes"),
    ("DELETE", f"{VENDOR}/proposal"): ("manager", "turned down a vendor's changes"),
    ("DELETE", f"{VENDOR}/link"): ("manager", "turned off a vendor's private link"),
    ("GET", "/api/admin/reviews"): ("manager", None),
    ("PATCH", "/api/admin/reviews/<review_id>"): ("manager", "decided on a review"),
    ("GET", "/api/admin/requests"): ("manager", None),
    ("POST", "/api/admin/requests"): ("manager", "noted a privacy request"),
    ("PATCH", "/api/admin/requests/<request_id>"): ("manager", "answered a privacy request"),
    ("PUT", "/api/admin/applications/<application_id>/documents/<key>"): (
        "manager", "checked a vendor's document"),
    ("PUT", f"{VENDOR}/documents/<key>"): ("manager", "checked a vendor's document"),
    ("GET", "/api/admin/tickets"): ("manager", None),
    ("POST", "/api/admin/tickets"): ("manager", "opened a ticket"),
    ("PATCH", "/api/admin/tickets/<ticket_id>"): ("manager", "changed a ticket"),
    ("POST", "/api/admin/tickets/<ticket_id>/notes"): ("manager", "added a note to a ticket"),
    ("GET", "/api/admin/enquiries"): ("bookings", None),
    ("POST", "/api/admin/enquiries"): ("bookings", "added an enquiry"),
    ("PATCH", "/api/admin/enquiries/<enquiry_id>"): ("bookings", "changed an enquiry"),
    ("POST", "/api/admin/enquiries/<enquiry_id>/notes"): ("bookings", "added a note to an enquiry"),
    ("DELETE", "/api/admin/enquiries/<enquiry_id>"): ("manager", "deleted an enquiry"),
    ("GET", "/api/admin/quotes"): ("bookings", None),
    ("POST", "/api/admin/quotes"): ("bookings", "made a quote"),
    ("DELETE", "/api/admin/quotes/<key>"): ("bookings", "withdrew a quote"),
    ("GET", "/api/admin/cashflow"): ("manager", None),
    ("GET", "/api/admin/costs"): ("owner", None),
    ("POST", "/api/admin/costs"): ("owner", "added a business cost"),
    ("DELETE", "/api/admin/costs/<cost_id>"): ("owner", "deleted a business cost"),
    ("GET", "/api/admin/promos"): ("manager", None),
    ("POST", f"{VENDOR}/featured"): ("manager", "featured a vendor"),
    ("DELETE", f"{VENDOR}/featured"): ("manager", "stopped featuring a vendor"),
    ("GET", "/api/admin/articles"): ("manager", None),
    ("POST", "/api/admin/articles"): ("manager", "wrote an article"),
    ("PUT", "/api/admin/articles/<article>"): ("manager", "changed an article"),
    ("DELETE", "/api/admin/articles/<article>"): ("manager", "deleted an article"),
    ("GET", "/api/admin/reports"): ("manager", None),
    ("GET", "/api/admin/reminders"): ("manager", None),
    ("POST", "/api/admin/reminders/run"): ("manager", "sent the reminders due today"),
    ("GET", "/api/admin/alerts"): ("bookings", None),
    ("POST", "/api/admin/alerts/run"): ("manager", "sent the team's morning email"),
    ("GET", "/api/admin/export/<kind>.csv"): ("manager", None),
    ("GET", "/api/admin/settings"): ("manager", None),
    ("GET", "/api/admin/content"): ("manager", None),

    ("PATCH", "/api/admin/settings"): ("owner", "changed the settings"),
    ("PATCH", "/api/admin/content"): ("owner", "changed the website"),
    ("POST", "/api/admin/promos"): ("owner", "made a discount code"),
    ("PATCH", "/api/admin/promos/<code>"): ("owner", "turned a discount code on or off"),
    ("PATCH", "/api/admin/pricing"): ("owner", "changed pricing rules"),
    ("POST", "/api/admin/photos"): ("owner", "added a banner photo"),
    ("DELETE", "/api/admin/photos/<photo_id>"): ("owner", "removed a banner photo"),
    ("GET", "/api/admin/backup"): ("owner", None),  # logged by the route itself
    ("GET", "/api/admin/staff"): ("owner", None),
    ("POST", "/api/admin/staff"): ("owner", "added a staff member"),
    ("PATCH", "/api/admin/staff/<staff_id>"): ("owner", "changed a staff member"),
    ("DELETE", "/api/admin/staff/<staff_id>"): ("owner", "removed a staff member"),
    ("GET", "/api/admin/activity"): ("owner", None),
}

# Shown only to those who handle money.
MONEY_KEYS = ("commission", "payable", "paid", "balance", "payments", "paid_out", "held",
              "vendor_money", "payouts", "gst", "invoice_number", "schedule", "overdue", "plan",
              "refund")
VENDOR_MONEY_KEYS = ("commission_percent", "upi_id", "bank_holder", "bank_account",
                     "bank_ifsc", "pan", "agreement_date", "has_link", "waiting_photos",
                     "proposal")

ACTIVITY_DAYS = 365
ACTIVITY_SHOWN = 200

# Checked when no such user exists, so the time taken tells nothing.
_NOBODY = None


def sees_money():
    return g.get("role", "owner") != "bookings"


def booking_for_role(row):
    if sees_money():
        return row
    items = [{k: v for k, v in item.items() if k not in ("cut", "rate")} for item in row["items"]]
    return {**{k: v for k, v in row.items() if k not in MONEY_KEYS}, "items": items}


def vendor_for_role(row):
    if sees_money():
        return row
    return {k: v for k, v in row.items() if k not in VENDOR_MONEY_KEYS}


def record(db, who, role, what, ref=""):
    db.activity.insert_one({"at": datetime.now(timezone.utc), "who": who, "role": role,
                            "what": what, **({"ref": ref} if ref else {})})


class Team:
    """The staff accounts. They need the username and password sign-in."""

    def __init__(self, db, admin_login, clock=time.time):
        self.db = db
        self.admin_login = admin_login
        self.clock = clock

    def _sign(self, text):
        secret = self.admin_login.derived("staff-session")
        return hmac.new(secret, text.encode(), hashlib.sha256).hexdigest()

    def issue(self, member):
        text = f"{member['_id']}.{member['version']}.{int(self.clock()) + SESSION_SECONDS}"
        return f"t1.{text}.{self._sign(text)}"

    def member_for(self, session):
        """The active staff member this session belongs to, or None."""
        if self.admin_login is None:
            return None
        match = re.fullmatch(r"t1\.(([0-9a-f]{24})\.([0-9]{1,9})\.([0-9]{1,12}))\.([0-9a-f]{64})",
                             session)
        if not match or not hmac.compare_digest(self._sign(match[1]), match[5]):
            return None
        if self.clock() >= int(match[4]):
            return None
        # Looked up each time, so removing someone ends their session at once.
        return self.db.staff.find_one(
            {"_id": ObjectId(match[2]), "version": int(match[3]), "active": True})

    def check_password(self, username, password):
        global _NOBODY
        if (not isinstance(username, str) or not isinstance(password, str)
                or len(username) > 200 or len(password) > 200):
            return None
        member = self.db.staff.find_one({"username": username.strip().lower(), "active": True})
        if member is None and _NOBODY is None:
            _NOBODY = hash_password("no such person here")
        try:
            right = check_password_hash(member["password_hash"] if member else _NOBODY, password)
        except UnicodeEncodeError:
            return None
        return member if member and right else None


def owner_phone_from_env(phone_check):
    """ADMIN_PHONE, the owner's mobile for the code at sign-in, or None."""
    typed = os.environ.get("ADMIN_PHONE", "").strip()
    if not typed or phone_check is None:
        return None
    number = phone_check.international(typed)
    if number is None:
        raise ValueError("ADMIN_PHONE must be an Indian mobile number, such as 9876543210")
    return number


class TwoStep:
    """A code to the phone at sign-in, for the owner and staff with a phone number.

    A device that typed a code is trusted for 30 days: it keeps a signed note,
    which stops working when the password or the phone number changes.
    """

    def __init__(self, admin_login, phone_check, owner_phone, clock=time.time):
        self.login = admin_login
        self.phone_check = phone_check
        self.owner_phone = owner_phone
        self.clock = clock

    @property
    def on(self):
        return self.login is not None and self.phone_check is not None

    def phone_for(self, member):
        """None for the owner, or the staff member, with no number to send to."""
        return self.owner_phone if member is None else member.get("phone")

    def _sign(self, text):
        return hmac.new(self.login.derived("two-step"), text.encode(), hashlib.sha256).hexdigest()

    def _note(self, kind, who, version, seconds):
        text = f"{who}.{version}.{int(self.clock()) + seconds}"
        return f"{kind}.{text}.{self._sign(kind + text)}"

    def _read(self, kind, note):
        match = re.fullmatch(kind + r"\.((owner|[0-9a-f]{24})\.([0-9]{1,9})\.([0-9]{1,12}))"
                             r"\.([0-9a-f]{64})", note if isinstance(note, str) else "")
        if (not match or not hmac.compare_digest(self._sign(kind + match[1]), match[5])
                or self.clock() >= int(match[4])):
            return None
        return match[2], int(match[3])

    def trust(self, who, version):
        return self._note("d1", who, version, TRUST_SECONDS)

    def trusted(self, note, who, version):
        return self._read("d1", note) == (who, version)

    def pending(self, who, version):
        return self._note("p1", who, version, PENDING_SECONDS)

    def read_pending(self, note):
        return self._read("p1", note)


def require(staff, admin_key, limiter, wrong):
    """The check before every admin request. `wrong` is (tries, seconds)."""
    limit, window = wrong

    def require_admin_key():
        # Checked by path, so no /api/admin/ route can be added without it.
        if not request.path.startswith("/api/admin"):
            return
        given = request.headers.get("X-Admin-Key", "")
        # No key is not a guess. Counting it would let any website the founder
        # visits lock them out of their own admin page.
        if not given:
            abort(401, "admin key is missing or wrong")
        # Every attempt counts until the key proves right, to stop guessing.
        attempts = ("wrong-key", client_key())
        if not limiter.take(attempts, limit, window):
            abort(429, "too many wrong keys: try again in 15 minutes")
        try:
            key_is_right = bool(admin_key) and hmac.compare_digest(
                given.encode(), admin_key.encode())
        except UnicodeEncodeError:
            key_is_right = False
        login = staff.admin_login
        # The same header carries the session of someone who signed in.
        if key_is_right or (login and login.accepts(given)):
            g.role, g.who, g.me = "owner", "Owner", "owner"
        else:
            member = staff.member_for(given)
            if member is None:
                abort(401, "admin key is missing or wrong")
            g.role, g.who, g.me = member["role"], member["name"], str(member["_id"])
        limiter.give_back(attempts)
        if request.url_rule is None:  # no such address: it will say so
            return
        method = "GET" if request.method == "HEAD" else request.method
        needed = ROUTES.get((method, request.url_rule.rule), ("owner", None))[0]
        if RANK[g.role] < RANK[needed]:
            abort(403, "your sign-in does not allow this: ask the owner")

    return require_admin_key


def staff_json(member):
    return {"id": str(member["_id"]), "username": member["username"], "name": member["name"],
            "role": member["role"], "active": member["active"],
            "email": member.get("email", ""), "phone": member.get("phone", ""),
            "target": member.get("target", 0)}


def check_target(data):
    """Bookings a month someone aims to confirm; 0 for none."""
    target = data.get("target")
    if target in (None, ""):
        return 0
    if type(target) is not int or not 0 <= target <= MAX_TARGET:
        abort(400, f"target must be a whole number of bookings from 0 to {MAX_TARGET}")
    return target


def check_password_choice(data):
    password = data.get("password")
    if not isinstance(password, str) or not MIN_PASSWORD_LENGTH <= len(password) <= 200:
        abort(400, f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    try:
        password.encode()
    except UnicodeEncodeError:
        abort(400, "password contains characters that cannot be saved")
    return password


def check_role(role):
    if role not in STAFF_ROLES:
        abort(400, "role must be one of: " + ", ".join(STAFF_ROLES))
    return role


def register(app, db, staff, limiter, wrong, phone_check=None, owner_phone=None):
    limit, window = wrong
    login = staff.admin_login
    two = TwoStep(login, phone_check, owner_phone)

    def check_staff_phone(data):
        """A staff member's number, as the code service wants it."""
        typed = required_text(data, "phone", 20)
        number = phone_check.international(typed) if phone_check else None
        if phone_check and number is None:
            abort(400, "phone must be an Indian mobile number that can get a code")
        return number or check_phone(typed, "phone")

    @app.after_request
    def keep_a_record(response):
        if (request.method in ("GET", "HEAD") or request.url_rule is None
                or not 200 <= response.status_code < 300 or "role" not in g):
            return response
        what = ROUTES.get((request.method, request.url_rule.rule), (None, None))[1]
        if what:
            args = request.view_args or {}
            ref = args.get("booking_id", "")
            if not ref and ObjectId.is_valid(args.get("vendor_id", "")):
                vendor = db.vendors.find_one({"_id": ObjectId(args["vendor_id"])}, {"name": 1})
                ref = vendor["name"] if vendor else ""
            if not ref and response.is_json:
                body = response.get_json()
                # Names of staff and vendors, but never a family's.
                name = body.get("username") or ("category" in body and body.get("name"))
                ref = name or body.get("id") or ""
            record(db, g.who, g.role, what, ref or g.get("activity_ref", ""))
        return response

    if login:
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
            if not limiter.take(attempts, limit, window):
                abort(429, "too many wrong tries: try again in 15 minutes")
            username, password = data.get("username"), data.get("password")
            member = None
            if not login.password_is_right(username, password):
                member = staff.check_password(username, password)
                if member is None:
                    abort(401, "username or password is wrong")
            limiter.give_back(attempts)
            phone = two.phone_for(member)
            ident = ("owner", 0) if member is None else (str(member["_id"]), member["version"])
            if two.on and phone and not two.trusted(data.get("device"), *ident):
                send_code(ident[0], phone)
                return jsonify(needs_code=True, pending=two.pending(*ident),
                               phone_end=phone[-4:])
            return signed_in(member)

        def signed_in(member, device=None):
            if member is None:
                session, who, role = login.issue(), "Owner", "owner"
            else:
                session, who, role = staff.issue(member), member["name"], member["role"]
            record(db, who, role, "signed in" + (" with a code" if device else ""))
            return jsonify(session=session, **({"device": device} if device else {}))

        def send_code(who, phone):
            if not limiter.take(("sign-in-codes", who), CODES_PER_PERSON, 3600):
                abort(429, "too many codes: try again in an hour")
            if not limiter.take(("code-all",), phone_check.daily_limit, 86400):
                limiter.give_back(("sign-in-codes", who))
                abort(429, "no more codes can be sent today: try again tomorrow")
            try:
                phone_check.sender.send(phone, "sms")
            except Exception as error:  # names no phone number
                limiter.give_back(("sign-in-codes", who))
                limiter.give_back(("code-all",))
                app.logger.error("a sign-in code was not sent: %s", type(error).__name__)
                abort(503, "the code could not be sent: try again shortly")

        @app.post("/api/login/code")
        def sign_in_code():
            """The second step: the code sent to the phone, after the password."""
            if not request.is_json:
                abort(400, "request body must be a JSON object")
            data = json_object()
            attempts = ("wrong-key", client_key())
            if not limiter.take(attempts, limit, window):
                abort(429, "too many wrong tries: try again in 15 minutes")
            found = two.read_pending(data.get("pending")) if two.on else None
            if found is None:
                abort(401, "the sign-in has lapsed: type your password again")
            who, version = found
            member = None
            if who != "owner":
                member = db.staff.find_one({"_id": ObjectId(who), "version": version,
                                            "active": True})
                if member is None:
                    abort(401, "the sign-in has lapsed: type your password again")
            if not limiter.take(("sign-in-checks", who), CODE_CHECKS_PER_PERSON, 3600):
                abort(429, "too many wrong codes: try again in an hour")
            code = data.get("code")
            code = code.strip() if isinstance(code, str) else ""
            if not re.fullmatch(r"[0-9]{4,10}", code):
                abort(400, "code must be the digits we sent you")
            try:
                right = phone_check.sender.check(two.phone_for(member), code)
            except Exception as error:
                app.logger.error("a sign-in code was not checked: %s", type(error).__name__)
                abort(503, "the code could not be checked: try again shortly")
            if not right:
                abort(401, "code is wrong or has expired")
            limiter.give_back(attempts)
            return signed_in(member, device=two.trust(who, version))

    @app.get("/api/admin/me")
    def admin_me():
        # Everyone a booking can be handed to, for every sign-in.
        people = [{"id": "owner", "name": "Owner"}] + [
            {"id": str(m["_id"]), "name": m["name"], **({"target": m["target"]} if m.get("target") else {})}
            for m in db.staff.find({"active": True}).sort("name", 1)]
        return jsonify(role=g.role, name=g.who, me=g.me, team=people)

    @app.put("/api/admin/bookings/<booking_id>/assign")
    def admin_assign_booking(booking_id):
        """Hand a booking to someone, or to nobody."""
        to = json_object().get("to")
        if to in (None, ""):
            update = {"$unset": {"assigned_to": ""}}
        elif to == "owner" or (isinstance(to, str) and ObjectId.is_valid(to) and db.staff.find_one(
                {"_id": ObjectId(to), "active": True})):
            update = {"$set": {"assigned_to": to}}
        else:
            abort(400, "to must be someone on the team")
        if not db.bookings.update_one({"_id": booking_id}, update).matched_count:
            abort(404, "booking not found")
        return jsonify(assigned_to=to or None)

    @app.get("/api/admin/staff")
    def admin_list_staff():
        members = db.staff.find().sort("username", 1)
        return jsonify(staff=[staff_json(m) for m in members], possible=login is not None,
                       two_step={"on": two.on, "owner": bool(two.on and owner_phone)})

    @app.post("/api/admin/staff")
    def admin_add_staff():
        if login is None:
            abort(400, "set up your own username and password first: see set_admin_login.py")
        data = json_object()
        username = required_text(data, "username", 30).lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
            abort(400, "username must be 3 to 30 letters, digits, dots or dashes")
        if username == login.username.lower():
            abort(400, "username is already yours: choose another")
        member = {"username": username, "name": required_text(data, "name", 60),
                  "role": check_role(data.get("role")),
                  **({"email": check_email(data, "email")} if data.get("email") else {}),
                  **({"phone": check_staff_phone(data)} if data.get("phone") else {}),
                  **({"target": check_target(data)} if data.get("target") else {}),
                  "password_hash": hash_password(check_password_choice(data)),
                  "active": True, "version": 1, "created_at": datetime.now(timezone.utc)}
        try:
            db.staff.insert_one(member)
        except DuplicateKeyError:
            abort(400, "username is already taken")
        return jsonify(staff_json(member)), 201

    def member_or_404(staff_id):
        member = db.staff.find_one({"_id": ObjectId(staff_id)}) \
            if ObjectId.is_valid(staff_id) else None
        if member is None:
            abort(404, "staff member not found")
        return member

    @app.patch("/api/admin/staff/<staff_id>")
    def admin_change_staff(staff_id):
        member = member_or_404(staff_id)
        data = json_object()
        changes = {}
        if "name" in data:
            changes["name"] = required_text(data, "name", 60)
        if "role" in data:
            changes["role"] = check_role(data["role"])
        if "active" in data:
            if type(data["active"]) is not bool:
                abort(400, "active must be true or false")
            changes["active"] = data["active"]
        unset = {}
        if "phone" in data:  # a new number ends the devices trusted so far
            if isinstance(data["phone"], str) and data["phone"].strip():
                changes["phone"] = check_staff_phone(data)
            else:
                unset["phone"] = ""
        if "email" in data:
            if isinstance(data["email"], str) and data["email"].strip():
                changes["email"] = check_email(data, "email")
            else:
                unset["email"] = ""
        if "password" in data:
            changes["password_hash"] = hash_password(check_password_choice(data))
        if "target" in data:
            changes["target"] = check_target(data)
        if not changes and not unset:
            abort(400, "give at least one of name, role, active, password, email, phone, target")
        update = {"$set": changes} if changes else {}
        if unset:
            update["$unset"] = unset
        # Ends the sessions they have open, and the devices trusted for codes.
        if set(changes) - {"name", "email", "target"} or "phone" in unset:
            update["$inc"] = {"version": 1}
        db.staff.update_one({"_id": member["_id"]}, update)
        g.activity_ref = member["username"]
        return jsonify(staff_json(db.staff.find_one({"_id": member["_id"]})))

    @app.delete("/api/admin/staff/<staff_id>")
    def admin_delete_staff(staff_id):
        member = member_or_404(staff_id)
        db.staff.delete_one({"_id": member["_id"]})
        g.activity_ref = member["username"]
        return jsonify(deleted=True)

    @app.get("/api/admin/activity")
    def admin_activity():
        rows = db.activity.find().sort("at", -1).limit(ACTIVITY_SHOWN)
        return jsonify(activity=[
            {"at": row["at"].isoformat(), "who": row["who"], "role": row["role"],
             "what": row["what"], **({"ref": row["ref"]} if row.get("ref") else {})}
            for row in rows])
