"""The website's words, spreadsheets, a vendor's private page and reviews."""

import base64
import csv
import gzip
import io

import pytest
from bson import json_util

from app import create_app
from helpers import in_days
from test_office import add_booking, add_vendor, call

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
JPEG = b"\xff\xd8\xff" + b"0" * 100 + b"\xff\xd9"


@pytest.fixture
def client(db):
    return create_app(db, admin_key=KEY).test_client()


@pytest.fixture
def vendor(client):
    return add_vendor(client, "Palace", "venue", 500_000)


def status(client, booking_id, value):
    call(client, "POST", f"/bookings/{booking_id}/status", {"status": value})


# --- the website ---


def test_words_and_offer(client):
    public = client.get("/api/site").get_json()
    assert [p["key"] for p in public["packages"]] == ["intimate", "classic", "premium", "royal", "ultra"]
    assert "phone" not in public and public["photos"] == []
    call(client, "PATCH", "/content", {"site": {
        "phone": "9000000003", "headline": "Shaadi, sorted", "offer": "Monsoon offer",
        "offer_until": in_days(-1)}})
    public = client.get("/api/site").get_json()
    assert public["phone"] == "9000000003" and public["headline"] == "Shaadi, sorted"
    assert "offer" not in public  # its last day has passed


@pytest.mark.parametrize("body", [
    {"site": {"email": "not an email"}}, {"site": {"headline": "x" * 61}},
    {"packages": []}, {"cities": ["Delhi"]}, {"cities": ["<b>"]},
    {"commission_percent": 101}, {}])
def test_bad_content_is_refused(client, body):
    call(client, "PATCH", "/content", body, 400)


def test_packages_keep_their_key(client):
    packages = call(client, "GET", "/content")["packages"]
    packages[0]["name"] = "Small Wedding"
    saved = call(client, "PATCH", "/content", {"packages": packages})["packages"]
    assert saved[0]["key"] == "intimate" and saved[0]["name"] == "Small Wedding"


def test_an_added_city_can_have_vendors_and_bookings(client):
    call(client, "PATCH", "/content", {"cities": ["Jaipur"]})
    add_vendor(client, "Jaipur Hall", "venue", 100_000, city="Jaipur")
    assert "Jaipur" in client.get("/api/cities").get_json()["beyond"]
    error = call(client, "PATCH", "/content", {"cities": []}, 400)["error"]
    assert "cannot be removed" in error


def test_the_usual_commission_applies_to_new_bookings_only(client, vendor):
    first = add_booking(client, [vendor])
    call(client, "PATCH", "/content", {"commission_percent": 15})
    second = add_booking(client, [vendor], event_date=in_days(70))
    assert (first["commission"], second["commission"]) == (50_000, 75_000)
    assert client.get("/api/settings").get_json()["commission_percent"] == 15


def test_banner_photos(client):
    data = base64.b64encode(JPEG).decode()
    photos = call(client, "POST", "/photos", {"data": data}, 201)["photos"]
    shown = client.get(photos[0]["url"])
    assert shown.data == JPEG and shown.mimetype == "image/jpeg"
    assert client.get("/api/site").get_json()["photos"] == [photos[0]["url"]]
    assert call(client, "DELETE", f"/photos/{photos[0]['id']}")["photos"] == []
    assert client.get(photos[0]["url"]).status_code == 404


def test_only_small_jpegs_are_photos(client):
    call(client, "POST", "/photos", {"data": base64.b64encode(b"<svg/>").decode()}, 400)
    big = b"\xff\xd8\xff" + b"0" * (451 * 1024) + b"\xff\xd9"
    response = client.post("/api/admin/photos", headers=AUTH,
                           json={"data": base64.b64encode(big).decode()})
    assert response.status_code in (400, 413)


# --- spreadsheets and backup ---


def rows_of(client, kind):
    response = client.get(f"/api/admin/export/{kind}.csv", headers=AUTH)
    assert response.status_code == 200
    assert "attachment" in response.headers["Content-Disposition"]
    return list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))


def test_spreadsheets_and_monthly_figures(client, vendor):
    booking = add_booking(client, [vendor], customer_name="=2+2")
    call(client, "POST", f"/bookings/{booking['id']}/payments",
         {"amount": 100_000, "method": "bank", "date": in_days(0)}, 201)
    assert rows_of(client, "bookings")[0]["Customer"] == "'=2+2"  # not run as a formula
    assert rows_of(client, "payments")[0]["Amount"] == "100000"
    assert rows_of(client, "payouts") == [] and rows_of(client, "gst") == []
    cash = call(client, "GET", "/reports")["cash"]
    assert cash == [{"month": in_days(0)[:7], "received": 100_000, "refunded": 0,
                     "to_vendors": 0, "kept": 100_000}]
    call(client, "GET", "/export/staff.csv", code=404)


