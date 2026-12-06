"""Admin routes (build steps 14 to 17, features F7 and F8)."""

import re

import pytest
from bson import ObjectId

import app as application
import team
from app import create_app
from helpers import booking, in_days, item

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
DAY = in_days(100)
OTHER_DAY = in_days(107)


@pytest.fixture
def admin(db):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(admin, **changes):
    body = {
        "name": "Photo",
        "category": "photographer",
        "city": "Delhi",
        "price": 60000,
        "rating": 4.5,
    }
    return admin.post("/api/admin/vendors", json={**body, **changes}, headers=AUTH)


@pytest.fixture
def photo(admin):
    return add_vendor(admin).get_json()["id"]


@pytest.fixture
def trip(admin):
    response = add_vendor(admin, name="Trip", category="honeymoon", price=75000)
    return response.get_json()["id"]


def book(client, *items, event_date=DAY):
    return client.post(
        "/api/bookings",
        json={
            "customer_name": "Test Family",
            "customer_phone": "0000000000",
            "city": "Delhi",
            "event_date": event_date,
            "consent": True,
            "items": [
                i if isinstance(i, dict) else {"vendor_id": i} for i in items
            ],
        },
    )


def set_status(admin, booking_id, status):
    return admin.post(
        f"/api/admin/bookings/{booking_id}/status",
        json={"status": status},
        headers=AUTH,
    )


def block(admin, vendor_id, *dates):
    return admin.post(
        f"/api/admin/vendors/{vendor_id}/blackouts",
        json={"dates": list(dates)},
        headers=AUTH,
    )


def listing(admin, query=""):
    response = admin.get(f"/api/admin/bookings{query}", headers=AUTH)
    assert response.status_code == 200
    return response.get_json()


def free(client, day):
    response = client.get(f"/api/vendors?date={day}")
    return {v["name"] for v in response.get_json()["vendors"]}


def error_of(response, code=400):
    assert response.status_code == code, response.get_json()
    return response.get_json()["error"]


# --- step 14: admin key ---


def admin_routes(flask_app):
    """Every registered /api/admin route, with its placeholders filled in."""
    for rule in flask_app.url_map.iter_rules():
        if rule.rule.startswith("/api/admin"):
            path = re.sub(r"<[^>]+>", "x", rule.rule)
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                yield method, path


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": "wrong"}])
def test_every_admin_route_needs_the_key(db, headers, monkeypatch):
    # one wrong try per route: more routes than the lockout allows
    monkeypatch.setattr("app.WRONG_KEY_LIMIT", 100)
    flask_app = create_app(db, admin_key=KEY)
    routes = list(admin_routes(flask_app))
    # Each is listed with the least role that may use it; none is forgotten.
    listed = {(method, rule.rule) for rule in flask_app.url_map.iter_rules()
              for method in rule.methods - {"HEAD", "OPTIONS"}
              if rule.rule.startswith("/api/admin")}
    assert listed == set(team.ROUTES)
    for method, path in routes:
        response = flask_app.test_client().open(
            path, method=method, headers=headers, json={}
        )
        assert error_of(response, 401) == "admin key is missing or wrong"


def test_key_in_the_url_is_not_accepted(admin):
    error_of(admin.get(f"/api/admin/bookings?key={KEY}"), 401)


def test_unknown_admin_path_also_needs_the_key(admin):
    error_of(admin.get("/api/admin/nothing"), 401)
    error_of(admin.get("/api/admin/nothing", headers=AUTH), 404)


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Key": ""}, AUTH])
def test_without_a_configured_key_nobody_gets_in(db, headers):
    client = create_app(db).test_client()
    error_of(client.get("/api/admin/bookings", headers=headers), 401)


def test_key_is_read_from_the_environment(db, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "from-env-0123456789")
    client = create_app(db).test_client()
    headers = {"X-Admin-Key": "from-env-0123456789"}
    assert client.get("/api/admin/bookings", headers=headers).status_code == 200


def test_rejected_request_changes_nothing(admin, db):
    admin.post("/api/admin/vendors", json={"name": "x"})
    assert db.vendors.count_documents({}) == 0


# --- step 15: list and status change ---


