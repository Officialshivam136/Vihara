"""Health check, terms page, SEO city pages, sitemap/robots, redirects, and extras."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "db": True}


def test_terms_page_and_og_tags(client):
    response = client.get("/terms")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Terms and cancellation policy" in body
    assert 'property="og:title"' in body
    assert 'property="og:image"' in body


@pytest.mark.parametrize(
    "slug, city",
    [
        ("delhi-wedding-vendors", "Delhi"),
        ("noida-wedding-vendors", "Noida"),
        ("gurugram-wedding-vendors", "Gurugram"),
        ("ghaziabad-wedding-vendors", "Ghaziabad"),
        ("faridabad-wedding-vendors", "Faridabad"),
        ("bijnor-wedding-vendors", "Bijnor"),
    ],
)
def test_city_seo_pages_show_only_public_visible_vendors(client, db, slug, city):
    db.vendors.insert_many([
        {"name": f"Public {city} Photo", "category": "photographer", "city": city,
         "price": 400000, "rating": 4.8, "phone": "+919999999999", "email": "secret@example.com"},
        {"name": f"Hidden {city} Photo", "category": "photographer", "city": city,
         "price": 40000, "rating": 4.5, "hidden": True},
    ])
    response = client.get(f"/{slug}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert f"Wedding vendors in {city}" in body
    assert f"Public {city} Photo" in body
    assert "₹4,00,000" in body
    assert f"Hidden {city} Photo" not in body
    assert "9999999999" not in body
    assert "secret@example.com" not in body
    assert 'property="og:image"' in body


def test_robots_sitemap_and_favicon(client):
    fav = client.get("/favicon.ico")
    assert fav.status_code == 200
    assert fav.mimetype == "image/png"
    fav.close()

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Disallow: /admin" in robots.get_data(as_text=True)

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    xml = sitemap.get_data(as_text=True)
    assert "/terms" in xml
    assert "/delhi-wedding-vendors" in xml
    assert "/bijnor-wedding-vendors" in xml


@pytest.mark.parametrize(
    "path, target",
    [
        ("/services", "/app#/services"),
        ("/services/photographer", "/app#/services/photographer"),
        ("/vendors", "/app#/services"),
        ("/packages", "/app#packages"),
        ("/package/intimate", "/app#/package/intimate"),
        ("/bundle", "/app#/bundle"),
        ("/join", "/app#/join"),
        ("/my-booking", "/app#/my-booking"),
        ("/tips", "/app#/tips"),
    ],
)
def test_friendly_redirects(client, path, target):
    response = client.get(path)
    assert response.status_code == 302
    assert response.headers["Location"].endswith(target)


def test_invalid_redirect_slug_is_404(client):
    assert client.get("/services/Bad!Slug").status_code == 404
    assert client.get("/package/Bad!Slug").status_code == 404


def test_extras_and_ci_files_present(client):
    for name in ("extras.js", "extras.css", "spatial.js", "spatial.css"):
        resp = client.get(f"/static/{name}")
        assert resp.status_code == 200
        assert resp.data
        resp.close()
    ci = ROOT / ".github" / "workflows" / "tests.yml"
    assert ci.is_file()
    assert "pytest" in ci.read_text(encoding="utf-8")
