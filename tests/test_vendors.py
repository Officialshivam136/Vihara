"""Categories and vendor directory (build step 6, feature F1)."""

import time

import pytest

VENDORS = [
    # name, category, city, price, rating
    ("Photo Low", "photographer", "Delhi", 30000, 3.9),
    ("Photo High", "photographer", "Delhi", 80000, 4.8),
    ("Photo Noida", "photographer", "Noida", 40000, 4.2),
    ("Food Low", "caterer", "Delhi", 100000, 4.0),
    ("Food High", "caterer", "Delhi", 300000, 4.9),
    ("Trip", "honeymoon", "Delhi", 70000, 4.1),
]


@pytest.fixture
def vendors(db):
    keys = ("name", "category", "city", "price", "rating")
    db.vendors.insert_many([dict(zip(keys, row)) for row in VENDORS])


def names(client, query=""):
    response = client.get(f"/api/vendors{query}")
    assert response.status_code == 200
    return [v["name"] for v in response.get_json()["vendors"]]


def test_categories(client):
    response = client.get("/api/categories")
    assert response.get_json() == {
        "categories": ["photographer", "caterer", "decorator", "venue", "makeup",
                       "entertainment", "invites", "mehendi", "honeymoon"]
    }


def test_lists_all_sorted_by_rating_within_category(client, vendors):
    assert names(client) == [
        "Food High",
        "Food Low",
        "Trip",
        "Photo High",
        "Photo Noida",
        "Photo Low",
    ]


def test_vendor_fields(client, vendors):
    vendor = client.get("/api/vendors?category=honeymoon").get_json()["vendors"][0]
    assert isinstance(vendor.pop("id"), str)
    assert vendor == {
        "name": "Trip",
        "category": "honeymoon",
        "city": "Delhi",
        "serves": ["Delhi"],
        "price": 70000,
        "rating": 4.1,
    }


def test_city_filter_ignores_case(client, vendors):
    assert names(client, "?city=noida") == ["Photo Noida"]


def test_unknown_city_returns_empty_list(client, vendors):
    assert names(client, "?city=Meerut") == []


def test_category_filter(client, vendors):
    assert names(client, "?category=caterer") == ["Food High", "Food Low"]


def test_max_price_filter_includes_the_limit(client, vendors):
    assert names(client, "?max_price=40000") == ["Photo Noida", "Photo Low"]


def test_combined_filters(client, vendors):
    query = "?city=Delhi&category=photographer&max_price=50000"
    assert names(client, query) == ["Photo Low"]


def test_blank_filters_are_ignored(client, vendors):
    assert len(names(client, "?city=&category=&max_price=")) == len(VENDORS)


@pytest.mark.parametrize(
    "query, message",
    [
        ("?category=florist", "category must be one of"),
        ("?max_price=cheap", "max_price must be a whole number"),
        ("?max_price=-5", "max_price must be a whole number"),
        ("?max_price=10.5", "max_price must be a whole number"),
        ("?max_price=99999999999999999999", "max_price must be a whole number"),
    ],
)
def test_invalid_filter_returns_clear_error(client, query, message):
    response = client.get(f"/api/vendors{query}")
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_unknown_route_returns_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.get_json()["error"]


def test_directory_responds_under_300ms_with_500_vendors(client, db):
    inserted = db.vendors.insert_many(
        [
            {
                "name": f"Vendor {i}",
                "category": "caterer",
                "city": "Delhi",
                "price": 1000 + i,
                "rating": 4,
            }
            for i in range(500)
        ]
    )
    db.vendor_blackouts.insert_many(
        [
            {"vendor_id": vendor_id, "blocked_date": "2030-02-10"}
            for vendor_id in inserted.inserted_ids[:100]
        ]
    )
    start = time.perf_counter()
    response = client.get("/api/vendors?city=Delhi&date=2030-02-10")
    elapsed = time.perf_counter() - start
    assert len(response.get_json()["vendors"]) == 400
    assert elapsed < 0.3
