"""Vendors' packages, changes they ask for from their own link, their answers to
requests, and the team's morning email."""

import pytest

import alerts
import mailer
from app import create_app
from helpers import in_days
from test_office import add_vendor, call
from test_team import OWNER_HASH, headers_for

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
DAY = in_days(60)
SILVER = {"name": "Silver", "price": 50_000, "includes": ["One day", "300 photos"]}
GOLD = {"name": "Gold", "price": 90_000, "includes": ["Two days", "Album", "Film"]}


class Outbox:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)

    def to(self, address):
        return [m for m in self.messages if m["To"] == address]


@pytest.fixture
def outbox():
    return Outbox()


@pytest.fixture
def app(db, monkeypatch, outbox):
    monkeypatch.setenv("ADMIN_USERNAME", "founder")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", OWNER_HASH)
    sender = mailer.Mailer(outbox, "bookings@vihara.example", "Vihara", 200)
    monkeypatch.setattr("mailer.from_env", lambda online, name: sender)
    return create_app(db, admin_key=KEY)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def lens(client):
    return add_vendor(client, "Lens Story", "photographer", 60_000,
                      email="lens@example.test", packages=[GOLD, SILVER])


@pytest.fixture
def feast(client):
    return add_vendor(client, "Royal Feast", "caterer", 400_000, email="feast@example.test")


def link(client, vendor_id):
    url = call(client, "POST", f"/vendors/{vendor_id}/link", code=201)["url"]
    return {"X-Vendor-Key": url.split("#")[1]}


def public_vendor(client, vendor_id):
    return next(v for v in client.get("/api/vendors").get_json()["vendors"]
                if v["id"] == vendor_id)


def family_books(client, items, code=201):
    response = client.post("/api/bookings", json={
        "customer_name": "Priya Sharma", "customer_phone": "9000000001",
        "customer_email": "priya@example.test", "city": "Delhi", "event_date": DAY,
        "consent": True, "items": items})
    assert response.status_code == code, response.get_json()
    return response.get_json()


# ---------- packages ----------

def test_packages_are_sorted_and_the_price_is_the_cheapest(client, lens):
    vendor = public_vendor(client, lens)
    assert [p["name"] for p in vendor["packages"]] == ["Silver", "Gold"]
    assert vendor["price"] == 50_000
    assert vendor["packages"][1]["includes"] == ["Two days", "Album", "Film"]


@pytest.mark.parametrize("package, words", [
    ({"name": "", "price": 1, "includes": ["x"]}, "needs a name"),
    ({"name": "Bad", "price": 0, "includes": ["x"]}, "above 0"),
    ({"name": "Bad", "price": 5, "includes": []}, "includes"),
])
def test_a_package_needs_a_name_a_price_and_what_it_includes(client, package, words):
    response = client.post("/api/admin/vendors", headers=AUTH, json={
        "name": "X", "category": "mehendi", "city": "Delhi", "price": 5, "rating": 4,
        "packages": [package]})
    assert response.status_code == 400 and words in response.get_json()["error"]


def test_the_price_cannot_disagree_with_the_packages(client, lens):
    error = call(client, "PATCH", f"/vendors/{lens}", {"price": 10}, 400)
    assert "cheapest package" in error["error"]


def test_a_family_must_choose_a_package_and_pays_its_price(client, lens):
    error = family_books(client, [{"vendor_id": lens}], 400)
    assert "package_id is required" in error["error"]
    gold = public_vendor(client, lens)["packages"][1]["id"]
    booking = family_books(client, [{"vendor_id": lens, "package_id": gold}])
    assert booking["items"][0]["package"]["name"] == "Gold"
    assert booking["total"] == 90_000


def test_a_booking_keeps_its_package_when_the_vendor_changes_it(client, db, lens):
    gold = public_vendor(client, lens)["packages"][1]["id"]
    booking = family_books(client, [{"vendor_id": lens, "package_id": gold}])
    call(client, "PATCH", f"/vendors/{lens}", {"packages": [SILVER]})
    saved = db.bookings.find_one({"_id": booking["id"]})
    assert saved["items"][0]["package"]["price"] == 90_000
    row = call(client, "PATCH", f"/bookings/{booking['id']}", {"discount": 1_000})
    assert row["items"][0]["package_id"] == gold and row["total"] == 89_000


