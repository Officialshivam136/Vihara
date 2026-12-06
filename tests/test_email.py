"""The booking ID and invoice sent to the family by email."""

import smtplib

import pytest

import housekeeping
import mailer
import set_email
from app import EMAILS_PER_ADDRESSEE, create_app
from helpers import in_days
from invoices import rupees

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
ADDRESS = "family@example.com"
SITE = "https://vihara.example"


class Outbox:
    """Stands in for the mail server."""

    def __init__(self):
        self.messages = []
        self.broken = False

    def send(self, message):
        if self.broken:
            raise mailer.MailError("SMTPAuthenticationError")
        self.messages.append(message)


@pytest.fixture
def outbox():
    return Outbox()


@pytest.fixture
def mail_on(monkeypatch, outbox):
    def start(daily_limit=200):
        sender = mailer.Mailer(outbox, "bookings@vihara.example", "Vihara", daily_limit)
        monkeypatch.setattr("mailer.from_env", lambda online, name: sender)

    monkeypatch.setenv("SITE_URL", SITE + "/")
    start()
    return start


@pytest.fixture
def client(db, mail_on):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(client, name="Shaadi Frames", category="photographer", price=60000):
    response = client.post("/api/admin/vendors", headers=AUTH, json={
        "name": name, "category": category, "city": "Delhi", "price": price, "rating": 4.5,
    })
    return response.get_json()["id"]


@pytest.fixture
def photo(client):
    return add_vendor(client)


def send(client, vendor_id, day=40, **changes):
    body = {
        "customer_name": "Priya Sharma",
        "customer_phone": "9000000001",
        "customer_email": ADDRESS,
        "city": "Delhi",
        "event_date": in_days(day),
        "consent": True,
        "items": [{"vendor_id": vendor_id}],
        **changes,
    }
    return client.post("/api/bookings", json=body)


def booked(client, vendor_id, **changes):
    response = send(client, vendor_id, **changes)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def set_status(client, booking_id, status):
    return client.post(f"/api/admin/bookings/{booking_id}/status",
                       json={"status": status}, headers=AUTH)


def resend(client, booking_id):
    return client.post(f"/api/admin/bookings/{booking_id}/email", json={}, headers=AUTH)


def parts(message):
    return (message.get_body(preferencelist=("plain",)).get_content(),
            message.get_body(preferencelist=("html",)).get_content())


# --- sending ---


def test_a_booking_emails_its_id_and_a_pro_forma_invoice(client, db, photo, outbox):
    booking = booked(client, photo, guests=250)
    assert booking["emailed"] is True
    [message] = outbox.messages
    assert message["To"] == ADDRESS
    assert message["From"] == "Vihara <bookings@vihara.example>"
    assert booking["id"] in message["Subject"]
    assert message["Date"] and message["Message-ID"].endswith("@vihara.example>")
    for body in parts(message):
        assert booking["id"] in body
        assert f"{SITE}/#/booking/{booking['id']}" in body
        assert "Pro forma invoice" in body
        assert "Shaadi Frames" in body
        assert "₹60,000" in body
        assert "not a tax invoice" in body
        assert "Priya Sharma" in body
        assert "9000000001" not in body
    stored = db.bookings.find_one({"_id": booking["id"]})
    assert stored["customer_email"] == ADDRESS
    assert stored["emailed_kind"] == "proforma"
    assert stored["emailed_at"]


def test_confirming_emails_the_invoice(client, db, photo, outbox):
    booking = booked(client, photo)
    reply = set_status(client, booking["id"], "confirmed").get_json()
    assert reply["email_sent"] is True
    assert reply["emailed_kind"] == "invoice"
    assert len(outbox.messages) == 2
    assert "Booking confirmed" in outbox.messages[1]["Subject"]
    text, html = parts(outbox.messages[1])
    assert "Pro forma" not in text + html
    assert "Your booking is confirmed." in text
    # saying "confirmed" again does not send again
    assert "email_sent" not in set_status(client, booking["id"], "confirmed").get_json()
    assert len(outbox.messages) == 2


def test_cancelling_sends_nothing(client, photo, outbox):
    booking = booked(client, photo)
    reply = set_status(client, booking["id"], "cancelled").get_json()
    assert "email_sent" not in reply
    assert len(outbox.messages) == 1
    assert resend(client, booking["id"]).get_json()["error"] == (
        "a cancelled booking has no invoice")


