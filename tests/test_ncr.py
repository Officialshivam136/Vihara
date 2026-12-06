"""Delhi NCR cities and Bijnor, the cities a vendor serves, and vendors registering."""

from datetime import datetime, timedelta, timezone

import pytest

import cities
import housekeeping
import otp
from app import create_app
from helpers import in_days

KEY = "admin-key-for-tests-only"
HEAD = {"X-Admin-Key": KEY}
PHONE = "98765 43210"


@pytest.fixture
def app_client(db):
    return create_app(db, admin_key=KEY).test_client()


def application(**changes):
    return {
        "name": "Rose Studio", "category": "photographer", "city": "Noida",
        "serves": ["Delhi", "gurgaon"], "price": 55000, "contact_name": "Asha",
        "phone": PHONE, "email": "asha@example.com", "about": "Candid photos.\nTwo of us.",
        "consent": True,
        **changes,
    }


def apply(client, **changes):
    return client.post("/api/vendor-applications", json=application(**changes))


def waiting(client):
    return client.get("/api/admin/applications", headers=HEAD).get_json()["applications"]


def check_id(client, application_id):
    """The founder has seen their ID proof: needed before approving."""
    path = f"/api/admin/applications/{application_id}/documents/id_proof"
    assert client.put(path, json={"checked": True}, headers=HEAD).status_code == 200


def listed(client, query=""):
    return client.get(f"/api/vendors{query}").get_json()["vendors"]


def error_of(response, code=400):
    assert response.status_code == code, response.get_json()
    return response.get_json()["error"]


# ---------- cities ----------

def test_the_cities_offered_are_delhi_ncr_and_bijnor(app_client):
    reply = app_client.get("/api/cities").get_json()
    assert reply["main"][:3] == ["Delhi", "Gurugram", "Noida"]
    assert "Meerut" in reply["other"] and "Jaipur" not in reply["main"] + reply["other"]
    assert reply["beyond"] == ["Bijnor"]  # not part of the NCR, so listed apart
    assert len(set(reply["main"] + reply["other"] + reply["beyond"])) == len(cities.CITIES)


def test_a_vendor_in_bijnor_is_listed_there(app_client):
    new = {"name": "Ganga Studio", "category": "photographer", "city": "bijnaur",
           "price": 1000, "rating": 4}
    reply = app_client.post("/api/admin/vendors", json=new, headers=HEAD)
    assert reply.status_code == 201 and reply.get_json()["serves"] == ["Bijnor"]
    assert [v["name"] for v in listed(app_client, "?city=Bijnor")] == ["Ganga Studio"]


@pytest.mark.parametrize("typed, expected", [
    ("delhi", "Delhi"), ("New Delhi", "Delhi"), ("Gurgaon", "Gurugram"),
    ("  greater   noida ", "Greater Noida"), ("bijnor", "Bijnor"), ("Mumbai", None), ("", None), (None, None),
])
def test_city_names_are_spelt_one_way(typed, expected):
    assert cities.city_named(typed) == expected


@pytest.mark.parametrize("changes, message", [
    ({"city": "Mumbai"}, "city must be a city in Delhi NCR"),
    ({"serves": ["Delhi", "Pune"]}, "serves can only list cities in Delhi NCR"),
    ({"serves": "Delhi"}, "serves must be a list of cities"),
])
def test_places_outside_the_region_are_refused(app_client, changes, message):
    assert message in error_of(apply(app_client, **changes))


def test_a_vendor_is_found_in_every_city_served(app_client):
    new = {"name": "Travel Films", "category": "photographer", "city": "Delhi",
           "serves": ["Noida"], "price": 1000, "rating": 4}
    assert app_client.post("/api/admin/vendors", json=new, headers=HEAD).status_code == 201
    for city in ("Delhi", "noida"):
        assert [v["name"] for v in listed(app_client, f"?city={city}")] == ["Travel Films"]
    assert listed(app_client, "?city=Gurugram") == []


def test_a_venue_serves_only_where_it_stands(app_client):
    new = {"name": "Garden Hall", "category": "venue", "city": "Gurugram",
           "serves": ["Delhi", "Noida"], "price": 1000, "rating": 4}
    reply = app_client.post("/api/admin/vendors", json=new, headers=HEAD)
    assert reply.get_json()["serves"] == ["Gurugram"]


