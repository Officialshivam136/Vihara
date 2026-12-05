"""Phone check by one-time code: a booking is accepted only from a phone that
received a code, by SMS or on WhatsApp, and typed it back.

Set OTP_PROVIDER to:
  twilio   Twilio Verify sends and checks the code (needed online)
  console  test mode on this computer: the code is printed in the server window
  off      no phone check

OTP_CHANNELS says how codes can be sent: sms (the default), whatsapp, or both as
"whatsapp,sms", the first being offered first. Twilio sends WhatsApp codes only
from your own approved WhatsApp sender (README, "Codes on WhatsApp").

A correct code earns a short-lived token, signed by the server, that the booking
request must carry. Nothing is stored for it, so any copy of the app can check it.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from config import whole_number

TOKEN_SECONDS = 30 * 60
CODE_PATTERN = r"[0-9]{4,10}"
MIN_SECRET_LENGTH = 32
CHANNELS = ("sms", "whatsapp")


class OtpError(Exception):
    """The code service could not be used. `status` is its HTTP status, if any."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class TwilioVerify:
    """https://www.twilio.com/docs/verify/api: Twilio makes, sends and checks codes."""

    URL = "https://verify.twilio.com/v2/Services/{}/{}"

    def __init__(self, account_sid, auth_token, service_sid, opener=urllib.request.urlopen):
        login = f"{account_sid}:{auth_token}".encode()
        self.authorization = "Basic " + base64.b64encode(login).decode()
        self.service_sid = service_sid
        self.opener = opener

    def send(self, phone, channel="sms"):
        self._post("Verifications", {"To": phone, "Channel": channel})

    def check(self, phone, code):
        try:
            reply = self._post("VerificationCheck", {"To": phone, "Code": code})
        except OtpError as error:
            if error.status == 404:  # expired, already used, or too many tries
                return False
            raise
        return reply.get("status") == "approved"

    def _post(self, resource, fields):
        request = urllib.request.Request(
            self.URL.format(self.service_sid, resource),
            data=urllib.parse.urlencode(fields).encode(),
            headers={"Authorization": self.authorization},
        )
        try:
            with self.opener(request, timeout=10) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            # The reply can quote the phone number, so only the numbers are kept.
            raise OtpError(f"SMS service answered {error.code}{_error_code(error)}",
                           error.code) from None
        except (OSError, ValueError):  # no connection, timeout, unreadable reply
            raise OtpError("SMS service could not be reached") from None


def _error_code(error):
    try:
        return f" (Twilio error {int(json.load(error)['code'])})"
    except (OSError, ValueError, KeyError, TypeError):
        return ""


class ConsoleSender:
    """Test mode on this computer only: nothing is sent, the code is printed."""

    def __init__(self, show=print, clock=time.monotonic):
        self.show = show
        self.clock = clock
        self.codes = {}

    def send(self, phone, channel="sms"):
        code = f"{secrets.randbelow(10**6):06d}"
        self.codes[phone] = [code, self.clock() + 600, 5]  # 10 minutes, 5 tries
        by = "WhatsApp" if channel == "whatsapp" else "SMS"
        self.show(f"TEST MODE: the {by} code for the phone ending {phone[-4:]} is {code}")

    def check(self, phone, code):
        entry = self.codes.get(phone)
        if entry is None or self.clock() > entry[1] or entry[2] < 1:
            return False
        entry[2] -= 1
        if not hmac.compare_digest(entry[0].encode(), code.encode()):
            return False
        del self.codes[phone]  # a code works once
        return True


