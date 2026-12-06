"""Handing bookings to staff, the usual 20 / 50 / 30 plan, reminders to families,
and vendors keeping their own dates and photos up to date."""

import base64

import pytest

import reminders
from app import create_app
from forms import days_after
from helpers import in_days
from test_office import add_booking, add_vendor, call, request_body
from test_team import OWNER_HASH, headers_for

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
DAY = in_days(60)
BUSINESS = {"name": "Vihara", "contact": "help@example.test"}


@pytest.fixture
def app(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "founder")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", OWNER_HASH)
    return create_app(db, admin_key=KEY)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def pair(client):
    return [add_vendor(client, "Lens Story", "photographer", 600_000),
            add_vendor(client, "Royal Feast", "caterer", 400_000)]


# ---------- the usual plan ----------

def test_every_booking_gets_the_usual_plan(client, pair):
    row = add_booking(client, pair)
    assert row["plan"] == "standard"
    assert [(p["label"], p["due_date"], p["amount"]) for p in row["schedule"]] == [
        ("Booking advance (20%)", in_days(0), 200_000),
        ("Haldi and mehndi (50%)", days_after(DAY, -2), 500_000),
        ("After the wedding (30%)", days_after(DAY, 3), 300_000)]
    assert row["haldi_day"] == days_after(DAY, -2)


def test_the_haldi_date_moves_the_middle_part(client, pair):
    row = add_booking(client, pair, haldi_date=days_after(DAY, -5))
    assert row["haldi_date"] == days_after(DAY, -5)
    assert row["schedule"][1]["due_date"] == days_after(DAY, -5)
    row = call(client, "PATCH", f"/bookings/{row['id']}", {"haldi_date": days_after(DAY, -1)})
    assert row["schedule"][1]["due_date"] == days_after(DAY, -1)
    row = call(client, "PATCH", f"/bookings/{row['id']}", {"haldi_date": ""})
    assert "haldi_date" not in row and row["haldi_day"] == days_after(DAY, -2)


@pytest.mark.parametrize("day", [days_after(DAY, 1), days_after(DAY, -31), "soon"])
def test_a_haldi_date_must_be_shortly_before_the_wedding(client, pair, day):
    error = call(client, "POST", "/bookings", request_body(pair, haldi_date=day), 400)
    assert "haldi_date" in error["error"]


def test_moving_the_wedding_away_drops_its_haldi_date(client, pair):
    row = add_booking(client, pair, haldi_date=days_after(DAY, -3))
    later = days_after(DAY, 90)
    row = call(client, "PATCH", f"/bookings/{row['id']}", {"event_date": later})
    assert "haldi_date" not in row and row["haldi_day"] == days_after(later, -2)


def test_the_plan_follows_the_price_and_a_written_plan_wins(client, pair):
    row = add_booking(client, pair)
    row = call(client, "PATCH", f"/bookings/{row['id']}", {"discount": 10_000})
    assert sum(p["amount"] for p in row["schedule"]) == 990_000
    row = call(client, "PUT", f"/bookings/{row['id']}/schedule", {"installments": [
        {"label": "All of it", "due_date": DAY, "amount": 990_000}]})
    assert row["plan"] == "own" and len(row["schedule"]) == 1


# ---------- handing bookings to staff ----------