def test_a_booking_takes_the_city_served(app_client):
    new = {"name": "Travel Films", "category": "photographer", "city": "Delhi",
           "serves": ["Noida"], "price": 1000, "rating": 4}
    vendor = app_client.post("/api/admin/vendors", json=new, headers=HEAD).get_json()
    request = {"customer_name": "Test Family", "customer_phone": PHONE, "city": "noida",
               "event_date": in_days(90), "items": [{"vendor_id": vendor["id"]}], "consent": True}
    reply = app_client.post("/api/bookings", json=request)
    assert reply.status_code == 201 and reply.get_json()["city"] == "Noida"
    request.update(city="Gurugram", event_date=in_days(120))
    assert "does not operate in Gurugram" in error_of(app_client.post("/api/bookings", json=request))


# ---------- registering ----------

def test_an_application_is_not_shown_to_families(app_client):
    reply = apply(app_client)
    assert reply.status_code == 201 and reply.get_json()["received"] is True
    assert listed(app_client) == []
    [one] = waiting(app_client)
    assert one["serves"] == ["Delhi", "Gurugram", "Noida"]
    assert one["about"] == "Candid photos. Two of us."
    assert one["phone"] == PHONE and one["commission_percent"] == 10


def test_approving_lists_the_vendor_without_private_details(app_client):
    apply(app_client)
    [one] = waiting(app_client)
    path = f"/api/admin/applications/{one['id']}/approve"
    check_id(app_client, one["id"])
    reply = app_client.post(path, json={"rating": 4.5}, headers=HEAD)
    assert reply.status_code == 201
    assert reply.get_json()["phone"] == PHONE  # the founder sees it
    [vendor] = listed(app_client, "?city=Gurugram")
    assert vendor["name"] == "Rose Studio" and vendor["rating"] == 4.5
    assert "phone" not in vendor and "contact_name" not in vendor
    assert waiting(app_client) == []
    assert app_client.post(path, json={}, headers=HEAD).status_code == 404


def test_approving_without_a_rating_means_not_rated(app_client):
    apply(app_client)
    check_id(app_client, waiting(app_client)[0]["id"])
    path = f"/api/admin/applications/{waiting(app_client)[0]['id']}/approve"
    assert app_client.post(path, json={}, headers=HEAD).get_json()["rating"] == 0


def test_rejecting_deletes_the_application(app_client, db):
    apply(app_client)
    path = f"/api/admin/applications/{waiting(app_client)[0]['id']}"
    assert app_client.delete(path, headers=HEAD).status_code == 200
    assert db.vendor_applications.count_documents({}) == 0 and listed(app_client) == []
    assert app_client.delete(path, headers=HEAD).status_code == 404


@pytest.mark.parametrize("changes, message", [
    ({"name": ""}, "name is required"),
    ({"contact_name": None}, "contact_name is required"),
    ({"phone": "12345"}, "phone must have 10 to 15 digits"),
    ({"category": "florist"}, "category must be one of"),
    ({"price": 0}, "price must be"),
    ({"price": "55000"}, "price must be"),
    ({"portfolio_url": "javascript:alert(1)"}, "portfolio_url must be"),
    ({"about": "x" * 501}, "about must be at most 500"),
    ({"consent": False}, "consent is required"),
    ({"website": "spam"}, "request could not be accepted"),
])
def test_bad_applications_are_refused(app_client, db, changes, message):
    assert message in error_of(apply(app_client, **changes))
    assert db.vendor_applications.count_documents({}) == 0


def test_an_applicant_cannot_set_their_own_rating_or_hide_flags(app_client, db):
    apply(app_client, rating=5, is_sample=True, hidden=True)
    stored = db.vendor_applications.find_one()
    assert not {"rating", "is_sample", "hidden"} & set(stored)


def test_the_same_business_cannot_apply_or_be_listed_twice(app_client):
    apply(app_client)
    assert "has already applied" in error_of(apply(app_client, name="rose studio"))
    check_id(app_client, waiting(app_client)[0]["id"])
    path = f"/api/admin/applications/{waiting(app_client)[0]['id']}/approve"
    app_client.post(path, json={}, headers=HEAD)
    assert "is already a photographer in Noida" in error_of(apply(app_client))


def test_one_phone_can_only_have_a_few_waiting(app_client, monkeypatch):
    monkeypatch.setattr("app.APPLICATIONS_PER_PHONE", 2)
    assert apply(app_client, name="One").status_code == 201
    assert apply(app_client, name="Two").status_code == 201
    assert "already has 2 applications" in error_of(apply(app_client, name="Three"))


