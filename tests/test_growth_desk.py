"""Discount codes, the bundle rule, featured vendors (growth.py), document checks
(checks.py), disputes and support tickets (desk.py) and articles (articles.py)."""

from datetime import datetime, timedelta, timezone

import pytest

import desk
import housekeeping
from app import create_app
from config import today
from helpers import in_days

KEY = "admin-key-for-tests-only"
HEAD = {"X-Admin-Key": KEY}


@pytest.fixture
def app_client(db):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(client, name="Lens", category="photographer", price=100000):
    reply = client.post("/api/admin/vendors", headers=HEAD, json={
        "name": name, "category": category, "city": "Delhi", "price": price, "rating": 4})
    assert reply.status_code == 201, reply.get_json()
    return reply.get_json()["id"]


def book(client, ids, **changes):
    return client.post("/api/bookings", json={
        "customer_name": "Test Family", "customer_phone": "98100 12345", "city": "Delhi",
        "event_date": in_days(60), "consent": True,
        "items": [{"vendor_id": i} for i in ids], **changes})


def code(client, **changes):
    return client.post("/api/admin/promos", headers=HEAD,
                       json={"code": "shaadi10", "kind": "percent", "value": 5, **changes})


def error_of(response, status=400):
    assert response.status_code == status, response.get_json()
    return response.get_json()["error"]


# --- discount codes ---

def test_a_code_takes_money_off_our_commission(app_client, db):
    vendor = add_vendor(app_client)
    assert code(app_client).status_code == 201
    preview = app_client.post("/api/discount", json={"code": "Shaadi10", "total": 100000,
                                                    "services": 1}).get_json()
    assert preview["discount"] == 5000 and preview["code"] == "SHAADI10"
    reply = book(app_client, [vendor], discount_code="shaadi10")
    assert reply.status_code == 201, reply.get_json()
    stored = db.bookings.find_one()
    assert stored["discount"] == 5000 and stored["total"] == 95000
    assert stored["commission"] == 10000 - 5000 and stored["items"][0]["price"] == 100000
    assert db.promo_codes.find_one()["used"] == 1


def test_a_discount_is_never_more_than_the_commission(app_client, db):
    vendor = add_vendor(app_client)
    code(app_client, kind="flat", value=50000)
    assert book(app_client, [vendor], discount_code="SHAADI10").status_code == 201
    stored = db.bookings.find_one()
    assert stored["discount"] == 10000 and stored["commission"] == 0


@pytest.mark.parametrize("changes, message", [
    ({"until": "2020-01-01"}, "has expired"),
    ({"min_total": 500000}, "needs a bundle of at least"),
])
def test_codes_that_do_not_apply(app_client, changes, message):
    vendor = add_vendor(app_client)
    code(app_client, **changes)
    assert message in error_of(book(app_client, [vendor], discount_code="SHAADI10"))


def test_a_code_can_be_used_up_or_switched_off(app_client):
    first, second = add_vendor(app_client), add_vendor(app_client, "Feast", "caterer")
    code(app_client, max_uses=1)
    assert book(app_client, [first], discount_code="SHAADI10").status_code == 201
    assert "used up" in error_of(book(app_client, [second], discount_code="SHAADI10"))
    app_client.patch("/api/admin/promos/SHAADI10", headers=HEAD, json={"active": False})
    assert "not valid" in error_of(book(app_client, [second], discount_code="SHAADI10"))
    assert "not valid" in error_of(book(app_client, [second], discount_code="NOPE"))


def test_bad_codes_are_refused(app_client):
    assert error_of(code(app_client, code="a")).startswith("code")
    assert error_of(code(app_client, value=80)).startswith("value")
    code(app_client)
    assert "already exists" in error_of(code(app_client))


def test_only_the_owner_makes_codes(app_client, db):
    assert app_client.post("/api/discount", json={"code": "X", "total": 1, "services": 1}
                           ).status_code == 400  # anyone may check one
    assert app_client.post("/api/admin/promos", json={}).status_code == 401


def test_a_code_for_a_package_shows_on_its_card(app_client):
    code(app_client, package_key="ultra")
    packs = {p["key"]: p for p in app_client.get("/api/site").get_json()["packages"]}
    assert packs["ultra"]["offer"] == "5% off with code SHAADI10" and all("offer" not in p for k, p in packs.items() if k != "ultra")


