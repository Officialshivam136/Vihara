"""Families asking about their own details (requests_log.py)."""

from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId

import housekeeping
import requests_log
from app import create_app
from config import today
from helpers import booking

KEY = "admin-key-for-tests-only"
HEAD = {"X-Admin-Key": KEY}


@pytest.fixture
def app_client(db):
    return create_app(db, admin_key=KEY).test_client()


def note(client, **changes):
    body = {"name": "Meera Gupta", "phone": "+91 98100 12345", "kind": "erase", **changes}
    return client.post("/api/admin/requests", headers=HEAD, json=body)


def test_a_request_is_noted_and_finds_their_bookings(app_client, db):
    db.bookings.insert_one(booking("b1", ObjectId(), customer_phone="98100-12345"))
    db.bookings.insert_one(booking("b2", ObjectId(), customer_phone="99999 00000"))
    reply = note(app_client, details="Called on Monday")
    assert reply.status_code == 201, reply.get_json()
    [shown] = reply.get_json()["requests"]
    assert shown["kind"] == "erase" and shown["status"] == "open"
    assert shown["received"] == today() and shown["details"] == "Called on Monday"
    assert shown["bookings"] == ["b1"]


def test_marking_done_and_reopening(app_client):
    [shown] = note(app_client).get_json()["requests"]
    path = f"/api/admin/requests/{shown['id']}"
    [done] = app_client.patch(path, headers=HEAD,
                              json={"status": "done", "answer": "Erased booking b1"}).get_json()["requests"]
    assert done["status"] == "done" and done["answer"] == "Erased booking b1"
    assert done["done_on"] == datetime.now(timezone.utc).date().isoformat()
    [again] = app_client.patch(path, headers=HEAD, json={"status": "open"}).get_json()["requests"]
    assert again["status"] == "open" and "answer" not in again and "done_on" not in again


def test_open_requests_come_first(app_client):
    first = note(app_client, name="First").get_json()["requests"][0]
    app_client.patch(f"/api/admin/requests/{first['id']}", headers=HEAD, json={"status": "done"})
    names = [r["name"] for r in note(app_client, name="Second").get_json()["requests"]]
    assert names == ["Second", "First"]


@pytest.mark.parametrize("changes, field", [
    ({"kind": "delete"}, "kind"),
    ({"name": ""}, "name"),
    ({"phone": "12345"}, "phone"),
    ({"received": "2020-02-30"}, "received"),
    ({"received": "2999-01-01"}, "received"),
])
def test_bad_requests_are_refused(app_client, db, changes, field):
    reply = note(app_client, **changes)
    assert reply.status_code == 400 and reply.get_json()["error"].startswith(field)
    assert db.privacy_requests.count_documents({}) == 0


def test_unknown_request_and_bad_status(app_client):
    assert app_client.patch("/api/admin/requests/" + "0" * 24, headers=HEAD,
                            json={"status": "done"}).status_code == 404
    [shown] = note(app_client).get_json()["requests"]
    assert app_client.patch(f"/api/admin/requests/{shown['id']}", headers=HEAD,
                            json={"status": "lost"}).status_code == 400


def test_done_requests_are_deleted_after_a_year(app_client, db):
    [shown] = note(app_client).get_json()["requests"]
    note(app_client, name="Still open")
    app_client.patch(f"/api/admin/requests/{shown['id']}", headers=HEAD, json={"status": "done"})
    long_ago = datetime.now(timezone.utc) - timedelta(days=requests_log.KEEP_DAYS + 1)
    db.privacy_requests.update_many({"status": "done"}, {"$set": {"done_at": long_ago}})
    housekeeping.run(db, 12)
    assert [r["name"] for r in db.privacy_requests.find()] == ["Still open"]


def test_requests_need_the_admin(app_client):
    assert app_client.get("/api/admin/requests").status_code == 401
    assert app_client.post("/api/admin/requests", json={}).status_code == 401