def test_list_shows_details_newest_first_and_filters_by_status(admin, photo):
    first = book(admin, photo).get_json()["id"]
    second = book(admin, photo, event_date=OTHER_DAY).get_json()["id"]
    set_status(admin, first, "confirmed")

    bookings = listing(admin)["bookings"]
    assert [b["id"] for b in bookings] == [second, first]
    assert bookings[0]["customer_phone"] == "0000000000"
    assert bookings[0]["commission"] == 6000
    assert bookings[0]["created_at"]
    assert bookings[0]["items"][0]["vendor_name"] == "Photo"

    assert [b["id"] for b in listing(admin, "?status=confirmed")["bookings"]] == [first]
    assert listing(admin, "?status=cancelled")["bookings"] == []
    assert len(listing(admin, "?status=")["bookings"]) == 2


def test_invalid_status_filter(admin):
    response = admin.get("/api/admin/bookings?status=done", headers=AUTH)
    assert "status must be one of" in error_of(response)


@pytest.mark.parametrize("status", ["pending", "confirmed", "completed"])
def test_active_statuses_keep_the_date_taken(admin, photo, status):
    booking_id = book(admin, photo).get_json()["id"]
    assert set_status(admin, booking_id, status).get_json()["status"] == status
    assert "Photo" not in free(admin, DAY)


def test_cancelling_frees_the_dates_at_once(admin, photo, trip):
    items = [photo, {"vendor_id": trip, "service_date": OTHER_DAY}]
    booking_id = book(admin, *items).get_json()["id"]
    response = set_status(admin, booking_id, "cancelled")
    assert response.get_json()["status"] == "cancelled"
    assert "Photo" in free(admin, DAY)
    assert "Trip" in free(admin, OTHER_DAY)
    assert book(admin, photo).status_code == 201


def test_cancelled_booking_can_be_reopened_if_still_free(admin, photo):
    booking_id = book(admin, photo).get_json()["id"]
    set_status(admin, booking_id, "cancelled")
    assert set_status(admin, booking_id, "confirmed").status_code == 200
    assert "Photo" not in free(admin, DAY)


@pytest.mark.parametrize("taken_by", ["booking", "blackout"])
def test_cannot_reopen_when_the_date_has_been_taken(admin, db, photo, taken_by):
    booking_id = book(admin, photo).get_json()["id"]
    set_status(admin, booking_id, "cancelled")
    if taken_by == "booking":
        assert book(admin, photo).status_code == 201
    else:
        assert block(admin, photo, DAY).status_code == 200

    error = error_of(set_status(admin, booking_id, "pending"))
    assert error == f"cannot reopen: Photo is no longer available on {DAY}"
    assert db.bookings.find_one({"_id": booking_id})["status"] == "cancelled"


@pytest.mark.parametrize("taken_by", ["booking", "blackout"])
def test_reopen_is_still_refused_if_the_first_check_misses(
    admin, db, photo, taken_by, monkeypatch
):
    booking_id = book(admin, photo).get_json()["id"]
    set_status(admin, booking_id, "cancelled")
    if taken_by == "booking":
        book(admin, photo)
    else:
        block(admin, photo, DAY)
    # As if the date was taken just after the availability check.
    monkeypatch.setattr(application, "unavailable_vendor_ids", lambda db, day: set())

    assert "cannot reopen" in error_of(set_status(admin, booking_id, "pending"))
    stored = db.bookings.find_one({"_id": booking_id})
    assert (stored["status"], stored["active"]) == ("cancelled", False)


@pytest.mark.parametrize("status", [None, "", "done", 5])
def test_invalid_new_status(admin, photo, status):
    booking_id = book(admin, photo).get_json()["id"]
    assert "status must be one of" in error_of(set_status(admin, booking_id, status))


def test_status_change_on_unknown_booking_is_404(admin):
    assert error_of(set_status(admin, "nope", "confirmed"), 404)


# --- step 16: add vendors and block dates ---


def test_new_vendor_appears_in_the_directory(admin):
    response = add_vendor(admin, name="New Decor", category="decorator")
    assert response.status_code == 201
    vendors = admin.get("/api/vendors?category=decorator").get_json()["vendors"]
    assert vendors == [response.get_json()]


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("name", "", "name is required"),
        ("category", "florist", "category must be one of"),
        ("city", None, "city is required"),
        ("price", 0, "price must be"),
        ("price", -5, "price must be"),
        ("price", 99.5, "price must be"),
        ("price", "5000", "price must be"),
        ("price", True, "price must be"),
        ("rating", 5.1, "rating must be"),
        ("rating", -1, "rating must be"),
        ("rating", "4", "rating must be"),
        ("rating", float("nan"), "rating must be"),
    ],
)
def test_invalid_vendor(admin, db, field, value, message):
    assert message in error_of(add_vendor(admin, **{field: value}))
    assert db.vendors.count_documents({}) == 0