def test_a_booking_is_handed_to_someone_on_the_team(client, pair):
    staff = headers_for(client, "bookings")
    me = client.get("/api/admin/me", headers=staff).get_json()
    # whoever adds a booking looks after it
    row = client.post("/api/admin/bookings", headers=staff, json=request_body(pair)).get_json()
    assert row["assigned_to"] == me["me"]
    owner_row = add_booking(client, pair[:1], event_date=days_after(DAY, 1))
    assert owner_row["assigned_to"] == "owner"

    reply = client.put(f"/api/admin/bookings/{owner_row['id']}/assign", headers=staff,
                       json={"to": me["me"]})
    assert reply.status_code == 200
    mine = [b for b in call(client, "GET", "/bookings")["bookings"]
            if b.get("assigned_to") == me["me"]]
    assert len(mine) == 2
    call(client, "PUT", f"/bookings/{owner_row['id']}/assign", {"to": ""})
    found = next(b for b in call(client, "GET", "/bookings")["bookings"] if b["id"] == owner_row["id"])
    assert "assigned_to" not in found
    error = call(client, "PUT", f"/bookings/{owner_row['id']}/assign", {"to": "someone"}, 400)
    assert "team" in error["error"]
    call(client, "PUT", "/bookings/no-such-booking/assign", {"to": "owner"}, 404)
    log = call(client, "GET", "/activity")["activity"]
    assert any(row["what"] == "handed a booking to someone" for row in log)


# ---------- reminders ----------

class Outbox:
    def __init__(self, fail=False):
        self.emails, self.messages, self.fail = [], [], fail

    def email(self, address, message):
        if self.fail:
            return False
        self.emails.append((address, message[0], message[1]))
        return True

    def send(self, number, template, values):
        if self.fail:
            raise RuntimeError("down")
        self.messages.append((number, template, values))


def send(app, db, day, outbox, whatsapp=True):
    with app.test_request_context():
        return reminders.run(db, day, outbox.email, outbox if whatsapp else None, BUSINESS,
                             lambda text: None)


def test_each_part_is_reminded_once_by_email_and_whatsapp(app, client, db, pair):
    row = add_booking(client, pair, customer_email="asha@example.test")
    box = Outbox()
    assert send(app, db, in_days(0), box) == {"email": 1, "whatsapp": 1, "failed": 0}
    address, subject, text = box.emails[0]
    assert address == "asha@example.test"
    assert "Booking advance (20%)" in subject and "₹2,00,000" in text and row["id"] in text
    number, template, values = box.messages[0]
    assert (number, template) == ("+919000000002", "payment")
    assert values == ["Asha Verma", "Booking advance (20%)", "₹2,00,000", row["id"],
                      box.emails[0][1].split(" due on ")[1]]
    # not again, however often it runs
    assert send(app, db, in_days(0), box) == {"email": 0, "whatsapp": 0, "failed": 0}
    assert send(app, db, in_days(1), box) == {"email": 0, "whatsapp": 0, "failed": 0}
    # nothing between the parts
    assert send(app, db, in_days(20), box)["email"] == 0
    # the haldi part, two days before it is due
    assert send(app, db, days_after(DAY, -4), box)["email"] == 1
    shown = call(client, "GET", "/bookings")["bookings"][0]["reminders"]
    assert {r["channel"] for r in shown} == {"email", "whatsapp"} and len(shown) == 4


def test_a_paid_part_is_not_reminded(app, client, db, pair):
    row = add_booking(client, pair, customer_email="asha@example.test")
    call(client, "POST", f"/bookings/{row['id']}/payments",
         {"amount": 200_000, "method": "upi", "date": in_days(0)}, 201)
    box = Outbox()
    assert send(app, db, in_days(0), box)["email"] == 0


def test_the_wedding_reminder_is_for_confirmed_bookings(app, client, db, pair):
    row = add_booking(client, pair, customer_email="asha@example.test")
    call(client, "POST", f"/bookings/{row['id']}/payments",
         {"amount": 700_000, "method": "upi", "date": in_days(0)}, 201)
    box = Outbox()
    week = days_after(DAY, -7)
    assert send(app, db, week, box)["email"] == 0  # still pending
    call(client, "POST", f"/bookings/{row['id']}/status", {"status": "confirmed"})
    assert send(app, db, week, box)["email"] == 1
    assert "a week away" in box.emails[0][1] and "Lens Story" in box.emails[0][2]
    assert box.messages[0][1] == "wedding" and "Lens Story" in box.messages[0][2][3]


