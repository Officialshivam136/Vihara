"""Enquiries, the contact form, two-step sign-in, cancellation refunds, costs and
profit, the review email, quotes, the money to come, targets, documents that
run out, booking forms left unsent, and the duplicate-family warning's data."""

from datetime import datetime, timedelta, timezone

import pytest

import alerts
import checks
import enquiries
import forecast
import otp
import refunds
import reminders
from app import create_app, today
from helpers import in_days
from test_office import add_vendor, call, request_body
from test_team import OWNER_HASH, OWNER_PASSWORD, STAFF_PASSWORD, add_staff, headers_for

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
DAY = in_days(90)


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "founder")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", OWNER_HASH)
    return create_app(db, admin_key=KEY).test_client()


@pytest.fixture
def venue(client):
    return add_vendor(client, "Palace", "venue", 500_000)


@pytest.fixture
def lens(client):
    return add_vendor(client, "Frames", "photographer", 100_000)


def enquiry(client, headers=AUTH, code=201, **more):
    body = {"name": "Meera Gupta", "phone": "9811122233", "source": "instagram",
            "consent": True, **more}
    response = client.post("/api/admin/enquiries", headers=headers, json=body)
    assert response.status_code == code, response.get_json()
    return response.get_json()


# ---------- enquiries ----------

def test_enquiry_needs_consent_and_a_known_source(client):
    reply = enquiry(client, code=400, consent=False)
    assert "consent" in reply["error"]
    reply = enquiry(client, code=400, source="newspaper")
    assert "source" in reply["error"]


def test_enquiry_moves_through_its_stages(client, db, venue):
    data = enquiry(client, follow_up=today(), budget=900_000, city="Noida")
    row = data["enquiries"][0]
    assert (row["stage"], row["assigned_to"], row["budget"]) == ("new", "owner", 900_000)
    path = f"/api/admin/enquiries/{row['id']}"
    # lost needs a reason
    assert client.patch(path, headers=AUTH, json={"stage": "lost"}).status_code == 400
    # booked needs a real booking
    assert client.patch(path, headers=AUTH, json={"stage": "booked", "booking_id": "nope"}
                        ).status_code == 400
    booking = call(client, "POST", "/bookings", request_body([venue], event_date=DAY), 201)
    reply = client.patch(path, headers=AUTH, json={"stage": "booked", "booking_id": booking["id"]})
    row = reply.get_json()["enquiries"][0]
    assert row["stage"] == "booked" and "follow_up" not in row  # nobody to call back
    note = client.post(f"{path}/notes", headers=AUTH, json={"text": "Paid the advance"})
    assert note.get_json()["enquiries"][0]["notes"][0]["text"] == "Paid the advance"
    assert db.enquiries.find_one()["phone_key"] == "9811122233"


def test_sources_report_counts_bookings_and_hides_money_from_bookings_staff(client, venue):
    booking = call(client, "POST", "/bookings", request_body([venue], event_date=DAY), 201)
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "confirmed"})
    first = enquiry(client)["enquiries"][0]
    client.patch(f"/api/admin/enquiries/{first['id']}", headers=AUTH,
                 json={"stage": "booked", "booking_id": booking["id"]})
    enquiry(client, name="Second", phone="9811122244")
    reply = enquiry(client, name="Third", phone="9811122255", source="google")
    second = next(e for e in reply["enquiries"] if e["name"] == "Second")
    data = client.patch(f"/api/admin/enquiries/{second['id']}", headers=AUTH,
                        json={"stage": "lost", "lost_reason": "budget"}).get_json()
    insta = next(s for s in data["by_source"] if s["source"] == "instagram")
    assert (insta["enquiries"], insta["booked"], insta["lost"], insta["rate"]) == (2, 1, 1, 50)
    assert insta["commission"] > 0
    staff = headers_for(client, "bookings")
    seen = client.get("/api/admin/enquiries", headers=staff).get_json()
    assert "commission" not in seen["by_source"][0]
    # only a manager may delete
    assert client.delete(f"/api/admin/enquiries/{first['id']}", headers=staff).status_code == 403


def test_morning_email_lists_enquiries_to_call(client, db):
    enquiry(client, follow_up=today())
    sections = alerts.compose(db, today(), "owner", "owner")
    calls = next(s for s in sections if s["heading"] == "Enquiries to call back")
    assert calls["lines"] == ["Meera Gupta: new, call today"]