def test_portfolio_link_is_saved_and_listed(admin):
    link = "https://example.com/work?page=2"
    response = add_vendor(admin, portfolio_url=f"  {link} ")
    assert response.get_json()["portfolio_url"] == link
    assert admin.get("/api/vendors").get_json()["vendors"][0]["portfolio_url"] == link


@pytest.mark.parametrize("link", [None, ""])
def test_portfolio_link_is_optional(admin, link):
    response = add_vendor(admin, portfolio_url=link)
    assert response.status_code == 201
    assert "portfolio_url" not in response.get_json()


@pytest.mark.parametrize(
    "link",
    [
        "javascript:alert(1)",
        "data:text/html,hi",
        "example.com",
        "https://",
        "https://a b.com",
        "https://example.com/" + "a" * 500,
        5,
    ],
)
def test_unsafe_or_malformed_portfolio_link(admin, db, link):
    error = error_of(add_vendor(admin, portfolio_url=link))
    assert "portfolio_url must be a web address" in error
    assert db.vendors.count_documents({}) == 0


def test_duplicate_vendor(admin, photo):
    error = error_of(add_vendor(admin, name="photo", city="delhi"))
    assert "already a photographer" in error


def test_blackout_removes_vendor_for_that_date_only(admin, photo):
    response = block(admin, photo, OTHER_DAY, DAY, DAY)
    assert response.get_json() == {
        "vendor_id": photo,
        "blocked_dates": [DAY, OTHER_DAY],
    }
    assert "Photo" not in free(admin, DAY)
    assert "Photo" in free(admin, in_days(101))
    assert "not available" in error_of(book(admin, photo))


def test_blocking_the_same_date_again_is_harmless(admin, db, photo):
    block(admin, photo, DAY)
    assert block(admin, photo, DAY).status_code == 200
    assert db.vendor_blackouts.count_documents({}) == 1


def test_booked_date_cannot_be_blocked(admin, db, photo):
    booking_id = book(admin, photo).get_json()["id"]
    error = error_of(block(admin, photo, OTHER_DAY, DAY))
    assert error == (
        f"Photo is already booked on {DAY} "
        f"(booking ID {booking_id}). Cancel that booking first."
    )
    assert db.vendor_blackouts.count_documents({}) == 0  # not even OTHER_DAY


def test_honeymoon_booking_protects_its_service_date_only(admin, trip):
    book(admin, {"vendor_id": trip, "service_date": OTHER_DAY})
    assert block(admin, trip, DAY).status_code == 200
    assert f"booked on {OTHER_DAY}" in error_of(block(admin, trip, OTHER_DAY))


def test_date_can_be_blocked_after_cancellation(admin, photo):
    booking_id = book(admin, photo).get_json()["id"]
    set_status(admin, booking_id, "cancelled")
    assert block(admin, photo, DAY).status_code == 200


def test_booking_and_blackout_at_the_same_moment_do_not_both_win(
    admin, db, photo, monkeypatch
):
    block(admin, photo, DAY)
    # As if the booking checked availability just before the date was blocked.
    monkeypatch.setattr(application, "unavailable_vendor_ids", lambda db, day: set())
    assert "not available" in error_of(book(admin, photo))
    assert db.bookings.count_documents({}) == 0


def test_blackout_is_undone_if_a_booking_arrives_while_saving(
    admin, db, photo, monkeypatch
):
    block(admin, photo, OTHER_DAY)  # blocked earlier: must survive the undo
    real_update = type(db.vendor_blackouts).update_one

    def update_then_book(collection, *args, **kwargs):
        result = real_update(collection, *args, **kwargs)
        if collection.name == "vendor_blackouts" and not db.bookings.find_one({}):
            items = [item(ObjectId(photo), DAY)]
            db.bookings.insert_one(booking("late", ObjectId(photo), items=items))
        return result

    monkeypatch.setattr(type(db.vendor_blackouts), "update_one", update_then_book)
    error = error_of(block(admin, photo, DAY, OTHER_DAY))
    assert "booking ID late" in error
    assert db.vendor_blackouts.distinct("blocked_date") == [OTHER_DAY]