def test_a_failed_reminder_is_tried_again(app, client, db, pair):
    add_booking(client, pair, customer_email="asha@example.test")
    assert send(app, db, in_days(0), Outbox(fail=True))["failed"] == 2
    assert send(app, db, in_days(0), Outbox())["email"] == 1


def test_erased_or_cancelled_families_hear_nothing(app, client, db, pair):
    row = add_booking(client, pair, customer_email="asha@example.test")
    call(client, "POST", f"/bookings/{row['id']}/status", {"status": "cancelled"})
    assert send(app, db, in_days(0), Outbox()) == {"email": 0, "whatsapp": 0, "failed": 0}


def test_whatsapp_needs_an_indian_mobile_number(app, client, db, pair):
    add_booking(client, pair, customer_phone="+44 20 7946 0000")
    box = Outbox()
    assert send(app, db, in_days(0), box)["whatsapp"] == 0


def test_the_daily_run_needs_the_cron_secret(db, monkeypatch, pair):
    monkeypatch.setenv("CRON_SECRET", "a-long-cron-secret-for-tests")
    client = create_app(db, admin_key=KEY).test_client()
    assert client.get("/api/cron/reminders").status_code == 404
    wrong = {"Authorization": "Bearer nope"}
    assert client.get("/api/cron/reminders", headers=wrong).status_code == 404
    right = {"Authorization": "Bearer a-long-cron-secret-for-tests"}
    assert client.get("/api/cron/reminders", headers=right).get_json() == {
        "email": 0, "whatsapp": 0, "failed": 0}


def test_without_a_secret_there_is_no_daily_run(client):
    assert client.get("/api/cron/reminders",
                      headers={"Authorization": "Bearer "}).status_code == 404


def test_the_admin_sees_what_is_coming_and_can_send_it(db, monkeypatch, pair):
    monkeypatch.setenv("WHATSAPP_PROVIDER", "console")
    client = create_app(db, admin_key=KEY).test_client()
    add_booking(client, pair)
    page = call(client, "GET", "/reminders")
    assert (page["email"], page["whatsapp"], page["daily"]) == (False, True, False)
    assert [r["kind"] for r in page["coming"]] == ["payment"]
    assert page["coming"][0]["channels"] == ["whatsapp"]
    assert call(client, "POST", "/reminders/run")["whatsapp"] == 1
    page = call(client, "GET", "/reminders")
    assert page["coming"] == [] and page["recent"][0]["channel"] == "whatsapp"
    staff = headers_for(client, "bookings")
    assert client.get("/api/admin/reminders", headers=staff).status_code == 403


@pytest.mark.parametrize("name, value, words", [
    ("WHATSAPP_PROVIDER", "carrier-pigeon", "must be twilio"),
    ("TWILIO_WHATSAPP_FROM", "98100", "number such as"),
    ("TWILIO_TEMPLATE_PAYMENT", "template-1", "Content SID"),
])
def test_whatsapp_settings_are_checked(db, monkeypatch, name, value, words):
    good = {"WHATSAPP_PROVIDER": "twilio", "TWILIO_ACCOUNT_SID": "AC" + "0" * 32,
            "TWILIO_AUTH_TOKEN": "token", "TWILIO_WHATSAPP_FROM": "+919810012345",
            "TWILIO_TEMPLATE_PAYMENT": "HX" + "a" * 32, "TWILIO_TEMPLATE_WEDDING": "HX" + "b" * 32}
    for key, setting in {**good, name: value}.items():
        monkeypatch.setenv(key, setting)
    with pytest.raises(ValueError, match=words):
        create_app(db, admin_key=KEY)


# ---------- the vendor's own page ----------

def jpeg(size=2000):
    return base64.b64encode(b"\xff\xd8\xff" + b"x" * size + b"\xff\xd9").decode()


@pytest.fixture
def vendor_link(client, pair):
    url = call(client, "POST", f"/vendors/{pair[0]}/link", code=201)["url"]
    return {"X-Vendor-Key": url.split("#")[1]}