def test_a_backup_holds_everything(client, vendor):
    response = client.get("/api/admin/backup", headers=AUTH)
    data = json_util.loads(gzip.decompress(response.data))
    assert [v["name"] for v in data["vendors"]] == ["Palace"]
    assert {"staff", "reviews", "settings"} <= set(data)


# --- a vendor's private page ---


def look(client, url):
    return client.get("/api/vendor/me", headers={"X-Vendor-Key": url.split("#")[1]})


def test_the_vendor_sees_their_bookings_and_nothing_about_the_family(client, db, vendor):
    booking = add_booking(client, [vendor])
    status(client, booking["id"], "confirmed")
    url = call(client, "POST", f"/vendors/{vendor}/link", code=201)["url"]
    assert url.split("#")[1] not in str(db.vendors.find_one())
    reply = look(client, url)
    row = reply.get_json()["bookings"][0]
    assert (row["price"], row["commission"], row["share"], row["due"]) == (
        500_000, 50_000, 450_000, 450_000)
    text = reply.get_data(as_text=True)
    assert "Asha" not in text and "9000000002" not in text


def test_a_replaced_or_ended_link_stops_working(client, vendor):
    old = call(client, "POST", f"/vendors/{vendor}/link", code=201)["url"]
    new = call(client, "POST", f"/vendors/{vendor}/link", code=201)["url"]
    assert look(client, old).status_code == 401
    assert look(client, new).status_code == 200
    call(client, "DELETE", f"/vendors/{vendor}/link")
    assert look(client, new).status_code == 401
    assert client.get("/api/vendor/me").status_code == 401


def test_private_vendor_details_are_not_public(client, vendor):
    call(client, "PATCH", f"/vendors/{vendor}", {
        "upi_id": "palace@upi", "bank_account": "1234567890", "pan": "abcde1234f"})
    admin = call(client, "GET", "/vendors")["vendors"][0]
    assert admin["pan"] == "ABCDE1234F"
    public = client.get("/api/vendors").get_data(as_text=True)
    for secret in ("palace@upi", "1234567890", "ABCDE1234F"):
        assert secret not in public


# --- reviews ---


def completed(client, vendor):
    booking = add_booking(client, [vendor])
    status(client, booking["id"], "confirmed")
    status(client, booking["id"], "completed")
    url = call(client, "POST", f"/bookings/{booking['id']}/review-link", code=201)["url"]
    return booking, {"X-Review-Key": url.split("#")[1]}


def test_only_a_finished_booking_can_be_reviewed(client, vendor):
    booking = add_booking(client, [vendor])
    call(client, "POST", f"/bookings/{booking['id']}/review-link", code=400)
    assert client.get("/api/review", headers={"X-Review-Key": "x"}).status_code == 401


def test_a_review_shows_only_after_the_founder_agrees(client, vendor):
    booking, key = completed(client, vendor)
    form = client.get("/api/review", headers=key).get_json()
    assert form["items"][0]["name"] == "Palace" and "customer_name" not in form
    body = {"consent": True, "reviews": [
        {"vendor_id": vendor, "stars": 4, "comment": "Lovely lawn"}]}
    assert client.post("/api/review", headers=key, json=body).status_code == 201
    assert client.post("/api/review", headers=key, json=body).status_code == 400
    public = f"/api/vendors/{vendor}/reviews"
    assert client.get(public).get_json() == {"count": 0, "reviews": []}

    waiting = call(client, "GET", "/reviews")["reviews"][0]
    assert waiting["status"] == "waiting"
    call(client, "PATCH", f"/reviews/{waiting['id']}", {"status": "shown"})
    shown = client.get(public).get_json()
    assert (shown["count"], shown["average"]) == (1, 4.0)
    assert shown["reviews"][0]["comment"] == "Lovely lawn"
    assert "Asha" not in str(shown) and booking["id"] not in str(shown)


@pytest.mark.parametrize("change", [
    {"consent": False}, {"reviews": []}, {"reviews": [{"stars": 5}]},
    {"reviews": [{"vendor_id": "VENDOR", "stars": 6}]}])
def test_bad_reviews_are_refused(client, db, vendor, change):
    _, key = completed(client, vendor)
    body = {"consent": True, "reviews": [{"vendor_id": vendor, "stars": 5}], **change}
    for review in body["reviews"]:
        if review.get("vendor_id") == "VENDOR":
            review["vendor_id"] = vendor
    assert client.post("/api/review", headers=key, json=body).status_code == 400
    assert db.reviews.count_documents({}) == 0