# --- the bundle rule ---

def test_a_bigger_bundle_gets_the_bundle_discount(app_client, db):
    ids = [add_vendor(app_client), add_vendor(app_client, "Feast", "caterer")]
    reply = app_client.patch("/api/admin/pricing", headers=HEAD,
                             json={"bundle_rule": {"min_services": 2, "percent": 3}})
    assert reply.get_json()["bundle_rule"] == {"min_services": 2, "percent": 3}
    assert app_client.get("/api/pricing").get_json()["bundle_rule"]["percent"] == 3
    book(app_client, ids)
    assert db.bookings.find_one()["discount"] == 6000
    assert "promo_code" not in db.bookings.find_one()


def test_the_better_of_code_and_bundle_is_used(app_client, db):
    ids = [add_vendor(app_client), add_vendor(app_client, "Feast", "caterer")]
    app_client.patch("/api/admin/pricing", headers=HEAD,
                     json={"bundle_rule": {"min_services": 2, "percent": 3}})
    code(app_client)  # 5%
    book(app_client, ids, discount_code="SHAADI10")
    assert db.bookings.find_one()["discount"] == 10000


@pytest.mark.parametrize("rule", [{"min_services": 1, "percent": 3},
                                  {"min_services": 2, "percent": 90}, "x"])
def test_bad_bundle_rules(app_client, rule):
    assert app_client.patch("/api/admin/pricing", headers=HEAD,
                            json={"bundle_rule": rule}).status_code == 400


# --- featured vendors ---

def test_a_featured_vendor_comes_first_with_a_label(app_client):
    add_vendor(app_client, "Alpha Lens")
    later = add_vendor(app_client, "Zeta Lens")
    reply = app_client.post(f"/api/admin/vendors/{later}/featured", headers=HEAD,
                            json={"until": in_days(30), "fee": 2000})
    assert reply.status_code == 201
    assert reply.get_json()["featured"][0]["fee"] == 2000
    vendors = app_client.get("/api/vendors").get_json()["vendors"]
    assert [v["name"] for v in vendors] == ["Zeta Lens", "Alpha Lens"]
    assert vendors[0]["featured"] is True and "featured" not in vendors[1]
    app_client.delete(f"/api/admin/vendors/{later}/featured", headers=HEAD)
    assert "featured" not in app_client.get("/api/vendors").get_json()["vendors"][-1]


def test_featuring_needs_a_future_date(app_client):
    vendor = add_vendor(app_client)
    assert app_client.post(f"/api/admin/vendors/{vendor}/featured", headers=HEAD,
                           json={"until": "2020-01-01"}).status_code == 400


# --- documents ---

def test_approval_needs_the_id_proof_checked(app_client, db):
    app_client.post("/api/vendor-applications", json={
        "name": "Rose Studio", "category": "photographer", "city": "Noida", "serves": ["Delhi"],
        "price": 55000, "contact_name": "Asha", "phone": "98765 43210",
        "email": "asha@example.com", "consent": True})
    [one] = app_client.get("/api/admin/applications", headers=HEAD).get_json()["applications"]
    assert [d["key"] for d in one["documents"]] == ["id_proof", "business", "gst", "bank"]
    approve = f"/api/admin/applications/{one['id']}/approve"
    assert "ID proof" in error_of(app_client.post(approve, headers=HEAD, json={}))
    docs = f"/api/admin/applications/{one['id']}/documents"
    checked = app_client.put(f"{docs}/id_proof", headers=HEAD,
                             json={"checked": True, "note": "PAN seen on WhatsApp"}).get_json()
    assert checked["documents"][0]["checked_by"] == "Owner"
    assert checked["documents"][0]["note"] == "PAN seen on WhatsApp"
    assert app_client.put(f"{docs}/passport", headers=HEAD, json={"checked": True}).status_code == 400
    vendor = app_client.post(approve, headers=HEAD, json={}).get_json()
    assert vendor["documents"][0]["checked_on"] == today()
    path = f"/api/admin/vendors/{vendor['id']}/documents/gst"
    assert app_client.put(path, headers=HEAD, json={"checked": True}).status_code == 200
    unticked = app_client.put(path, headers=HEAD, json={"checked": False}).get_json()
    assert "checked_by" not in unticked["documents"][2]
    assert "documents" not in app_client.get("/api/vendors").get_data(as_text=True)