def test_a_vendor_blocks_and_opens_their_own_dates(client, pair, vendor_link):
    day = in_days(30)
    me = client.post("/api/vendor/blackouts", headers=vendor_link, json={"dates": [day]})
    assert me.status_code == 200 and me.get_json()["blocked_dates"] == [day]
    # families cannot book them that day
    error = call(client, "POST", "/bookings", request_body(pair[:1], event_date=day), 400)
    assert "not available" in error["error"]
    me = client.delete(f"/api/vendor/blackouts/{day}", headers=vendor_link).get_json()
    assert me["blocked_dates"] == []
    assert client.delete(f"/api/vendor/blackouts/{day}", headers=vendor_link).status_code == 404


def test_a_vendor_cannot_block_a_booked_day(client, pair, vendor_link):
    add_booking(client, pair[:1])
    me = client.get("/api/vendor/me", headers=vendor_link).get_json()
    assert me["booked_dates"] == [DAY]
    reply = client.post("/api/vendor/blackouts", headers=vendor_link, json={"dates": [DAY]})
    assert reply.status_code == 400 and "already booked" in reply.get_json()["error"]
    assert "Asha" not in str(me)


def test_a_vendors_photo_waits_for_the_founder(client, pair, vendor_link):
    reply = client.post("/api/vendor/photos", headers=vendor_link, json={"data": jpeg()})
    assert reply.status_code == 400 and "photo_rights" in reply.get_json()["error"]
    me = client.post("/api/vendor/photos", headers=vendor_link,
                     json={"data": jpeg(), "photo_rights": True}).get_json()
    [url] = me["waiting_photos"]
    name = url.split("/")[-1].removesuffix(".jpg")
    public = next(v for v in client.get("/api/vendors").get_json()["vendors"] if v["id"] == pair[0])
    assert "work_photos" not in public and "waiting_photos" not in public
    admin = next(v for v in call(client, "GET", "/vendors")["vendors"] if v["id"] == pair[0])
    assert admin["waiting_photos"] == [url]

    shown = call(client, "POST", f"/vendors/{pair[0]}/waiting-photos/{name}")
    assert shown == {"work_photos": [url], "waiting_photos": []}
    public = next(v for v in client.get("/api/vendors").get_json()["vendors"] if v["id"] == pair[0])
    assert public["work_photos"] == [url]
    # they can take it down themselves
    me = client.delete(f"/api/vendor/photos/{name}", headers=vendor_link).get_json()
    assert me["work_photos"] == []
    assert client.get(url).status_code == 404


def test_a_turned_down_photo_is_deleted(client, pair, vendor_link):
    me = client.post("/api/vendor/photos", headers=vendor_link,
                     json={"data": jpeg(), "photo_rights": True}).get_json()
    url = me["waiting_photos"][0]
    name = url.split("/")[-1].removesuffix(".jpg")
    assert call(client, "DELETE", f"/vendors/{pair[0]}/waiting-photos/{name}")["waiting_photos"] == []
    assert client.get(url).status_code == 404
    call(client, "DELETE", f"/vendors/{pair[0]}/waiting-photos/{name}", code=404)


def test_at_most_six_photos_wait(client, vendor_link):
    for _ in range(6):
        assert client.post("/api/vendor/photos", headers=vendor_link,
                           json={"data": jpeg(), "photo_rights": True}).status_code == 201
    reply = client.post("/api/vendor/photos", headers=vendor_link,
                        json={"data": jpeg(), "photo_rights": True})
    assert reply.status_code == 400 and "waiting" in reply.get_json()["error"]


def test_a_wrong_link_changes_nothing(client):
    wrong = {"X-Vendor-Key": "not-a-real-key"}
    assert client.post("/api/vendor/blackouts", headers=wrong,
                       json={"dates": [in_days(5)]}).status_code == 401
    assert client.post("/api/vendor/photos", headers=wrong,
                       json={"data": jpeg(), "photo_rights": True}).status_code == 401
