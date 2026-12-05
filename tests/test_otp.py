"""The phone check: a booking is accepted only after an SMS code."""

import io
import json
import urllib.error

import pytest

import otp
from app import create_app
from helpers import in_days

PHONE = "9876543210"
NUMBER = "+919876543210"
SECRET = "s" * 40


class FakeSender:
    """Stands in for Twilio: remembers what was sent; the right code is 123456."""

    def __init__(self):
        self.sent = []
        self.channels = []
        self.fail = False

    def send(self, number, channel="sms"):
        if self.fail:
            raise otp.OtpError("SMS service answered 500", 500)
        self.sent.append(number)
        self.channels.append(channel)

    def check(self, number, code):
        return number in self.sent and code == "123456"


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def check(sender):
    return otp.PhoneCheck(sender, SECRET, daily_limit=5)


@pytest.fixture
def client(db, check, monkeypatch):
    monkeypatch.setattr(otp, "from_env", lambda online: check)
    return create_app(db, admin_key="k" * 20).test_client()


@pytest.fixture
def vendor_id(db):
    return str(db.vendors.insert_one({
        "name": "Sample Photographer", "category": "photographer", "city": "Delhi",
        "price": 50000, "rating": 4.5,
    }).inserted_id)


def booking_request(vendor_id, **changes):
    return {
        "customer_name": "Test Family", "customer_phone": PHONE, "city": "Delhi",
        "event_date": in_days(90), "items": [{"vendor_id": vendor_id}], "consent": True,
        **changes,
    }


def get_token(client, phone=PHONE):
    assert client.post("/api/otp/send", json={"customer_phone": phone}).status_code == 200
    reply = client.post("/api/otp/verify", json={"customer_phone": phone, "code": "123456"})
    assert reply.status_code == 200
    return reply.get_json()["phone_token"]


# ---------- numbers and tokens ----------

@pytest.mark.parametrize("typed", [
    PHONE, "98765 43210", "98765-43210", "09876543210", "919876543210",
    "+91 98765 43210",
])
def test_indian_numbers_are_understood_however_typed(check, typed):
    assert check.international(typed) == NUMBER


@pytest.mark.parametrize("typed", [
    "", "0000000000", "1234567890", "98765", "+1 202 555 0100", "+44 7700 900123",
    "+88213 123456", "98765432101234", "98765abc10", None, 9876543210,
])
def test_other_numbers_are_never_texted(check, typed):
    assert check.international(typed) is None


def test_other_countries_only_when_listed(sender):
    gulf = otp.PhoneCheck(sender, SECRET, country_codes=("91", "971"))

    assert gulf.international("+971 50 123 4567") == "+971501234567"


def test_a_token_is_for_one_number_and_runs_out(sender):
    now = [1_000_000]
    check = otp.PhoneCheck(sender, SECRET, clock=lambda: now[0])
    token = check.issue_token(NUMBER)

    assert check.token_is_valid(token, NUMBER)
    assert not check.token_is_valid(token, "+919876543211")
    assert not otp.PhoneCheck(sender, "x" * 40, clock=lambda: now[0]).token_is_valid(token, NUMBER)
    now[0] += otp.TOKEN_SECONDS + 1
    assert not check.token_is_valid(token, NUMBER)


@pytest.mark.parametrize("token", [
    None, "", 5, ["a"], "abc", "9999999999." + "0" * 64, "²." + "0" * 64,
    "9" * 400 + "." + "0" * 64,
])
def test_forged_tokens_are_refused(check, token):
    assert not check.token_is_valid(token, NUMBER)


def test_the_expiry_cannot_be_extended(check):
    expires, signature = check.issue_token(NUMBER).split(".")

    assert not check.token_is_valid(f"{int(expires) + 3600}.{signature}", NUMBER)


# ---------- booking ----------

def test_a_booking_needs_a_checked_phone(client, db, vendor_id):
    reply = client.post("/api/bookings", json=booking_request(vendor_id))

    assert reply.status_code == 400
    assert reply.get_json()["error"].startswith("phone_token ")
    assert db.bookings.count_documents({}) == 0


def test_code_then_booking(client, db, vendor_id, sender):
    token = get_token(client)

    reply = client.post("/api/bookings", json=booking_request(vendor_id, phone_token=token))

    assert reply.status_code == 201
    assert sender.sent == [NUMBER]
    assert db.bookings.find_one()["phone_verified"] is True
    listed = client.get("/api/admin/bookings", headers={"X-Admin-Key": "k" * 20}).get_json()
    assert listed["bookings"][0]["phone_verified"] is True


def test_one_phones_token_cannot_book_for_another(client, db, vendor_id):
    token = get_token(client)

    reply = client.post("/api/bookings", json=booking_request(
        vendor_id, customer_phone="9876500000", phone_token=token))

    assert reply.status_code == 400
    assert db.bookings.count_documents({}) == 0