# ---------- the contact form ----------

def message(**more):
    return {"from": "family", "name": "Anil", "phone": "9811100000",
            "message": "Is 12 March free for a venue?\nThanks", **more}


def test_contact_form_opens_a_support_ticket(client, db):
    response = client.post("/api/contact", json=message(email="anil@example.test"))
    assert response.status_code == 201, response.get_json()
    ticket = db.tickets.find_one()
    assert (ticket["kind"], ticket["source"], ticket["subject"]) == (
        "support", "website", "Is 12 March free for a venue?")
    assert ticket["email"] == "anil@example.test"
    tickets = client.get("/api/admin/tickets", headers=AUTH).get_json()["tickets"]
    assert tickets[0]["source"] == "website"


def test_contact_form_trap_and_limit(client, db):
    assert client.post("/api/contact", json=message(website="spam.example")).status_code == 201
    assert db.tickets.count_documents({}) == 0  # the trap keeps nothing
    assert client.post("/api/contact", json=message(message="")).status_code == 400
    assert client.post("/api/contact", json=message(booking_id="missing")).status_code == 400
    codes = [client.post("/api/contact", json=message()).status_code for _ in range(6)]
    # five tries an hour from one address, the ones above included
    assert codes == [201, 201, 429, 429, 429, 429]
    assert client.get("/contact").status_code == 200


# ---------- two-step sign-in ----------

class FakeSender:
    def __init__(self):
        self.sent = []

    def send(self, number, channel="sms"):
        self.sent.append(number)

    def check(self, number, code):
        return number in self.sent and code == "123456"


@pytest.fixture
def two_step(db, monkeypatch):
    sender = FakeSender()
    check = otp.PhoneCheck(sender, "s" * 40, daily_limit=50)
    monkeypatch.setattr(otp, "from_env", lambda online: check)
    monkeypatch.setenv("ADMIN_USERNAME", "founder")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", OWNER_HASH)
    monkeypatch.setenv("ADMIN_PHONE", "9876543210")
    return create_app(db, admin_key=KEY).test_client(), sender


def test_owner_needs_a_code_on_a_new_device_then_not_again(two_step):
    client, sender = two_step
    first = client.post("/api/login", json={"username": "founder", "password": OWNER_PASSWORD})
    step = first.get_json()
    assert step["needs_code"] and step["phone_end"] == "3210" and "session" not in step
    assert sender.sent == ["+919876543210"]
    wrong = client.post("/api/login/code", json={"pending": step["pending"], "code": "000000"})
    assert wrong.status_code == 401
    right = client.post("/api/login/code", json={"pending": step["pending"], "code": "123456"})
    signed = right.get_json()
    assert signed["session"] and signed["device"]
    again = client.post("/api/login", json={"username": "founder", "password": OWNER_PASSWORD,
                                            "device": signed["device"]}).get_json()
    assert "session" in again and len(sender.sent) == 1
    staff = client.get("/api/admin/staff", headers={"X-Admin-Key": signed["session"]}).get_json()
    assert staff["two_step"] == {"on": True, "owner": True}


def test_staff_phone_change_ends_trusted_devices(two_step):
    client, sender = two_step
    response = client.post("/api/admin/staff", headers=AUTH, json={
        "username": "ravi", "name": "Ravi", "role": "manager", "password": STAFF_PASSWORD,
        "phone": "9811111111"})
    assert response.status_code == 201, response.get_json()
    member = response.get_json()
    assert member["phone"] == "+919811111111"
    step = client.post("/api/login", json={"username": "ravi", "password": STAFF_PASSWORD}).get_json()
    device = client.post("/api/login/code", json={"pending": step["pending"], "code": "123456"}
                         ).get_json()["device"]
    trusted = client.post("/api/login", json={"username": "ravi", "password": STAFF_PASSWORD,
                                              "device": device}).get_json()
    assert "session" in trusted
    client.patch(f"/api/admin/staff/{member['id']}", headers=AUTH, json={"phone": "9822222222"})
    after = client.post("/api/login", json={"username": "ravi", "password": STAFF_PASSWORD,
                                            "device": device}).get_json()
    assert after["needs_code"] and sender.sent[-1] == "+919822222222"


