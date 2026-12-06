"""Samples of a vendor's own work: photos and a Google Drive link (work.py)."""

import base64
from datetime import datetime, timedelta, timezone

import pytest

import housekeeping
import work
from app import create_app

KEY = "admin-key-for-tests-only"
HEAD = {"X-Admin-Key": KEY}
DRIVE = "https://drive.google.com/drive/folders/abc123"


def jpeg(size=200, fill=b"x"):
    """Enough of a JPEG for the server's checks: its start and end marks."""
    return base64.b64encode(b"\xff\xd8\xff" + fill * size + b"\xff\xd9").decode()


@pytest.fixture
def app_client(db):
    return create_app(db, admin_key=KEY).test_client()


def application(**changes):
    return {
        "name": "Rose Studio", "category": "photographer", "city": "Noida",
        "serves": ["Delhi"], "price": 55000, "contact_name": "Asha",
        "phone": "98765 43210", "email": "asha@example.com", "consent": True,
        **changes,
    }


def apply(client, **changes):
    return client.post("/api/vendor-applications", json=application(**changes))


def waiting(client):
    return client.get("/api/admin/applications", headers=HEAD).get_json()["applications"]


def error_of(response, code=400):
    assert response.status_code == code, response.get_json()
    return response.get_json()["error"]


def listed(client, name):
    return next(v for v in client.get("/api/vendors").get_json()["vendors"] if v["name"] == name)


def test_a_registration_carries_photos_and_a_drive_link(app_client):
    sent = apply(app_client, drive_url=DRIVE, work_photos=[jpeg(), jpeg(fill=b"y")], photo_rights=True)
    assert sent.status_code == 201, sent.get_json()
    [shown] = waiting(app_client)
    assert shown["drive_url"] == DRIVE and len(shown["work_photos"]) == 2
    photo = app_client.get(shown["work_photos"][0])
    assert photo.status_code == 200 and photo.mimetype == "image/jpeg"
    assert photo.data.startswith(b"\xff\xd8\xff")


def test_photos_need_the_rights_box(app_client):
    assert error_of(apply(app_client, work_photos=[jpeg()])).startswith("photo_rights")


@pytest.mark.parametrize("bad", [
    "http://drive.google.com/x", "https://evil.example/drive.google.com", "javascript:alert(1)",
    "https://drive.google.com.evil.example/x", "https://user@drive.google.com/x", "drive.google.com/x",
])
def test_only_google_drive_links(app_client, bad):
    assert error_of(apply(app_client, drive_url=bad)).startswith("drive_url")


@pytest.mark.parametrize("photos", [
    [base64.b64encode(b"GIF89a....").decode()],  # not a JPEG
    ["not base64 at all!"],
    [jpeg()] * (work.MAX_WORK_PHOTOS + 1),
    [jpeg(size=work.MAX_WORK_PHOTO_BYTES)],  # too big
])
def test_bad_photos_are_refused_and_nothing_is_kept(app_client, db, photos):
    error = error_of(apply(app_client, work_photos=photos, photo_rights=True))
    assert error.startswith(("work_photos", "each work photo"))
    assert db.work_photos.count_documents({}) == 0 and db.vendor_applications.count_documents({}) == 0


def test_approval_shows_the_work_to_families(app_client, db):
    apply(app_client, drive_url=DRIVE, work_photos=[jpeg()], photo_rights=True)
    [shown] = waiting(app_client)
    app_client.put(f"/api/admin/applications/{shown['id']}/documents/id_proof", headers=HEAD,
                   json={"checked": True})
    approved = app_client.post(f"/api/admin/applications/{shown['id']}/approve", headers=HEAD, json={})
    assert approved.status_code == 201
    vendor = listed(app_client, "Rose Studio")
    assert vendor["drive_url"] == DRIVE and vendor["work_photos"] == shown["work_photos"]
    assert app_client.get(vendor["work_photos"][0]).status_code == 200
    stored = db.work_photos.find_one()
    assert "vendor_id" in stored and "application_id" not in stored


def test_rejection_deletes_the_photos(app_client, db):
    apply(app_client, work_photos=[jpeg()], photo_rights=True)
    [shown] = waiting(app_client)
    app_client.delete(f"/api/admin/applications/{shown['id']}", headers=HEAD)
    assert app_client.get(shown["work_photos"][0]).status_code == 404
    assert db.work_photos.count_documents({}) == 0


def test_old_applications_take_their_photos_with_them(app_client, db):
    apply(app_client, work_photos=[jpeg()], photo_rights=True)
    old = datetime.now(timezone.utc) - timedelta(days=housekeeping.APPLICATION_DAYS + 1)
    db.vendor_applications.update_many({}, {"$set": {"created_at": old}})
    housekeeping.drop_old_applications(db)
    assert db.work_photos.count_documents({}) == 0


def test_unknown_or_badly_named_photos_are_not_found(app_client):
    assert app_client.get("/work/" + "a" * 22 + ".jpg").status_code == 404
    assert app_client.get("/work/../app.py.jpg").status_code == 404


def test_the_admin_adds_and_removes_photos_and_the_drive_link(app_client):
    added = app_client.post("/api/admin/vendors", headers=HEAD, json={
        "name": "Mehendi Art", "category": "mehendi", "city": "Delhi", "price": 9000, "rating": 0})
    vendor_id = added.get_json()["id"]
    base = f"/api/admin/vendors/{vendor_id}"
    assert app_client.patch(base, headers=HEAD, json={"drive_url": DRIVE}).status_code == 200
    reply = app_client.post(f"{base}/work-photos", headers=HEAD, json={"data": jpeg()})
    assert reply.status_code == 201
    [url] = reply.get_json()["work_photos"]
    shown = listed(app_client, "Mehendi Art")
    assert shown["work_photos"] == [url] and shown["drive_url"] == DRIVE
    name = url.removeprefix("/work/").removesuffix(".jpg")
    assert app_client.delete(f"{base}/work-photos/{name}", headers=HEAD).get_json() == {"work_photos": []}
    assert app_client.get(url).status_code == 404
    # Clearing the link
    assert app_client.patch(base, headers=HEAD, json={"drive_url": ""}).status_code == 200
    assert "drive_url" not in listed(app_client, "Mehendi Art")


def test_at_most_six_photos_per_vendor(app_client):
    added = app_client.post("/api/admin/vendors", headers=HEAD, json={
        "name": "Band Baaja", "category": "entertainment", "city": "Delhi", "price": 40000, "rating": 0})
    base = f"/api/admin/vendors/{added.get_json()['id']}/work-photos"
    for _ in range(work.MAX_WORK_PHOTOS):
        assert app_client.post(base, headers=HEAD, json={"data": jpeg()}).status_code == 201
    assert error_of(app_client.post(base, headers=HEAD, json={"data": jpeg()})).startswith("at most")


def test_photo_routes_need_the_admin(app_client):
    assert app_client.post("/api/admin/vendors/" + "0" * 24 + "/work-photos",
                           json={"data": jpeg()}).status_code == 401
