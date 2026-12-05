"""HTTPS, security headers and hostile input (build step 27)."""

import logging

import pytest
from bson import ObjectId

import app as application
from app import create_app
from helpers import in_days

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
REMOTE = {"environ_overrides": {"REMOTE_ADDR": "203.0.113.7"}}
HTTPS = {**REMOTE, "base_url": "https://example.test"}


def make_client(db):
    return create_app(db, admin_key=KEY).test_client()


@pytest.fixture
def admin(db):
    return make_client(db)


def booking_body(vendor_id, **changes):
    body = {
        "customer_name": "Test Family",
        "customer_phone": "0000000000",
        "city": "Delhi",
        "event_date": in_days(50),
        "consent": True,
        "items": [{"vendor_id": vendor_id}],
    }
    return {**body, **changes}


@pytest.fixture
def vendor_id(db):
    result = db.vendors.insert_one(
        {"name": "Photo", "category": "photographer", "city": "Delhi",
         "price": 100, "rating": 4}
    )
    return str(result.inserted_id)


# --- headers ---


@pytest.mark.parametrize(
    "path",
    ["/", "/admin", "/static/app.js", "/api/vendors", "/api/nope",
     "/api/admin/bookings"],
)
def test_security_headers_on_every_response(admin, path):
    response = admin.get(path)
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe" not in csp
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "camera=()" in response.headers["Permissions-Policy"]
    assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "Access-Control-Allow-Origin" not in response.headers
    response.close()


def test_api_responses_are_not_cached(admin):
    assert admin.get("/api/admin/bookings", headers=AUTH).headers[
        "Cache-Control"
    ] == "no-store"


def test_hsts_only_over_https(admin):
    assert "Strict-Transport-Security" not in admin.get("/api/vendors").headers
    response = admin.get("/api/vendors", **HTTPS)
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"


# --- HTTPS ---


@pytest.mark.parametrize("path", ["/", "/admin", "/static/app.js?v=1"])
def test_remote_http_page_is_redirected_to_https(admin, path):
    response = admin.get(path, **REMOTE)
    assert response.status_code == 308
    assert response.headers["Location"] == f"https://localhost{path}"


def test_remote_http_booking_is_refused_and_not_saved(admin, db, vendor_id):
    response = admin.post("/api/bookings", json=booking_body(vendor_id), **REMOTE)
    assert response.status_code == 400
    assert response.get_json() == {"error": "this request must use HTTPS"}
    assert db.bookings.count_documents({}) == 0


def test_remote_http_admin_is_refused_even_with_the_key(admin):
    response = admin.get("/api/admin/bookings", headers=AUTH, **REMOTE)
    assert response.get_json() == {"error": "this request must use HTTPS"}


def test_remote_https_works(admin, vendor_id):
    assert admin.get("/", **HTTPS).status_code == 200
    response = admin.post("/api/bookings", json=booking_body(vendor_id), **HTTPS)
    assert response.status_code == 201


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Forwarded-Proto"])
def test_untrusted_proxy_headers_do_not_count(admin, header):
    # From this computer but relayed by a proxy we were not told about.
    response = admin.get("/api/vendors", headers={header: "https"})
    assert response.status_code == 400
    # From outside, claiming to be HTTPS does not make it so.
    response = admin.get("/api/vendors", headers={header: "https"}, **REMOTE)
    assert response.status_code == 400