class PhoneCheck:
    def __init__(self, sender, secret, country_codes=("91",), daily_limit=100,
                 clock=time.time, channels=("sms",)):
        self.sender = sender
        self.channels = tuple(channels)
        self.secret = secret.encode()
        self.country_codes = tuple(country_codes)
        self.daily_limit = daily_limit
        self.clock = clock

    def international(self, phone):
        """"+919876543210" from what was typed, or None if we will not text it.

        Only the listed countries: codes sent to expensive numbers abroad are a
        common way to run up a business's SMS bill.
        """
        phone = phone.strip() if isinstance(phone, str) else ""
        if len(phone) > 30 or not re.fullmatch(r"\+?[0-9 -]+", phone):
            return None
        digits = re.sub(r"[^0-9]", "", phone)
        if not phone.startswith("+"):  # typed as it is dialled within India
            if len(digits) == 11 and digits.startswith("0"):
                digits = digits[1:]
            if len(digits) == 10:
                digits = "91" + digits
        if not 10 <= len(digits) <= 15 or not digits.startswith(self.country_codes):
            return None
        # Indian mobile numbers: ten digits starting 6 to 9.
        if digits.startswith("91") and not re.fullmatch(r"91[6-9][0-9]{9}", digits):
            return None
        return "+" + digits

    def issue_token(self, number):
        expires = int(self.clock()) + TOKEN_SECONDS
        return f"{expires}.{self._sign(number, expires)}"

    def token_is_valid(self, token, number):
        if not isinstance(token, str) or not re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{64}", token):
            return False
        expires, signature = token.split(".")
        return (int(expires) >= self.clock()
                and hmac.compare_digest(signature, self._sign(number, int(expires))))

    def _sign(self, number, expires):
        message = f"phone-checked|{number}|{expires}".encode()
        return hmac.new(self.secret, message, hashlib.sha256).hexdigest()


def from_env(online):
    """The phone check the settings ask for, or None for no check."""
    provider = os.environ.get("OTP_PROVIDER", "").strip().lower()
    if not provider:
        if online:
            raise ValueError("OTP_PROVIDER must be set when online: twilio "
                             "(or off to take bookings without a phone check)")
        return None
    if provider == "off":
        return None
    if provider == "console":
        if online:
            raise ValueError("OTP_PROVIDER=console shows codes in the log: "
                             "it is only for testing on this computer")
        sender = ConsoleSender(show=lambda text: print(text, flush=True))
    elif provider == "twilio":
        names = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_VERIFY_SERVICE_SID")
        values = [os.environ.get(name, "").strip() for name in names]
        missing = [name for name, value in zip(names, values) if not value]
        if missing:
            raise ValueError(f"OTP_PROVIDER=twilio also needs {', '.join(missing)}")
        if not re.fullmatch(r"VA[A-Za-z0-9]+", values[2]):
            raise ValueError("TWILIO_VERIFY_SERVICE_SID must start with VA")
        sender = TwilioVerify(*values)
    else:
        raise ValueError("OTP_PROVIDER must be twilio, console or off")

    secret = os.environ.get("OTP_SECRET", "").strip()
    if secret and len(secret) < MIN_SECRET_LENGTH:
        raise ValueError(f"OTP_SECRET must be at least {MIN_SECRET_LENGTH} characters")
    if not secret:
        if online:  # several copies of the app must agree on it
            raise ValueError("OTP_SECRET must be set when online: a long random text")
        secret = secrets.token_hex(32)

    codes = os.environ.get("OTP_COUNTRY_CODES", "91").split(",")
    codes = [code.strip().lstrip("+") for code in codes if code.strip()]
    if not codes or not all(re.fullmatch(r"[1-9][0-9]{0,3}", code) for code in codes):
        raise ValueError("OTP_COUNTRY_CODES must look like 91 or 91,971")
    channels = os.environ.get("OTP_CHANNELS", "").lower().split(",")
    channels = list(dict.fromkeys(name.strip() for name in channels if name.strip())) or ["sms"]
    if not set(channels) <= set(CHANNELS):
        raise ValueError("OTP_CHANNELS must be sms, whatsapp or whatsapp,sms")
    return PhoneCheck(sender, secret, codes, whole_number("OTP_DAILY_LIMIT", 100, minimum=1),
                      channels=channels)