def test_waiting_requests_are_not_revealed_to_strangers(client, vendor_id):
    token = get_token(client)
    for days in (90, 91, 92):
        sent = booking_request(vendor_id, event_date=in_days(days), phone_token=token)
        assert client.post("/api/bookings", json=sent).status_code == 201

    stranger = client.post("/api/bookings", json=booking_request(vendor_id))

    assert "waiting" not in stranger.get_json()["error"]


def test_a_wrong_code_gives_no_token(client):
    client.post("/api/otp/send", json={"customer_phone": PHONE})

    reply = client.post("/api/otp/verify", json={"customer_phone": PHONE, "code": "000000"})

    assert reply.status_code == 400
    assert reply.get_json() == {"error": "code is wrong or has expired"}


@pytest.mark.parametrize("code", ["", "12ab", "1" * 11, None, 123456])
def test_a_code_must_be_digits(client, code):
    reply = client.post("/api/otp/verify", json={"customer_phone": PHONE, "code": code})

    assert reply.status_code == 400


# ---------- cost and abuse limits ----------

def test_three_codes_an_hour_per_phone(client, sender):
    codes = [client.post("/api/otp/send", json={"customer_phone": PHONE}).status_code
             for _ in range(5)]

    assert codes == [200, 200, 200, 429, 429]
    assert len(sender.sent) == 3


def test_a_daily_ceiling_on_what_can_be_spent(client, sender):
    codes = [client.post("/api/otp/send", json={"customer_phone": f"98765000{i:02d}"}).status_code
             for i in range(8)]

    assert codes == [200] * 5 + [429] * 3
    assert len(sender.sent) == 5


def test_guessing_is_stopped(client):
    client.post("/api/otp/send", json={"customer_phone": PHONE})
    guesses = [client.post("/api/otp/verify",
                           json={"customer_phone": PHONE, "code": f"{i:06d}"}).status_code
               for i in range(12)]

    assert guesses == [400] * 10 + [429] * 2


def test_foreign_numbers_and_plain_forms_send_nothing(client, sender):
    abroad = client.post("/api/otp/send", json={"customer_phone": "+1 202 555 0100"})
    form = client.post("/api/otp/send", data={"customer_phone": PHONE})

    assert (abroad.status_code, form.status_code) == (400, 400)
    assert sender.sent == []


def test_if_the_sms_service_fails_the_family_can_try_again(client, sender, caplog):
    sender.fail = True
    for _ in range(5):
        assert client.post("/api/otp/send", json={"customer_phone": PHONE}).status_code == 503
    sender.fail = False

    assert client.post("/api/otp/send", json={"customer_phone": PHONE}).status_code == 200
    assert PHONE not in caplog.text


# ---------- settings ----------

def test_without_a_phone_check_there_are_no_code_routes(db):
    client = create_app(db).test_client()

    assert client.get("/api/settings").get_json() == {"phone_check": False, "email": False,
                                                       "commission_percent": 10}
    assert client.post("/api/otp/send", json={"customer_phone": PHONE}).status_code in (404, 405)
    assert "Twilio" not in client.get("/privacy").get_data(as_text=True)


def test_the_page_and_privacy_notice_say_when_it_is_on(client):
    assert client.get("/api/settings").get_json() == {"phone_check": True, "email": False,
                                                       "commission_percent": 10}
    assert "Twilio" in client.get("/privacy").get_data(as_text=True)


def twilio_settings(monkeypatch):
    monkeypatch.setenv("OTP_PROVIDER", "twilio")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setenv("TWILIO_VERIFY_SERVICE_SID", "VAtest")


def test_online_refuses_to_start_without_a_decision(monkeypatch):
    monkeypatch.delenv("OTP_PROVIDER")

    assert otp.from_env(online=False) is None
    with pytest.raises(ValueError, match="OTP_PROVIDER"):
        otp.from_env(online=True)


def test_test_mode_is_refused_online(monkeypatch):
    monkeypatch.setenv("OTP_PROVIDER", "console")

    assert isinstance(otp.from_env(online=False).sender, otp.ConsoleSender)
    with pytest.raises(ValueError, match="only for testing"):
        otp.from_env(online=True)


@pytest.mark.parametrize("name, value, message", [
    ("TWILIO_AUTH_TOKEN", "", "TWILIO_AUTH_TOKEN"),
    ("TWILIO_VERIFY_SERVICE_SID", "VA/../x", "VA"),
    ("OTP_SECRET", "short", "OTP_SECRET"),
    ("OTP_COUNTRY_CODES", "india", "OTP_COUNTRY_CODES"),
    ("OTP_PROVIDER", "pigeon", "OTP_PROVIDER"),
])
def test_bad_settings_are_named(monkeypatch, name, value, message):
    twilio_settings(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=message):
        otp.from_env(online=False)


def test_online_needs_a_shared_secret(monkeypatch):
    twilio_settings(monkeypatch)

    with pytest.raises(ValueError, match="OTP_SECRET"):
        otp.from_env(online=True)
    monkeypatch.setenv("OTP_SECRET", SECRET)
    assert isinstance(otp.from_env(online=True).sender, otp.TwilioVerify)