def test_without_a_phone_service_sign_in_is_one_step(client):
    reply = client.post("/api/login", json={"username": "founder", "password": OWNER_PASSWORD})
    assert "session" in reply.get_json()


# ---------- cancellation and refunds ----------

def test_refund_rule_words_and_checks():
    assert refunds.words(refunds.USUAL) == (
        "If you cancel: full refund 60 or more days before the wedding; "
        "50% refund 30 to 59 days before; no refund after that.")
    assert refunds.percent_for(refunds.USUAL, 75) == 100
    assert refunds.percent_for(refunds.USUAL, 45) == 50
    assert refunds.percent_for(refunds.USUAL, 10) == 0


def test_owner_sets_the_refund_rule(client):
    bad = client.patch("/api/admin/pricing", headers=AUTH,
                       json={"refund_rule": [{"days": 30, "percent": 100}, {"days": 60, "percent": 50}]})
    assert bad.status_code == 400  # more back closer to the wedding
    reply = client.patch("/api/admin/pricing", headers=AUTH,
                         json={"refund_rule": [{"days": 90, "percent": 80}]}).get_json()
    assert reply["refund_rule"] == [{"days": 90, "percent": 80}]
    assert client.get("/api/pricing").get_json()["refund_words"].startswith("If you cancel: 80%")
    back = client.patch("/api/admin/pricing", headers=AUTH, json={"refund_rule": None}).get_json()
    assert back["refund_rule"] == refunds.USUAL


def test_cancelling_writes_the_terms_on_the_booking(client, db, venue):
    booking = call(client, "POST", "/bookings", request_body([venue], event_date=in_days(45)), 201)
    path = f"/bookings/{booking['id']}"
    call(client, "POST", f"{path}/status", {"status": "confirmed"})
    call(client, "POST", f"{path}/payments", {"amount": 100_000, "method": "upi",
                                              "date": today()}, 201)
    preview = call(client, "GET", f"{path}/refund")
    assert (preview["refund"]["percent"], preview["refund"]["owed"]) == (50, 50_000)
    call(client, "POST", f"{path}/status", {"status": "cancelled"})
    stored = db.bookings.find_one({"_id": booking["id"]})
    assert stored["cancel_terms"] == {"day": today(), "days_before": 45, "percent": 50}
    # a later rule does not change what this family was told
    client.patch("/api/admin/pricing", headers=AUTH, json={"refund_rule": [{"days": 0, "percent": 0}]})
    shown = call(client, "GET", "/bookings")["bookings"][0]
    assert (shown["refund"]["owed"], shown["refund"]["still_to_refund"]) == (50_000, 50_000)
    staff = headers_for(client, "bookings")
    seen = client.get("/api/admin/bookings", headers=staff).get_json()["bookings"]
    assert all("refund" not in b for b in seen)


def test_invoice_names_the_cancellation_rule(client, venue):
    booking = call(client, "POST", "/bookings", request_body([venue], event_date=DAY), 201)
    invoice = call(client, "POST", f"/bookings/{booking['id']}/invoice")
    assert invoice["cancel_note"].startswith("If you cancel: full refund")


# ---------- costs and profit ----------

def test_costs_and_profit_by_month(client, venue):
    month = today()[:7]
    assert client.post("/api/admin/costs", headers=AUTH,
                       json={"month": "2099-01", "kind": "ads", "amount": 5}).status_code == 400
    assert client.post("/api/admin/costs", headers=AUTH,
                       json={"month": month, "kind": "parties", "amount": 5}).status_code == 400
    client.post("/api/admin/costs", headers=AUTH, json={"month": month, "kind": "ads", "amount": 20_000})
    reply = client.post("/api/admin/costs", headers=AUTH,
                        json={"month": month, "kind": "salaries", "amount": 30_000, "note": "Ravi"})
    data = reply.get_json()
    this = next(m for m in data["months"] if m["month"] == month)
    assert (this["costs"], this["profit"]) == (50_000, this["commission"] - 50_000)
    assert this["by_kind"] == {"ads": 20_000, "salaries": 30_000}
    manager = headers_for(client, "manager")
    assert client.get("/api/admin/costs", headers=manager).status_code == 403
    gone = client.delete(f"/api/admin/costs/{data['costs'][0]['id']}", headers=AUTH).get_json()
    assert len(gone["costs"]) == 1


