"""HTTPS rules, security headers, size limits and safe error handling.

Plain HTTP is accepted only from this computer (for development). Anyone else
must use HTTPS. The certificate belongs to a reverse proxy or hosting service in
front of the app; set TRUST_PROXY=1 when there is one.
"""

import hashlib
import hmac
import ipaddress
import os
import re
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import abort, jsonify, redirect, request
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

MAX_BODY_BYTES = 64 * 1024

# Signing in to the admin page with a username and password.
MIN_PASSWORD_LENGTH = 12
PASSWORD_METHOD = "pbkdf2:sha256:600000"
SESSION_SECONDS = 12 * 3600

LOCAL_NAMES = ("localhost", "127.0.0.1", "::1")
RELAYED_BY_PROXY = ("X-Forwarded-For", "X-Forwarded-Proto", "X-Forwarded-Host",
                    "X-Real-IP", "Forwarded")

HEADERS = {
    # Only our own files may load or run, and no other site may frame the pages.
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'none'; object-src 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# Browsers that have used HTTPS once will not try plain HTTP again for a year.
HSTS = "max-age=31536000"


class RateLimiter:
    """Counts recent events per key, in memory, so no addresses are stored.

    Counts are per server process and start again after a restart.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.events = {}
        self.tidy_at = 10_000
        self.lock = threading.Lock()

    def take(self, key, limit, window):
        """Record one event. Returns False, recording nothing, if over limit."""
        now = self.clock()
        with self.lock:
            if len(self.events) > self.tidy_at:  # forget quiet callers
                self.events = {
                    k: v for k, v in self.events.items() if v and v[-1] > now - 3600
                }
                # Not again on every request if most of them are still active.
                self.tidy_at = max(10_000, 2 * len(self.events))
            times = self.events.setdefault(key, deque())
            while times and times[0] <= now - window:
                times.popleft()
            if len(times) >= limit:
                return False
            times.append(now)
            return True

    def give_back(self, key):
        """Undo the latest take(), for an event that did not happen after all."""
        with self.lock:
            if self.events.get(key):
                self.events[key].pop()


class SharedRateLimiter:
    """The same counting, kept in the database, for hosts that run several copies
    of the app or restart it often. Addresses and phone numbers are stored only
    as a keyed hash, and MongoDB removes each record once its time has passed.
    """

    def __init__(self, collection, secret, clock=lambda: datetime.now(timezone.utc)):
        self.collection = collection
        self.secret = secret.encode()
        self.clock = clock
        collection.create_index("expires_at", expireAfterSeconds=0)

    def _id(self, key):
        return hmac.new(self.secret, repr(key).encode(), hashlib.sha256).hexdigest()

    def take(self, key, limit, window):
        """Record one event. Returns False, recording nothing, if over limit."""
        now = self.clock()
        since = now - timedelta(seconds=window)
        # One update, so requests arriving together cannot all slip through.
        steps = [
            {"$set": {"events": {"$filter": {
                "input": {"$ifNull": ["$events", []]},
                "cond": {"$gt": ["$$this", since]},
            }}}},
            {"$set": {"allowed": {"$lt": [{"$size": "$events"}, limit]}}},
            {"$set": {
                "events": {"$cond": [
                    "$allowed", {"$concatArrays": ["$events", [now]]}, "$events"]},
                "expires_at": now + timedelta(seconds=window),
            }},
        ]
        for attempt in (1, 2):
            try:
                record = self.collection.find_one_and_update(
                    {"_id": self._id(key)}, steps, upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                return record["allowed"]
            except DuplicateKeyError:  # two first requests at once: try again
                if attempt == 2:
                    raise

    def give_back(self, key):
        """Undo the latest take(), for an event that did not happen after all."""
        self.collection.update_one({"_id": self._id(key)}, {"$pop": {"events": 1}})


def client_key():
    """Whom to count requests against: a household rather than an exact address."""
    value = (request.remote_addr or "").strip()
    # Some proxies add the port: "203.0.113.9:5000" or "[2001:db8::1]:5000".
    if value.startswith("["):
        value = value[1:].partition("]")[0]
    elif value.count(":") == 1:
        value = value.partition(":")[0]
    try:
        address = ipaddress.ip_address(value.partition("%")[0])
    except ValueError:
        return value
    if address.version == 4:
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    # One IPv6 connection owns a whole /64 and can change address at will.
    return str(ipaddress.ip_network(f"{address}/64", strict=False))


def init_security(app):
    """Call before routes and other request hooks are added."""
    trust_proxy = _flag("TRUST_PROXY")
    if trust_proxy:
        # One proxy in front: take the scheme and client address from it.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    hosts = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",")]
    app.config["TRUSTED_HOSTS"] = [h for h in hosts if h] or None
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES

    @app.before_request
    def require_https():
        if request.is_secure:
            return None
        if not trust_proxy and _from_this_computer():
            # A website can point its own name at 127.0.0.1 and reach us through
            # the visitor's browser (DNS rebinding), so check the name used.
            if app.config["TRUSTED_HOSTS"] or _host_name() in LOCAL_NAMES:
                return None
            abort(400, "unknown host name")
        is_page = not request.path.startswith("/api/")
        if is_page and request.method in ("GET", "HEAD"):
            return redirect("https://" + request.url.split("://", 1)[1], code=308)
        # Never redirect API calls: the data has already crossed in the clear.
        abort(400, "this request must use HTTPS")

    @app.after_request
    def add_headers(response):
        for name, value in HEADERS.items():
            # A page may set its own content policy or referrer rule (/account does).
            if name in ("Content-Security-Policy", "Referrer-Policy"):
                response.headers.setdefault(name, value)
            else:
                response.headers[name] = value
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = HSTS
        if request.path.startswith("/api/"):  # may hold names and phone numbers
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(Exception)
    def unexpected_error(error):
        # Log where it failed but not the message, which can quote what a
        # customer typed, including their phone number.
        app.logger.error(
            "%s on %s %r\n%s",
            type(error).__name__,
            request.method,
            request.path,
            "".join(traceback.format_tb(error.__traceback__)),
        )
        return jsonify(error="something went wrong on our side"), 500


def _flag(name):
    value = os.environ.get(name, "").strip()
    if value not in ("", "0", "1"):
        raise ValueError(f"{name} must be 0 or 1, got {value!r}")
    return value == "1"


def _host_name():
    try:
        return urlsplit(f"//{request.host}").hostname
    except ValueError:
        return None


def _from_this_computer():
    # A forwarded header means a proxy relayed this from somewhere else.
    if any(h in request.headers for h in RELAYED_BY_PROXY):
        return False
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


def hash_password(password):
    """What is stored instead of the password: it cannot be turned back."""
    return generate_password_hash(password, method=PASSWORD_METHOD)


class AdminLogin:
    """One username and password, exchanged for a session that lapses.

    Sessions are signed rather than stored, so that every copy of the app accepts
    them. Changing the password or the admin key ends them all.
    """

    def __init__(self, username, password_hash, extra_secret="", clock=time.time):
        self.username = username
        self.password_hash = password_hash
        self._clock = clock
        self._secret = hashlib.sha256(
            f"admin-session\0{password_hash}\0{extra_secret}".encode()).digest()

    def password_is_right(self, username, password):
        for value in (username, password):
            if not isinstance(value, str) or len(value) > 200:
                return False
        try:
            name, secret = username.encode(), password.encode()
        except UnicodeEncodeError:  # half of a character pair
            return False
        right_name = hmac.compare_digest(name, self.username.encode())
        # Checked even for a wrong name, so the time taken tells nothing.
        return check_password_hash(self.password_hash, secret.decode()) and right_name

    def derived(self, purpose):
        """A secret for another use, which changes when this one does."""
        return hmac.new(self._secret, purpose.encode(), hashlib.sha256).digest()

    def _sign(self, expires):
        return hmac.new(self._secret, str(expires).encode(), hashlib.sha256).hexdigest()

    def issue(self):
        expires = int(self._clock()) + SESSION_SECONDS
        return f"s1.{expires}.{self._sign(expires)}"

    def accepts(self, session):
        match = re.fullmatch(r"s1\.([0-9]{1,12})\.([0-9a-f]{64})", session)
        if not match:
            return False
        expires = int(match[1])
        return (hmac.compare_digest(self._sign(expires), match[2])
                and self._clock() < expires)


def admin_login_from_env(admin_key):
    """The sign-in the settings describe, or None when only the key is used."""
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password_hash = os.environ.get("ADMIN_PASSWORD_HASH", "").strip()
    if not username and not password_hash:
        return None
    if not username or not password_hash:
        raise ValueError("ADMIN_USERNAME and ADMIN_PASSWORD_HASH must be set together")
    if not password_hash.startswith("pbkdf2:") or password_hash.count("$") != 2:
        raise ValueError("ADMIN_PASSWORD_HASH is not a password hash: "
                         "make one with set_admin_login.py")
    return AdminLogin(username, password_hash, admin_key)