# ---------- the two senders ----------

def test_the_console_code_works_once():
    shown = []
    sender = otp.ConsoleSender(show=shown.append)
    sender.send(NUMBER)
    code = shown[0].rsplit(" ", 1)[1]

    assert PHONE not in shown[0]
    assert sender.check(NUMBER, code)
    assert not sender.check(NUMBER, code)


def twilio(answer):
    seen = []

    def opener(request, timeout):
        seen.append(request)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(
                request.full_url, answer, "no", {},
                io.BytesIO(json.dumps({"code": 60200, "message": NUMBER}).encode()))
        return io.BytesIO(json.dumps(answer).encode())

    return otp.TwilioVerify("ACtest", "token", "VAtest", opener=opener), seen


def test_twilio_is_asked_correctly():
    sender, seen = twilio({"status": "pending"})
    sender.send(NUMBER)

    request = seen[0]
    assert request.full_url == "https://verify.twilio.com/v2/Services/VAtest/Verifications"
    assert request.data == b"To=%2B919876543210&Channel=sms"
    assert request.get_header("Authorization") == "Basic QUN0ZXN0OnRva2Vu"
    assert request.get_method() == "POST"


@pytest.mark.parametrize("answer, correct", [
    ({"status": "approved"}, True), ({"status": "pending"}, False), (404, False),
])
def test_twilio_decides_whether_a_code_is_right(answer, correct):
    sender, seen = twilio(answer)

    assert sender.check(NUMBER, "123456") is correct
    assert seen[0].full_url.endswith("/VerificationCheck")


def test_twilio_errors_never_quote_the_phone_number():
    sender, _ = twilio(429)

    with pytest.raises(otp.OtpError) as error:
        sender.send(NUMBER)

    assert str(error.value) == "SMS service answered 429 (Twilio error 60200)"


# ---------- WhatsApp ----------

def channels_client(db, sender, monkeypatch, *channels):
    check = otp.PhoneCheck(sender, SECRET, daily_limit=50, channels=channels)
    monkeypatch.setattr(otp, "from_env", lambda online: check)
    return create_app(db).test_client()


def send(client, **extra):
    return client.post("/api/otp/send", json={"customer_phone": PHONE, **extra})


def test_codes_go_by_sms_unless_the_settings_say_otherwise(client, sender):
    assert "code_channels" not in client.get("/api/settings").get_json()
    assert send(client).status_code == 200
    refused = send(client, channel="whatsapp")

    assert refused.status_code == 400
    assert refused.get_json()["error"] == "channel must be one of: sms"
    assert sender.channels == ["sms"]
    assert "WhatsApp" not in client.get("/privacy").get_data(as_text=True)


def test_with_both_the_family_chooses(db, sender, monkeypatch):
    client = channels_client(db, sender, monkeypatch, "whatsapp", "sms")

    assert client.get("/api/settings").get_json()["code_channels"] == ["whatsapp", "sms"]
    assert send(client).status_code == 200  # the first offered, if none is named
    assert send(client, channel="sms").status_code == 200
    assert send(client, channel="call").status_code == 400
    assert sender.channels == ["whatsapp", "sms"]
    assert "WhatsApp (Meta)" in client.get("/privacy").get_data(as_text=True)
    reply = client.post("/api/otp/verify", json={"customer_phone": PHONE, "code": "123456"})
    assert reply.status_code == 200


def test_a_failed_whatsapp_send_suggests_sms(db, sender, monkeypatch):
    client = channels_client(db, sender, monkeypatch, "whatsapp", "sms")
    sender.fail = True

    reply = send(client, channel="whatsapp")

    assert reply.status_code == 503
    assert reply.get_json()["error"] == (
        "we could not send the code on WhatsApp: please try again, or choose SMS")


def test_twilio_is_told_to_use_whatsapp():
    sender, seen = twilio({"status": "pending"})
    sender.send(NUMBER, "whatsapp")

    assert seen[0].data == b"To=%2B919876543210&Channel=whatsapp"


@pytest.mark.parametrize("setting, channels", [
    (None, ("sms",)), ("", ("sms",)), ("whatsapp", ("whatsapp",)),
    (" WhatsApp , sms,whatsapp", ("whatsapp", "sms")),
])
def test_the_channels_setting(monkeypatch, setting, channels):
    twilio_settings(monkeypatch)
    monkeypatch.setenv("OTP_SECRET", SECRET)
    if setting is not None:
        monkeypatch.setenv("OTP_CHANNELS", setting)

    assert otp.from_env(online=True).channels == channels


def test_an_unknown_channel_stops_the_app(monkeypatch):
    twilio_settings(monkeypatch)
    monkeypatch.setenv("OTP_CHANNELS", "sms,telegram")

    with pytest.raises(ValueError, match="OTP_CHANNELS"):
        otp.from_env(online=False)