# ---------- the review email ----------

def test_review_email_goes_once_three_days_after_completion(client, db, venue):
    app = client.application
    booking = call(client, "POST", "/bookings", request_body(
        [venue], event_date=in_days(1), customer_email="asha@example.test"), 201)
    path = f"/bookings/{booking['id']}"
    call(client, "POST", f"{path}/status", {"status": "confirmed"})
    call(client, "POST", f"{path}/status", {"status": "completed"})
    sent = []

    def email(address, message):
        sent.append(message[0])
        return True

    def run(day):
        with app.test_request_context():
            reminders.run(db, day, email, None, {"name": "Vihara", "contact": "x"},
                          lambda text: None, site="https://vihara.example")
        return [s for s in sent if "vendors" in s.lower() or "review" in s.lower()]

    assert run(today()) == []  # not on the day it is marked completed
    db.bookings.update_one({"_id": booking["id"]}, {"$set": {
        "completed_at": datetime.now(timezone.utc) - timedelta(days=3)}})
    asked = run(today())
    assert len(asked) == 1
    assert db.bookings.find_one({"_id": booking["id"]})["review_key"]
    assert len(run(today())) == 1  # only once


# ---------- quotes ----------

def quote_body(ids, **more):
    return {**request_body(ids, event_date=DAY), "valid_days": 10, **more}


def test_quote_from_an_enquiry_is_accepted_by_the_family(client, db, venue, lens):
    row = enquiry(client)["enquiries"][0]
    made = call(client, "POST", "/quotes", quote_body([venue, lens], enquiry_id=row["id"],
                                                      note="Rani pink theme"), 201)
    quote = made["quote"]
    assert quote["total"] == 600_000 and quote["status"] == "open"
    assert quote["valid_until"] == in_days(10)
    assert db.enquiries.find_one()["stage"] == "quoted"
    family = client.get(f"/api/quotes/{quote['id']}").get_json()
    assert family["total"] == 600_000 and "phone" not in family and "made_by" not in family
    assert family["note"] == "Rani pink theme" and family["refund_words"]
    assert client.post(f"/api/quotes/{quote['id']}/accept", json={}).status_code == 400
    accepted = client.post(f"/api/quotes/{quote['id']}/accept", json={"consent": True})
    assert accepted.status_code == 201, accepted.get_json()
    booking_id = accepted.get_json()["booking_id"]
    booking = db.bookings.find_one({"_id": booking_id})
    assert (booking["status"], booking["assigned_to"], booking["quote_id"]) == (
        "pending", "owner", quote["id"])
    found = db.enquiries.find_one()
    assert (found["stage"], found["booking_id"]) == ("booked", booking_id)
    # a second tap makes no second booking
    assert client.post(f"/api/quotes/{quote['id']}/accept", json={"consent": True}).status_code == 400
    assert db.bookings.count_documents({}) == 1
    assert client.get(f"/api/quotes/{quote['id']}").get_json()["booking_id"] == booking_id
    assert client.get(f"/quote/{quote['id']}").status_code == 200


def test_quote_checks_dates_and_can_be_withdrawn(client, db, venue):
    call(client, "POST", "/bookings", request_body([venue], event_date=DAY), 201)
    taken = client.post("/api/admin/quotes", headers=AUTH, json=quote_body([venue]))
    assert taken.status_code == 400  # the venue is booked that day
    other = in_days(120)
    quote = call(client, "POST", "/quotes", {**quote_body([venue]), "event_date": other}, 201)["quote"]
    call(client, "DELETE", f"/quotes/{quote['id']}")
    reply = client.post(f"/api/quotes/{quote['id']}/accept", json={"consent": True})
    assert reply.status_code == 400 and "withdrawn" in reply.get_json()["error"]
    assert client.get("/api/quotes/nothing-here").status_code == 404


def test_expired_quote_cannot_be_accepted(client, db, venue):
    quote = call(client, "POST", "/quotes", quote_body([venue]), 201)["quote"]
    db.quotes.update_one({"_id": quote["id"]}, {"$set": {"valid_until": in_days(-1)}})
    assert client.get(f"/api/quotes/{quote['id']}").get_json()["status"] == "expired"
    assert client.post(f"/api/quotes/{quote['id']}/accept", json={"consent": True}).status_code == 400


