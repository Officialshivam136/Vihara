"""Staff accounts, what each role may see and do, and the activity log."""

import pytest

from app import create_app
from helpers import in_days
from security import hash_password
from test_office import add_vendor, request_body

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
OWNER_PASSWORD = "owner-password-for-tests"
STAFF_PASSWORD = "staff-password-for-tests"
OWNER_HASH = hash_password(OWNER_PASSWORD)


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "founder")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", OWNER_HASH)
    return create_app(db, admin_key=KEY).test_client()


def add_staff(client, role, username="ravi"):
    response = client.post("/api/admin/staff", headers=AUTH, json={
        "username": username, "name": username.title(), "role": role,
        "password": STAFF_PASSWORD})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def sign_in(client, username="ravi", password=STAFF_PASSWORD):
    return client.post("/api/login", json={"username": username, "password": password})


def headers_for(client, role, username="ravi"):
    add_staff(client, role, username)
    return {"X-Admin-Key": sign_in(client, username).get_json()["session"]}


@pytest.fixture
def booking_id(client):
    vendor = add_vendor(client, "Palace", "venue", 500_000, upi_id="palace@upi")
    response = client.post("/api/admin/bookings", headers=AUTH, json=request_body([vendor]))
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def test_staff_sign_in_and_are_known_by_name(client):
    headers = headers_for(client, "manager")
    me = client.get("/api/admin/me", headers=headers).get_json()
    assert (me["role"], me["name"]) == ("manager", "Ravi")
    # the team, for handing bookings to each other
    assert me["team"] == [{"id": "owner", "name": "Owner"}, {"id": me["me"], "name": "Ravi"}]
    assert client.get("/api/admin/me", headers=AUTH).get_json()["role"] == "owner"
    assert sign_in(client, password="wrong-password-here").status_code == 401


def test_the_stored_password_is_not_the_password(client, db):
    add_staff(client, "manager")
    assert STAFF_PASSWORD not in str(db.staff.find_one())


def test_bookings_staff_see_no_money(client, booking_id):
    headers = headers_for(client, "bookings")
    row = client.get("/api/admin/bookings", headers=headers).get_json()["bookings"][0]
    for key in ("commission", "paid", "balance", "payments", "vendor_money"):
        assert key not in row
    assert "cut" not in row["items"][0] and "rate" not in row["items"][0]
    assert row["total"] == 500_000
    vendor = client.get("/api/admin/vendors", headers=headers).get_json()["vendors"][0]
    assert "upi_id" not in vendor


@pytest.mark.parametrize("method, path", [
    ("POST", "/bookings/{id}/payments"), ("POST", "/bookings/{id}/invoice"),
    ("POST", "/bookings/{id}/erase"), ("GET", "/applications"), ("POST", "/vendors"),
    ("GET", "/reports"), ("GET", "/export/bookings.csv"), ("GET", "/settings"),
    ("GET", "/backup"), ("GET", "/staff"), ("GET", "/activity")])
def test_bookings_staff_are_refused(client, booking_id, method, path):
    headers = headers_for(client, "bookings")
    response = client.open("/api/admin" + path.format(id=booking_id), method=method,
                           headers=headers, json={})
    assert response.status_code == 403
    assert "ask the owner" in response.get_json()["error"]


def test_bookings_staff_do_booking_work_but_not_prices(client, booking_id):
    headers = headers_for(client, "bookings")
    path = f"/api/admin/bookings/{booking_id}"
    reply = client.post(f"{path}/notes", headers=headers, json={"text": "Called"})
    assert reply.status_code == 201 and "commission" not in reply.get_json()
    assert reply.get_json()["notes"][0]["by"] == "Ravi"
    assert client.patch(path, headers=headers, json={"guests": 200}).status_code == 200
    for body in ({"discount": 100}, {"commission_percent": 0}):
        assert client.patch(path, headers=headers, json=body).status_code == 403


@pytest.mark.parametrize("method, path", [
    ("PATCH", "/settings"), ("PATCH", "/content"), ("GET", "/backup"), ("GET", "/staff"),
    ("POST", "/staff"), ("GET", "/activity")])
def test_a_manager_cannot_do_the_owners_work(client, method, path):
    headers = headers_for(client, "manager")
    response = client.open("/api/admin" + path, method=method, headers=headers, json={})
    assert response.status_code == 403


@pytest.mark.parametrize("change", [
    {"active": False}, {"password": "another-long-password"}, {"role": "bookings"}, None])
def test_changing_someone_ends_their_session(client, change):
    staff_id = add_staff(client, "manager")
    headers = {"X-Admin-Key": sign_in(client).get_json()["session"]}
    if change is None:
        assert client.delete(f"/api/admin/staff/{staff_id}", headers=AUTH).status_code == 200
    else:
        assert client.patch(f"/api/admin/staff/{staff_id}", headers=AUTH,
                            json=change).status_code == 200
    assert client.get("/api/admin/me", headers=headers).status_code == 401


def test_a_made_up_session_is_refused(client):
    session = headers_for(client, "bookings")["X-Admin-Key"]
    parts = session.split(".")
    parts[3] = str(int(parts[3]) + 1)  # a longer life
    forged = {"X-Admin-Key": ".".join(parts)}
    assert client.get("/api/admin/me", headers=forged).status_code == 401


def test_bad_staff_details_are_refused(client):
    add_staff(client, "manager")
    good = {"username": "meena", "name": "Meena", "role": "manager", "password": STAFF_PASSWORD}
    for change in ({"username": "ravi"}, {"username": "Founder"}, {"username": "a b"},
                   {"role": "owner"}, {"password": "short"}):
        response = client.post("/api/admin/staff", headers=AUTH, json={**good, **change})
        assert response.status_code == 400, change


def test_staff_need_the_owners_sign_in_to_be_set_up(db):
    client = create_app(db, admin_key=KEY).test_client()
    assert client.get("/api/admin/staff", headers=AUTH).get_json()["possible"] is False
    response = client.post("/api/admin/staff", headers=AUTH, json={})
    assert response.status_code == 400
    assert "set_admin_login.py" in response.get_json()["error"]


def test_the_activity_log_says_who_did_what(client, booking_id):
    headers = headers_for(client, "bookings")
    client.post(f"/api/admin/bookings/{booking_id}/notes", headers=headers,
                json={"text": "secret words"})
    client.get("/api/admin/bookings", headers=headers)  # looking is not logged
    client.post("/api/admin/bookings", headers=headers,
                json=request_body([], event_date=in_days(90)))  # refused: not logged
    log = client.get("/api/admin/activity", headers=AUTH).get_json()["activity"]
    assert [(r["who"], r["what"]) for r in log[:3]] == [
        ("Ravi", "added a note"), ("Ravi", "signed in"), ("Owner", "added a staff member")]
    assert log[0]["ref"] == booking_id
    assert "secret words" not in str(log) and STAFF_PASSWORD not in str(log)