@pytest.mark.parametrize(
    "dates, message",
    [
        (None, "at least one date"),
        ([], "at least one date"),
        (DAY, "at least one date"),
        (["soon"], "dates must be a valid date"),
        ([in_days(-1)], "dates cannot be in the past"),
        ([DAY] * 367, "at most 366"),
    ],
)
def test_invalid_blackout_dates(admin, db, photo, dates, message):
    response = admin.post(
        f"/api/admin/vendors/{photo}/blackouts", json={"dates": dates}, headers=AUTH
    )
    assert message in error_of(response)
    assert db.vendor_blackouts.count_documents({}) == 0


@pytest.mark.parametrize("vendor_id", ["nope", str(ObjectId())])
def test_blackout_for_unknown_vendor_is_404(admin, vendor_id):
    assert error_of(block(admin, vendor_id, DAY), 404) == "vendor not found"


def blocked(admin, vendor_id):
    response = admin.get(f"/api/admin/vendors/{vendor_id}/blackouts", headers=AUTH)
    assert response.status_code == 200
    return response.get_json()["blocked_dates"]


def unblock(admin, vendor_id, day):
    path = f"/api/admin/vendors/{vendor_id}/blackouts/{day}"
    return admin.delete(path, headers=AUTH)


def test_blocked_dates_are_listed_from_today(admin, db, photo):
    db.vendor_blackouts.insert_one(
        {"vendor_id": ObjectId(photo), "blocked_date": in_days(-1)}
    )
    block(admin, photo, OTHER_DAY, DAY)
    assert blocked(admin, photo) == [DAY, OTHER_DAY]


def test_unblocking_frees_that_date_only(admin, photo):
    block(admin, photo, DAY, OTHER_DAY)
    response = unblock(admin, photo, DAY)
    assert response.get_json()["blocked_dates"] == [OTHER_DAY]
    assert "Photo" in free(admin, DAY)
    assert "Photo" not in free(admin, OTHER_DAY)
    assert book(admin, photo).status_code == 201


def test_unblocking_does_not_touch_other_vendors(admin, photo, trip):
    block(admin, photo, DAY)
    block(admin, trip, DAY)
    unblock(admin, photo, DAY)
    assert blocked(admin, trip) == [DAY]


def test_unblocking_a_date_that_is_not_blocked_is_404(admin, photo):
    assert "has not blocked" in error_of(unblock(admin, photo, DAY), 404)


def test_unblock_needs_a_real_date_and_vendor(admin, photo):
    assert "date must be a valid date" in error_of(unblock(admin, photo, "soon"))
    error_of(unblock(admin, str(ObjectId()), DAY), 404)
    error_of(admin.get("/api/admin/vendors/nope/blackouts", headers=AUTH), 404)


# --- step 17: monthly commission ---


def test_commission_by_month_matches_hand_calculation(admin, db):
    rows = [
        # id, wedding date, status, total, commission
        ("a", "2030-01-05", "confirmed", 100000, 10000),
        ("b", "2030-01-31", "completed", 50000, 5000),
        ("c", "2030-01-10", "pending", 70000, 7000),
        ("d", "2030-02-01", "cancelled", 90000, 9000),
        ("e", "2030-02-14", "completed", 25, 3),
        ("f", "2030-03-01", "pending", 40000, 4000),
    ]
    for booking_id, day, status, total, commission in rows:
        vendor_id = ObjectId()
        db.vendors.insert_one(
            {
                "_id": vendor_id,
                "name": booking_id,
                "category": "caterer",
                "city": "Delhi",
                "price": total,
                "rating": 4,
            }
        )
        db.bookings.insert_one(
            booking(
                booking_id,
                vendor_id,
                status,
                event_date=day,
                total=total,
                commission=commission,
                items=[item(vendor_id, day)],
            )
        )

    expected = [
        {"month": "2030-01", "bookings": 2, "total": 150000, "commission": 15000},
        {"month": "2030-02", "bookings": 1, "total": 25, "commission": 3},
    ]
    assert listing(admin)["commission_by_month"] == expected
    # the status filter changes the list, not the summary
    assert listing(admin, "?status=pending")["commission_by_month"] == expected


def test_commission_follows_status_changes(admin, photo):
    booking_id = book(admin, photo).get_json()["id"]
    assert listing(admin)["commission_by_month"] == []
    for status, expected in [
        ("confirmed", [6000]),
        ("completed", [6000]),
        ("cancelled", []),
    ]:
        set_status(admin, booking_id, status)
        summary = listing(admin)["commission_by_month"]
        assert [row["commission"] for row in summary] == expected
