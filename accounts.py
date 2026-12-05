"""Optional sign-in for families, with Clerk (clerk.com).

Booking never needs an account. A family who signs in on /account sees the
bookings made with an email address Clerk has verified as theirs.

Switched on by CLERK_PUBLISHABLE_KEY and CLERK_SECRET_KEY (set_clerk.py asks for
them). Without them there is no sign-in anywhere.
"""

import base64
import binascii
import json
import os
import re
import urllib.error
import urllib.request

import jwt

API = "https://api.clerk.com/v1"
AGENT = {"User-Agent": "booking-app/1.0"}  # Clerk refuses Python's own
TIMEOUT = 10
CLOCK_LEEWAY = 10  # seconds
_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
_USER_ID = re.compile(r"user_[A-Za-z0-9]{1,64}")


class NotSignedIn(Exception):
    """The session token is missing, forged, expired or meant for another site."""


class ClerkDown(Exception):
    """Clerk could not be asked. The message says nothing about the family."""


def frontend_host(publishable_key):
    """The Clerk address the key points at: it is written inside the key."""
    match = re.fullmatch(r"pk_(test|live)_([A-Za-z0-9+/=]+)", publishable_key)
    if match:
        encoded = match[2] + "=" * (-len(match[2]) % 4)
        try:
            host = base64.b64decode(encoded, validate=True).decode("ascii")
        except (binascii.Error, UnicodeDecodeError):
            host = ""
        # It goes into a security header, so only a plain host name will do.
        if host.endswith("$") and _HOST.fullmatch(host[:-1]):
            return host[:-1]
    raise ValueError("CLERK_PUBLISHABLE_KEY is not a Clerk publishable key (pk_...)")


def ask_clerk(path, secret_key):
    """GET from Clerk's server API."""
    request = urllib.request.Request(
        API + path, headers={**AGENT, "Authorization": f"Bearer {secret_key}"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise ClerkDown(f"Clerk answered {error.code}") from None
    except (OSError, ValueError) as error:
        raise ClerkDown(type(error).__name__) from None


class Accounts:
    def __init__(self, publishable_key, secret_key, fetch=ask_clerk, keys=None):
        if not re.fullmatch(r"sk_(test|live)_[A-Za-z0-9]+", secret_key):
            raise ValueError("CLERK_SECRET_KEY is not a Clerk secret key (sk_...)")
        self.publishable_key = publishable_key
        self.host = frontend_host(publishable_key)
        if publishable_key.split("_")[1] != secret_key.split("_")[1]:
            raise ValueError("the two Clerk keys must both be test keys or both live keys")
        self.testing = publishable_key.startswith("pk_test_")
        self._secret_key = secret_key
        self._fetch = fetch
        # Clerk's public keys, remembered for a few minutes at a time.
        self._keys = keys or jwt.PyJWKClient(
            f"https://{self.host}/.well-known/jwks.json", headers=AGENT, timeout=TIMEOUT)

    def user_id(self, token, origins):
        """Who the session token belongs to, if it is genuine and meant for us."""
        try:
            key = self._keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=["RS256"], issuer=f"https://{self.host}",
                leeway=CLOCK_LEEWAY, options={"require": ["exp", "nbf", "iss", "sub"]})
        except jwt.PyJWKClientConnectionError:
            raise ClerkDown("Clerk's public key could not be fetched") from None
        except jwt.PyJWTError:
            raise NotSignedIn() from None
        # azp is the website the token was made for.
        if "azp" in claims and claims["azp"] not in origins:
            raise NotSignedIn()
        if not _USER_ID.fullmatch(str(claims["sub"])) or claims.get("sts") == "pending":
            raise NotSignedIn()
        return claims["sub"]

    def verified_emails(self, user_id):
        """The addresses Clerk has checked belong to this person, lower case."""
        user = self._fetch(f"/users/{user_id}", self._secret_key)
        try:
            return sorted({
                entry["email_address"].lower()
                for entry in user["email_addresses"]
                if (entry.get("verification") or {}).get("status") == "verified"
            })
        except (KeyError, TypeError, AttributeError):
            raise ClerkDown("Clerk's answer was not as expected") from None

    def content_security_policy(self):
        """Looser than the rest of the site, as Clerk needs, and for /account only."""
        clerk = f"https://{self.host}"
        protect = "https://*.protect.clerk.com"
        robots = "https://challenges.cloudflare.com"  # keeps automated sign-ups out
        return "; ".join((
            "default-src 'self'",
            f"script-src 'self' {clerk} {robots} {protect}",
            f"connect-src 'self' {clerk} {protect}:*",
            "img-src 'self' data: https://img.clerk.com",
            "style-src 'self' 'unsafe-inline'",  # Clerk draws its form this way
            "worker-src 'self' blob:",
            f"frame-src 'self' {robots} {protect}",
            "form-action 'self'",
            "base-uri 'none'",
            "object-src 'none'",
            "frame-ancestors 'none'",
        ))


def from_env():
    """What the settings describe, or None when sign-in is not set up."""
    publishable = os.environ.get("CLERK_PUBLISHABLE_KEY", "").strip()
    secret = os.environ.get("CLERK_SECRET_KEY", "").strip()
    if not publishable and not secret:
        return None
    if not publishable or not secret:
        raise ValueError("CLERK_PUBLISHABLE_KEY and CLERK_SECRET_KEY must be set together")
    return Accounts(publishable, secret)