def test_bookings_staff_make_quotes(client, venue):
    staff = headers_for(client, "bookings")
    reply = client.post("/api/admin/quotes", headers=staff, json=quote_body([venue]))
    assert reply.status_code == 201
    assert client.get("/api/admin/cashflow", headers=staff).status_code == 403


# ---------- the money to come ----------

def test_cash_flow_by_week(client, db, venue):
    booking = call(client, "POST", "/bookings", request_body([venue], event_date=in_days(20)), 201)
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "confirmed"})
    flow = call(client, "GET", "/cashflow?weeks=8")
    assert len(flow["weeks"]) == 8
    assert flow["families"] + flow["late"]["families"] == 500_000
    assert flow["vendors"] > 0  # the venue is paid on the day it works
    assert client.get("/api/admin/cashflow?weeks=99", headers=AUTH).status_code == 400
    assert forecast.week_start("2026-12-09") == "2026-12-07"  # a Monday


# ---------- targets ----------

def test_staff_targets(client):
    staff_id = add_staff(client, "bookings")
    assert client.patch(f"/api/admin/staff/{staff_id}", headers=AUTH,
                        json={"target": -2}).status_code == 400
    reply = client.patch(f"/api/admin/staff/{staff_id}", headers=AUTH, json={"target": 12})
    assert reply.get_json()["target"] == 12
    me = client.get("/api/admin/me", headers=AUTH).get_json()
    assert next(p for p in me["team"] if p["id"] == staff_id)["target"] == 12


# ---------- documents that run out ----------

def test_document_expiry_reaches_the_morning_email(client, db, venue):
    reply = client.put(f"/api/admin/vendors/{venue}/documents/gst", headers=AUTH,
                       json={"checked": True, "expires": in_days(10)})
    gst = next(d for d in reply.get_json()["documents"] if d["key"] == "gst")
    assert gst["expires"] == in_days(10)
    assert checks.running_out(db, today()) == [f"Palace: GST certificate runs out on {in_days(10)}"]
    sections = alerts.compose(db, today(), "owner", "owner")
    assert any(s["heading"] == "Vendor documents running out" for s in sections)
    assert client.put(f"/api/admin/vendors/{venue}/documents/bank", headers=AUTH,
                      json={"checked": True, "expires": "soon"}).status_code == 400


# ---------- booking forms left unsent ----------

def started(**more):
    return {"customer_name": "Kavya", "customer_phone": "9811133344", "consent": True,
            "city": "Delhi", "event_date": DAY, "services": ["venue"], **more}


def test_unsent_booking_form_becomes_an_enquiry_then_booked(client, db, venue):
    assert client.post("/api/checkout/started", json=started(consent=False)).status_code == 400
    assert client.post("/api/checkout/started", json=started()).status_code == 200
    client.post("/api/checkout/started", json=started())  # noted once
    rows = list(db.enquiries.find())
    assert len(rows) == 1
    assert (rows[0]["source"], rows[0]["checkout"], rows[0]["follow_up"]) == (
        "website", True, in_days(1))
    reply = client.post("/api/bookings", json={
        "customer_name": "Kavya", "customer_phone": "+91 98111 33344", "city": "Delhi",
        "event_date": DAY, "consent": True, "items": [{"vendor_id": venue}]})
    assert reply.status_code == 201, reply.get_json()
    found = db.enquiries.find_one()
    assert (found["stage"], found["booking_id"]) == ("booked", reply.get_json()["id"])
    # a family with a booking waiting is not noted again
    client.post("/api/checkout/started", json=started(customer_phone="9811133344"))
    assert db.enquiries.count_documents({}) == 1


def test_unsent_form_trap_keeps_nothing(client, db):
    client.post("/api/checkout/started", json=started(website="x"))
    assert db.enquiries.count_documents({}) == 0


def test_old_enquiries_are_deleted(db):
    old = datetime.now(timezone.utc) - timedelta(days=400)
    db.enquiries.insert_one({"name": "A", "phone": "1", "stage": "lost", "source": "other",
                             "created_at": old, "updated_at": old, "notes": []})
    assert enquiries.drop_old(db) == 1