# --- tickets ---

def ticket(client, **changes):
    return client.post("/api/admin/tickets", headers=HEAD, json={
        "kind": "vendor_complaint", "name": "Meera", "phone": "98100 12345",
        "subject": "Photographer did not come", "issue": "no_show", **changes})


def test_a_complaint_moves_from_open_to_closed(app_client):
    vendor = add_vendor(app_client)
    assert "vendor_id" in error_of(ticket(app_client))
    reply = ticket(app_client, vendor_id=vendor, assigned_to="Owner")
    assert reply.status_code == 201, reply.get_json()
    [shown] = reply.get_json()["tickets"]
    assert shown["vendor_name"] == "Lens" and shown["status"] == "open"
    assert reply.get_json()["team"] == ["Owner"]
    path = f"/api/admin/tickets/{shown['id']}"
    app_client.post(f"{path}/notes", headers=HEAD, json={"text": "Called the vendor"})
    assert "resolution" in error_of(app_client.patch(path, headers=HEAD, json={"status": "closed"}))
    [closed] = app_client.patch(path, headers=HEAD, json={
        "status": "closed", "resolution": "Refunded the photography part"}).get_json()["tickets"]
    assert closed["status"] == "closed" and closed["notes"][0]["text"] == "Called the vendor"
    [again] = app_client.patch(path, headers=HEAD, json={"status": "working"}).get_json()["tickets"]
    assert "resolution" not in again and "closed_at" not in again


def test_support_needs_no_vendor_and_tickets_check_what_they_name(app_client):
    assert ticket(app_client, kind="support", subject="How do I pay?").status_code == 201
    assert "booking_id" in error_of(ticket(app_client, kind="support", booking_id="nope"))
    assert "assigned_to" in error_of(ticket(app_client, kind="support", assigned_to="Ghost"))
    assert "issue" in error_of(ticket(app_client, issue="rude"))


def test_closed_tickets_are_deleted_after_a_year(app_client, db):
    ticket(app_client, kind="support")
    old = datetime.now(timezone.utc) - timedelta(days=desk.KEEP_DAYS + 1)
    db.tickets.update_many({}, {"$set": {"status": "closed", "closed_at": old,
                                         "resolution": "done"}})
    housekeeping.run(db, 12)
    assert db.tickets.count_documents({}) == 0


# --- articles ---

def article(client, **changes):
    return client.post("/api/admin/articles", headers=HEAD, json={
        "kind": "tip", "title": "Book the venue first",
        "body": "Venues fill up early.\n\nThen the caterer.", **changes})


def test_only_published_articles_reach_families(app_client):
    draft = article(app_client).get_json()["articles"][0]
    assert draft["body"] == ["Venues fill up early.", "Then the caterer."]
    assert app_client.get("/api/articles").get_json()["articles"] == []
    path = f"/api/admin/articles/{draft['id']}"
    app_client.put(path, headers=HEAD, json={"kind": "tip", "title": "Book the venue first",
                                             "body": "Venues fill up early.", "published": True})
    [shown] = app_client.get("/api/articles").get_json()["articles"]
    assert shown["title"] == "Book the venue first" and "published" not in shown
    assert app_client.delete(path, headers=HEAD).status_code == 200
    assert app_client.get("/api/articles").get_json()["articles"] == []


def test_a_spotlight_needs_a_vendor_and_hides_with_them(app_client):
    assert "vendor_id" in error_of(article(app_client, kind="spotlight"))
    vendor = add_vendor(app_client)
    assert article(app_client, kind="spotlight", vendor_id=vendor,
                   published=True).status_code == 201
    assert app_client.get("/api/articles").get_json()["articles"][0]["vendor_name"] == "Lens"
    app_client.patch(f"/api/admin/vendors/{vendor}", headers=HEAD, json={"hidden": True})
    assert app_client.get("/api/articles").get_json()["articles"] == []


def test_articles_need_the_admin(app_client):
    assert app_client.post("/api/admin/articles", json={}).status_code == 401
    assert app_client.get("/api/admin/tickets").status_code == 401