def test_a_mail_failure_does_not_lose_the_booking(client, db, photo, outbox, caplog):
    outbox.broken = True
    booking = booked(client, photo)
    assert "emailed" not in booking
    assert db.bookings.count_documents({}) == 1
    assert "emailed_at" not in db.bookings.find_one()
    assert "SMTPAuthenticationError" in caplog.text
    assert ADDRESS not in caplog.text
    reply = set_status(client, booking["id"], "confirmed").get_json()
    assert reply["status"] == "confirmed"
    assert reply["email_sent"] is False


def test_the_founder_can_send_it_again(client, photo, outbox):
    outbox.broken = True
    booking = booked(client, photo)
    failed = resend(client, booking["id"])
    assert failed.status_code == 502
    outbox.broken = False
    again = resend(client, booking["id"])
    assert again.status_code == 200
    assert again.get_json()["emailed_kind"] == "proforma"
    assert len(outbox.messages) == 1


def test_resending_an_unknown_booking_is_404(client):
    assert resend(client, "nope").status_code == 404


# --- the address ---


@pytest.mark.parametrize("address", [None, "", "   "])
def test_the_address_is_needed(client, db, photo, address):
    response = send(client, photo, customer_email=address)
    assert response.get_json()["error"] == "customer_email is required"
    assert db.bookings.count_documents({}) == 0


@pytest.mark.parametrize("address", [
    "family", "family@", "@example.com", "family@example", "a b@example.com",
    "a@example.com, b@example.com", "Family <a@example.com>",
    "a@example.com\r\nBcc: b@example.com", "a..b@example.com", "परिवार@example.com",
    f"{'a' * 250}@example.com",
])
def test_only_one_plain_address_is_accepted(client, db, photo, outbox, address):
    response = send(client, photo, customer_email=address)
    assert response.status_code == 400
    assert "customer_email" in response.get_json()["error"]
    assert db.bookings.count_documents({}) == 0
    assert outbox.messages == []


def test_only_the_founder_sees_the_address(client, photo):
    booking = booked(client, photo)
    public = client.get(f"/api/bookings/{booking['id']}")
    assert ADDRESS not in public.get_data(as_text=True)
    assert ADDRESS not in str(booking)
    listed = client.get("/api/admin/bookings", headers=AUTH).get_json()["bookings"]
    assert listed[0]["customer_email"] == ADDRESS


def test_erasing_removes_the_address(client, db, photo):
    booking = booked(client, photo)
    set_status(client, booking["id"], "cancelled")
    client.post(f"/api/admin/bookings/{booking['id']}/erase", json={}, headers=AUTH)
    assert "customer_email" not in db.bookings.find_one()
    assert resend(client, booking["id"]).get_json()["error"] == (
        "this booking has no email address")


def test_old_addresses_are_erased_with_the_rest(client, db, photo):
    booked(client, photo)
    db.bookings.update_one({}, {"$set": {"event_date": "2020-01-01"}})
    assert housekeeping.erase_old_details(db, 12) == 1
    assert "customer_email" not in db.bookings.find_one()


# --- no email from us can be turned against someone ---


@pytest.mark.parametrize("name", [
    "Win a prize at evil.example", "visit https://evil.example", "Call 9000000001 now",
    "x" * 61,
])
def test_a_name_that_is_not_a_name_is_left_out(client, photo, outbox, name):
    booked(client, photo, customer_name=name)
    for body in parts(outbox.messages[0]):
        assert name not in body
        assert "Hello," in body


def test_names_are_kept():
    for name in ("Priya Sharma", "R. K. Sharma", "O'Brien", "प्रिया शर्मा"):
        assert mailer.printable_name(name) == name


def test_vendor_names_are_escaped_in_html_only(client, outbox):
    vendor = add_vendor(client, name="Tom & Sons <Photo>")
    booked(client, vendor)
    text, html = parts(outbox.messages[0])
    assert "Tom & Sons <Photo>" in text
    assert "Tom &amp; Sons &lt;Photo&gt;" in html
    assert "<Photo>" not in html