def test_applications_from_one_address_are_limited(app_client, monkeypatch):
    monkeypatch.setattr("app.APPLICATIONS_PER_ADDRESS", 2)
    apply(app_client, name="One")
    apply(app_client, name="Two")
    assert apply(app_client, name="Three").status_code == 429


def test_a_phone_check_covers_vendors_too(db, monkeypatch):
    monkeypatch.setenv("OTP_PROVIDER", "console")
    monkeypatch.setenv("OTP_SECRET", "x" * 40)
    monkeypatch.setattr(otp.ConsoleSender, "new_code", lambda self: "123456", raising=False)
    client = create_app(db, admin_key=KEY).test_client()
    assert "phone_token" in error_of(apply(client))


def test_old_applications_are_deleted(app_client, db):
    apply(app_client)
    old = datetime.now(timezone.utc) - timedelta(days=housekeeping.APPLICATION_DAYS + 1)
    db.vendor_applications.update_many({}, {"$set": {"created_at": old}})
    assert waiting(app_client) == []


def test_the_founder_can_correct_or_remove_contact_details(app_client):
    new = {"name": "Travel Films", "category": "photographer", "city": "Delhi",
           "price": 1000, "rating": 4, "phone": PHONE, "contact_name": "Asha"}
    vendor = app_client.post("/api/admin/vendors", json=new, headers=HEAD).get_json()
    path = f"/api/admin/vendors/{vendor['id']}"
    changed = app_client.patch(path, json={"phone": "", "serves": ["Noida"]}, headers=HEAD).get_json()
    assert "phone" not in changed and changed["contact_name"] == "Asha"
    assert changed["serves"] == ["Delhi", "Noida"]


def test_only_the_founder_sees_a_vendors_phone_on_a_booking(app_client):
    new = {"name": "Travel Films", "category": "photographer", "city": "Delhi",
           "price": 1000, "rating": 4, "phone": PHONE}
    vendor = app_client.post("/api/admin/vendors", json=new, headers=HEAD).get_json()
    assert "phone" not in vendor
    request = {"customer_name": "Test Family", "customer_phone": "00000 00000", "city": "Delhi",
               "event_date": in_days(90), "items": [{"vendor_id": vendor["id"]}], "consent": True}
    booked = app_client.post("/api/bookings", json=request).get_json()
    assert "vendor_phone" not in booked["items"][0]
    [seen] = app_client.get("/api/admin/bookings", headers=HEAD).get_json()["bookings"]
    assert seen["items"][0]["vendor_phone"] == PHONE


# ---------- the email asked of vendors ----------

@pytest.mark.parametrize("email, message", [
    (None, "email is required"),
    ("", "email is required"),
    ("asha", "email must be an email address"),
    ("asha@example.com, other@example.com", "email must be an email address"),
])
def test_registering_needs_an_email_address(app_client, db, email, message):
    assert message in error_of(apply(app_client, email=email))
    assert db.vendor_applications.count_documents({}) == 0


def test_the_vendors_email_is_only_for_the_founder(app_client):
    assert apply(app_client).status_code == 201
    (application_,) = waiting(app_client)
    assert application_["email"] == "asha@example.com"

    check_id(app_client, application_["id"])
    approved = app_client.post(f"/api/admin/applications/{application_['id']}/approve",
                               json={}, headers=HEAD)

    assert approved.get_json()["email"] == "asha@example.com"
    assert "asha@example.com" not in app_client.get("/api/vendors").get_data(as_text=True)


def test_the_founder_can_add_change_and_remove_a_vendors_email(app_client):
    vendor = app_client.post("/api/admin/vendors", headers=HEAD, json={
        "name": "Lotus Decor", "category": "decorator", "city": "Delhi", "price": 40000,
        "rating": 4,
    }).get_json()
    assert "email" not in vendor  # not asked of vendors the founder adds
    url = f"/api/admin/vendors/{vendor['id']}"

    changed = app_client.patch(url, headers=HEAD, json={"email": "lotus@example.com"})
    assert changed.get_json()["email"] == "lotus@example.com"
    assert "email must be" in error_of(
        app_client.patch(url, headers=HEAD, json={"email": "lotus"}))
    assert "email" not in app_client.patch(url, headers=HEAD, json={"email": ""}).get_json()


def test_the_notice_says_a_vendors_email_is_collected(app_client):
    page = " ".join(app_client.get("/privacy").get_data(as_text=True).split())
    assert "your phone number and your email address" in page