def test_vendors_hear_of_a_new_request_with_nothing_about_the_family(client, outbox, lens,
                                                                     feast):
    gold = public_vendor(client, lens)["packages"][1]["id"]
    family_books(client, [{"vendor_id": lens, "package_id": gold}, {"vendor_id": feast}])
    [note] = outbox.to("lens@example.test")
    text = note.get_body(preferencelist=("plain",)).get_content()
    assert "accept or decline" in text and "Gold" in text
    assert "Priya" not in text and "9000000001" not in text
    assert len(outbox.to("feast@example.test")) == 1


# ---------- answers ----------

def test_the_booking_is_confirmed_once_every_vendor_accepts(client, outbox, lens, feast):
    gold = public_vendor(client, lens)["packages"][1]["id"]
    booking = family_books(client, [{"vendor_id": lens, "package_id": gold},
                                    {"vendor_id": feast}])
    path = f"/api/vendor/bookings/{booking['id']}/answer"
    me = client.post(path, headers=link(client, lens), json={"answer": "accepted"}).get_json()
    [row] = me["bookings"]
    assert row["status"] == "pending" and row["answer"] == "accepted"
    assert row["package"]["name"] == "Gold"
    before = len(outbox.to("priya@example.test"))
    client.post(path, headers=link(client, feast), json={"answer": "accepted"})
    row = call(client, "GET", "/bookings")["bookings"][0]
    assert row["status"] == "confirmed"
    assert {i["answer"] for i in row["items"]} == {"accepted"}
    assert len(outbox.to("priya@example.test")) == before + 1


def test_a_decline_keeps_the_booking_waiting_with_the_reason(client, lens, feast):
    booking = family_books(client, [{"vendor_id": feast}])
    path = f"/api/vendor/bookings/{booking['id']}/answer"
    reply = client.post(path, headers=link(client, feast),
                        json={"answer": "declined", "note": "Busy with another wedding"})
    assert reply.status_code == 200
    row = call(client, "GET", "/bookings")["bookings"][0]
    assert row["status"] == "pending"
    assert row["items"][0]["answer"] == "declined"
    assert row["items"][0]["answer_note"] == "Busy with another wedding"


def test_answers_are_only_for_your_own_waiting_requests(client, lens, feast):
    booking = family_books(client, [{"vendor_id": feast}])
    path = f"/api/vendor/bookings/{booking['id']}/answer"
    assert client.post(path, headers=link(client, lens),
                       json={"answer": "accepted"}).status_code == 400
    assert client.post(path, headers=link(client, feast),
                       json={"answer": "maybe"}).status_code == 400
    call(client, "POST", f"/bookings/{booking['id']}/status", {"status": "cancelled"})
    assert client.post(path, headers=link(client, feast),
                       json={"answer": "accepted"}).status_code == 400


def test_changing_the_vendor_or_date_asks_again(client, lens, feast):
    booking = family_books(client, [{"vendor_id": feast}])
    client.post(f"/api/vendor/bookings/{booking['id']}/answer", headers=link(client, feast),
                json={"answer": "declined"})
    row = call(client, "PATCH", f"/bookings/{booking['id']}", {"event_date": in_days(70)})
    assert "answer" not in row["items"][0]


# ---------- changes from the vendor's link ----------