def test_one_address_cannot_be_flooded(client, photo, outbox):
    booking = booked(client, photo)
    for _ in range(EMAILS_PER_ADDRESSEE - 1):
        assert resend(client, booking["id"]).status_code == 200
    assert resend(client, booking["id"]).status_code == 502
    # however the address is capitalised
    again = booked(client, photo, day=41, customer_email=ADDRESS.upper())
    assert "emailed" not in again
    assert len(outbox.messages) == EMAILS_PER_ADDRESSEE


def test_a_daily_ceiling_on_all_email(db, mail_on, outbox):
    mail_on(daily_limit=1)
    client = create_app(db, admin_key=KEY).test_client()
    vendor = add_vendor(client)
    assert booked(client, vendor)["emailed"] is True
    assert "emailed" not in booked(client, vendor, day=41, customer_email="b@example.com")
    assert len(outbox.messages) == 1


# --- switched off ---


def test_without_email_no_address_is_asked_for_or_kept(db):
    client = create_app(db, admin_key=KEY).test_client()
    vendor = add_vendor(client)
    assert client.get("/api/settings").get_json()["email"] is False
    booking = booked(client, vendor)  # an address sent anyway
    assert "emailed" not in booking
    assert "customer_email" not in db.bookings.find_one()
    assert "email_sent" not in set_status(client, booking["id"], "confirmed").get_json()
    assert resend(client, booking["id"]).get_json()["error"] == (
        "email is not set up: see set_email.py")
    notice = client.get("/privacy").get_data(as_text=True)
    assert "Your email address." not in notice
    assert "sends our email" not in notice


def test_the_page_and_privacy_notice_say_when_it_is_on(client):
    assert client.get("/api/settings").get_json()["email"] is True
    notice = client.get("/privacy").get_data(as_text=True)
    assert "Your email address." in notice
    assert "The company that sends our email" in notice
    assert "deleted from our mailbox" in notice


def test_amounts_are_grouped_the_indian_way():
    assert [rupees(n) for n in (0, 500, 60000, 1234567)] == [
        "₹0", "₹500", "₹60,000", "₹12,34,567"]


# --- settings ---


def test_email_is_off_unless_asked_for():
    assert mailer.from_env(False, "Vihara") is None


@pytest.mark.parametrize("settings, online, message", [
    ({"EMAIL_PROVIDER": "pigeon"}, False, "must be smtp, console or off"),
    ({"EMAIL_PROVIDER": "console"}, True, "only for testing"),
    ({"EMAIL_PROVIDER": "smtp"}, False, "needs SMTP_USERNAME and SMTP_PASSWORD"),
    ({"EMAIL_PROVIDER": "smtp", "SMTP_USERNAME": "apikey", "SMTP_PASSWORD": "x"},
     False, "must be an email address"),
])
def test_bad_email_settings_stop_the_app(monkeypatch, settings, online, message):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        mailer.from_env(online, "Vihara")


def test_gmail_app_passwords_may_be_typed_in_groups(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_USERNAME", "bookings@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "abcd efgh ijkl mnop")
    sender = mailer.from_env(True, "Vihara").sender
    assert (sender.host, sender.port) == ("smtp.gmail.com", 587)
    assert sender.password == "abcdefghijklmnop"


class FakeServer:
    """Records what would be said to a mail server."""

    log = []
    refuse = False

    def __init__(self, host, port, timeout, context=None):
        self.log.append(("connect", host, port, timeout > 0))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, context):
        self.log.append(("starttls", context.check_hostname))

    def login(self, username, password):
        if self.refuse:
            raise smtplib.SMTPAuthenticationError(535, b"bad password for family@example.com")
        self.log.append(("login", username))

    def send_message(self, message):
        self.log.append(("send", message["To"]))


def test_the_connection_is_encrypted_before_the_password(monkeypatch):
    monkeypatch.setattr(FakeServer, "log", [])
    sender = mailer.SmtpSender("mail.example", 587, "me@example.com", "pw", FakeServer)
    mailer.Mailer(sender, "me@example.com", "Vihara").send(ADDRESS, "Hi", "text", "<p>html</p>")
    assert [step[0] for step in FakeServer.log] == ["connect", "starttls", "login", "send"]
    assert FakeServer.log[1] == ("starttls", True)  # the certificate is checked