def test_trusted_proxy_reports_the_scheme(db, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY", "1")
    monkeypatch.setenv("ALLOWED_HOSTS", "localhost")
    client = make_client(db)

    def through_proxy(path, proto):
        headers = {"X-Forwarded-Proto": proto, "X-Forwarded-For": "203.0.113.7"}
        return client.get(path, headers=headers)

    secure = through_proxy("/api/vendors", "https")
    assert secure.status_code == 200
    assert "Strict-Transport-Security" in secure.headers
    assert through_proxy("/api/vendors", "http").status_code == 400
    assert through_proxy("/", "http").status_code == 308
    # Behind a proxy there is no exception for local addresses.
    assert client.get("/api/vendors").status_code == 400


@pytest.mark.parametrize("value", ["yes", "true", "2"])
def test_unclear_trust_proxy_stops_the_app(db, monkeypatch, value):
    monkeypatch.setenv("TRUST_PROXY", value)
    with pytest.raises(ValueError, match="TRUST_PROXY"):
        make_client(db)


def test_allowed_hosts(db, monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "example.test, www.example.test")
    client = make_client(db)
    assert client.get("/api/vendors", **HTTPS).status_code == 200
    for path in ("/", "/api/vendors"):
        for options in (REMOTE, {**REMOTE, "base_url": "https://evil.test"}):
            response = client.get(path, **{"base_url": "http://evil.test", **options})
            assert response.status_code == 400
            assert "Location" not in response.headers


# --- admin key strength ---


def test_short_admin_key_stops_the_app(db):
    with pytest.raises(ValueError, match="at least 16 characters"):
        create_app(db, admin_key="short")


# --- errors do not leak ---


def test_unexpected_error_leaks_nothing(admin, db, monkeypatch, caplog):
    # Joined at run time, like real input: it appears in no line of source.
    phone = "".join(["98765", "43210"])

    def explode(*args, **kwargs):
        raise RuntimeError(f"internal detail {phone}")

    monkeypatch.setattr(application, "build_booking", explode)
    with caplog.at_level(logging.ERROR):
        response = admin.post("/api/bookings", json={})
    assert response.status_code == 500
    assert response.get_json() == {"error": "something went wrong on our side"}
    assert "RuntimeError" in caplog.text
    assert phone not in caplog.text
    assert "internal detail {" in caplog.text  # the code line is logged


def test_phone_numbers_are_not_logged(admin, vendor_id, caplog):
    with caplog.at_level(logging.DEBUG, logger="app"):
        admin.post("/api/bookings", json=booking_body(vendor_id))
        admin.post("/api/bookings", json=booking_body(vendor_id))
    assert "0000000000" not in caplog.text


# --- hostile input ---


def test_oversized_request_is_refused(admin):
    response = admin.post("/api/bookings", json={"customer_name": "a" * 70000})
    assert response.status_code == 413
    assert response.get_json()["error"]


@pytest.mark.parametrize("body", ["[" * 30000, '{"a":' * 10000, "{", "\x00"])
def test_broken_or_deeply_nested_json(admin, body):
    response = admin.post(
        "/api/bookings", data=body, content_type="application/json"
    )
    assert response.status_code == 400


@pytest.mark.parametrize("content_type", ["text/plain", "multipart/form-data"])
def test_only_json_is_accepted(admin, db, vendor_id, content_type):
    # Another website cannot send application/json without permission.
    response = admin.post("/api/bookings", data="{}", content_type=content_type)
    assert response.status_code == 400


@pytest.mark.parametrize("field", ["customer_name", "city"])
def test_half_characters_are_refused_in_bookings(admin, vendor_id, field):
    body = booking_body(vendor_id, **{field: "ab\ud800"})
    response = admin.post("/api/bookings", json=body)
    assert response.status_code == 400
    assert "cannot be saved" in response.get_json()["error"]


@pytest.mark.parametrize("field", ["name", "city", "portfolio_url"])
def test_half_characters_are_refused_for_vendors(admin, field):
    body = {"name": "V", "category": "caterer", "city": "Delhi", "price": 1,
            "rating": 1, field: "https://x.test/\ud800"}
    response = admin.post("/api/admin/vendors", json=body, headers=AUTH)
    assert response.status_code == 400
    assert "cannot be saved" in response.get_json()["error"]


HOSTILE = [None, True, 0, -1, 1e308, "", "x" * 5000, "\u0000", "$where", [],
           [None], [[]], {}, {"$ne": None}, {"$gt": ""}]


@pytest.mark.parametrize("value", HOSTILE, ids=repr)
def test_wrong_values_never_crash_or_match(admin, db, vendor_id, value):
    """Every field of every request, including MongoDB operator objects."""
    booking_id = admin.post(
        "/api/bookings", json=booking_body(vendor_id)
    ).get_json()["id"]
    requests = []
    for field in booking_body(vendor_id):
        body = booking_body(vendor_id, event_date=in_days(60))
        requests.append(("/api/bookings", {**body, field: value}))
    for field in ("vendor_id", "service_date"):
        item = {"vendor_id": vendor_id, field: value}
        body = booking_body(vendor_id, event_date=in_days(70), items=[item])
        requests.append(("/api/bookings", body))
    vendor = {"name": "V", "category": "caterer", "city": "Delhi", "price": 1,
              "rating": 1}
    for field in [*vendor, "portfolio_url"]:
        requests.append(("/api/admin/vendors", {**vendor, "name": field, field: value}))
    requests.append((f"/api/admin/bookings/{booking_id}/status", {"status": value}))
    requests.append((f"/api/admin/vendors/{vendor_id}/blackouts", {"dates": value}))

    for path, body in requests:
        response = admin.post(path, json=body, headers=AUTH)
        assert response.status_code < 500, (path, body, response.get_json())
    assert db.bookings.find_one({"_id": booking_id})["status"] == "pending"


@pytest.mark.parametrize(
    "path",
    [
        "/api/vendors?city[$ne]=x&category=photographer",
        "/api/vendors?city=%24ne",
        "/api/vendors?max_price[$gt]=0",
        "/api/vendors?date=%00",
        "/api/vendors?city=%ED%A0%80",
        "/api/bookings/%24ne",
        f"/api/bookings/{ObjectId()}",
        "/static/..%2fapp.py",
        "/static/%2e%2e/db.py",
    ],
)
def test_hostile_urls(admin, path):
    response = admin.get(path)
    assert response.status_code in (200, 400, 404)
    assert b"import " not in response.data  # no source files
    response.close()
