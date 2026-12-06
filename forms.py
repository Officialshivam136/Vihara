"""Checking what a caller sent. Each refuses with a message naming the field."""

import re
import unicodedata
from datetime import date, timedelta

from flask import abort, request

import mailer as mail

# Characters that can reorder the text around them on screen.
DIRECTION_OVERRIDES = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))}


def json_object():
    try:
        data = request.get_json(silent=True)
    except RecursionError:  # brackets nested thousands deep
        data = None
    if not isinstance(data, dict):
        abort(400, "request body must be a JSON object")
    return data


def parse_date(value, field):
    """Check that value is a real "YYYY-MM-DD" date and return it unchanged."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:  # right shape, impossible date such as 2030-02-30
            pass
    abort(400, f"{field} must be a valid date in YYYY-MM-DD format")


def days_after(day, count):
    try:
        return (date.fromisoformat(day) + timedelta(days=count)).isoformat()
    except OverflowError:  # close to the year 9999
        return date.max.isoformat()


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


def check_percent(value, field="commission_percent"):
    """A rate from 0 to 100 with at most two decimals."""
    if type(value) not in (int, float) or not 0 <= value <= 100 or round(value, 2) != value:
        abort(400, f"{field} must be a percentage from 0 to 100")
    return value