def test_a_refused_login_is_reported_without_details(monkeypatch):
    monkeypatch.setattr(FakeServer, "refuse", True)
    sender = mailer.SmtpSender("mail.example", 587, "me@example.com", "pw", FakeServer)
    with pytest.raises(mailer.MailError) as error:
        mailer.Mailer(sender, "me@example.com", "Vihara").send(ADDRESS, "Hi", "t", "<p>h</p>")
    assert str(error.value) == "SMTPAuthenticationError"


def test_test_mode_prints_the_email_even_on_an_old_console(monkeypatch):
    class Old:
        encoding = "cp1252"

    shown = []
    monkeypatch.setattr("sys.stdout", Old())
    sender = mailer.ConsoleSender(shown.append)
    mailer.Mailer(sender, "a@example.com", "Vihara").send(ADDRESS, "Hi", "₹5", "<p>₹5</p>")
    monkeypatch.undo()
    assert ADDRESS in shown[0]
    assert "?5" in shown[0]


# --- set_email.py ---


@pytest.fixture
def setup_run(tmp_path, monkeypatch):
    """Run set_email.py against a settings file, with a stand-in mail server."""
    env = tmp_path / ".env"
    env.write_bytes(b"MONGODB_DB=kept\r\nEMAIL_PROVIDER=off\r\n")
    sent = []
    monkeypatch.setattr("builtins.input", lambda prompt: "bookings@example.com")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "abcd efgh ijkl mnop")
    monkeypatch.setattr("set_email.load_env_file", lambda: None)
    monkeypatch.setattr("set_email.send_test", lambda *args: sent.append(args))
    return env, sent


def test_setup_saves_after_a_test_email(setup_run, capsys):
    env, sent = setup_run
    set_email.main(["--env", str(env)])
    assert sent[0][2:4] == ("bookings@example.com", "abcdefghijklmnop")
    assert env.read_bytes().decode().split("\r\n") == [
        "MONGODB_DB=kept", "EMAIL_PROVIDER=smtp", "SMTP_HOST=smtp.gmail.com",
        "SMTP_PORT=587", "SMTP_USERNAME=bookings@example.com",
        "SMTP_PASSWORD=abcdefghijklmnop", "",
    ]
    assert "abcdefgh" not in capsys.readouterr().out


def test_setup_changes_nothing_if_the_test_email_fails(setup_run, monkeypatch):
    env, _ = setup_run
    before = env.read_bytes()

    def fail(*args):
        raise mailer.MailError("SMTPAuthenticationError")

    monkeypatch.setattr("set_email.send_test", fail)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        set_email.main(["--env", str(env)])
    assert env.read_bytes() == before


def test_setup_can_switch_email_off(setup_run):
    env, sent = setup_run
    set_email.main(["--env", str(env)])
    set_email.main(["--env", str(env), "--off"])
    assert env.read_bytes() == b"MONGODB_DB=kept\r\nEMAIL_PROVIDER=off\r\n"
    assert len(sent) == 1


def test_the_emailed_invoice_has_a_number_extras_and_the_balance(client, db, photo, outbox):
    reply = client.patch(f"/api/admin/vendors/{photo}", headers=AUTH,
                         json={"options": [{"name": "Drone filming", "price": 15000}]})
    extra = reply.get_json()["options"][0]["id"]
    booking = booked(client, photo, items=[{"vendor_id": photo, "option_ids": [extra]}])
    for body in parts(outbox.messages[0]):
        assert "VH-" not in body and "Balance due" not in body
    set_status(client, booking["id"], "confirmed")
    for body in parts(outbox.messages[1]):
        assert "Invoice" in body and "VH-00001" in body
        assert "Drone filming" in body
        assert "₹60,000" in body and "₹15,000" in body and "₹75,000" in body
        assert "Balance due" not in body  # nothing has been taken yet
    paid = client.post(f"/api/admin/bookings/{booking['id']}/payments", headers=AUTH, json={
        "amount": 25000, "method": "bank", "date": in_days(0), "reference": "NEFT 99"})
    assert paid.status_code == 201
    resend(client, booking["id"])
    for body in parts(outbox.messages[2]):
        assert "VH-00001" in body
        assert "Bank transfer" in body and "₹25,000" in body
        assert "Balance due" in body and "₹50,000" in body
        assert "pay the balance" in body
        assert "NEFT 99" not in body