def test_a_vendors_changes_wait_for_the_founder(client, lens):
    key = link(client, lens)
    platinum = {"name": "Platinum", "price": 150_000, "includes": ["Three days", "Drone"]}
    me = client.put("/api/vendor/profile", headers=key, json={
        "packages": [SILVER, GOLD, platinum], "about": "Candid work across Bijnor",
        "drive_url": "https://drive.google.com/drive/folders/abc123"}).get_json()
    assert me["proposed"]["about"] == "Candid work across Bijnor"
    assert len(me["proposed"]["packages"]) == 3
    assert len(public_vendor(client, lens)["packages"]) == 2  # not yet
    vendor = next(v for v in call(client, "GET", "/vendors")["vendors"] if v["id"] == lens)
    assert set(vendor["proposal"]["changes"]) >= {"packages", "about", "drive_url"}
    staff = headers_for(client, "bookings")
    assert client.post(f"/api/admin/vendors/{lens}/proposal",
                       headers=staff).status_code == 403
    call(client, "POST", f"/vendors/{lens}/proposal")
    shown = public_vendor(client, lens)
    assert [p["name"] for p in shown["packages"]] == ["Silver", "Gold", "Platinum"]
    assert shown["about"] == "Candid work across Bijnor"
    assert client.get("/api/vendor/me", headers=key).get_json()["proposed"] is None


def test_a_turned_down_or_withdrawn_change_is_forgotten(client, lens):
    key = link(client, lens)
    client.put("/api/vendor/profile", headers=key, json={"about": "New words"})
    call(client, "DELETE", f"/vendors/{lens}/proposal")
    assert client.get("/api/vendor/me", headers=key).get_json()["proposed"] is None
    client.put("/api/vendor/profile", headers=key, json={"about": "Again"})
    me = client.delete("/api/vendor/profile", headers=key).get_json()
    assert me["proposed"] is None and public_vendor(client, lens).get("about", "") == ""


def test_a_vendor_cannot_change_what_is_not_theirs(client, lens):
    reply = client.put("/api/vendor/profile", headers=link(client, lens),
                       json={"commission_percent": 1, "rating": 5})
    assert reply.status_code == 400


def test_a_change_that_matches_what_is_shown_asks_for_nothing(client, lens):
    me = client.put("/api/vendor/profile", headers=link(client, lens),
                    json={"packages": public_vendor(client, lens)["packages"]}).get_json()
    assert me["proposed"] is None


# ---------- the morning email ----------

def morning(app, db, outbox):
    with app.test_request_context():
        return alerts.run(db, in_days(0), app_email(app, outbox), {"name": "Vihara"},
                          lambda text: None)


def app_email(app, outbox):
    def send(address, message, what):
        outbox.send({"To": address, "Subject": message[0], "text": message[1]})
        return True
    return send


def test_the_owner_and_each_staff_member_get_their_own(app, client, db, outbox, feast):
    call(client, "PATCH", "/settings", {"alerts_email": "owner@example.test"})
    member = call(client, "POST", "/staff", {"username": "seema", "name": "Seema",
                                             "role": "bookings", "password": "a-long-password",
                                             "email": "seema@example.test"}, 201)
    assert member["email"] == "seema@example.test"
    booking = family_books(client, [{"vendor_id": feast}])
    client.post(f"/api/vendor/bookings/{booking['id']}/answer", headers=link(client, feast),
                json={"answer": "declined", "note": "Away"})
    assert morning(app, db, outbox) == {"sent": 1, "nothing": 1, "already": 0, "failed": 0}
    [mail] = outbox.to("owner@example.test")
    assert "Vendors who declined" in mail["text"] and "Away" in mail["text"]
    # Given to Seema, it shows in hers too; nobody gets it twice in a day.
    call(client, "PUT", f"/bookings/{booking['id']}/assign", {"to": member["id"]})
    assert morning(app, db, outbox)["already"] == 1
    assert len(outbox.to("seema@example.test")) == 1


def test_staff_preview_only_their_own(client, feast):
    family_books(client, [{"vendor_id": feast}])
    staff = headers_for(client, "bookings")
    page = client.get("/api/admin/alerts", headers=staff).get_json()
    assert page["sections"] == []
    owner = call(client, "GET", "/alerts")
    assert owner["sections"][0]["heading"] == "Requests waiting for vendors"
    assert client.post("/api/admin/alerts/run", headers=staff).status_code == 403


def test_the_alerts_address_must_be_an_email(client):
    error = call(client, "PATCH", "/settings", {"alerts_email": "not-an-address"}, 400)
    assert "alerts_email" in error["error"]
    assert call(client, "PATCH", "/settings", {"alerts_email": ""})["alerts_email"] == ""
