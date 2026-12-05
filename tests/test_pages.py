"""The customer page and its files are served (build step 18)."""

import re
from pathlib import Path

import pytest


def test_home_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert b"/static/app.js" in response.data
    response.close()


def test_admin_page_holds_no_data(client, db):
    db.vendors.insert_one(
        {"name": "Hidden", "category": "caterer", "city": "Delhi",
         "price": 1, "rating": 1}
    )
    response = client.get("/admin")
    assert response.status_code == 200
    assert b"/static/admin.js" in response.data
    assert b"Hidden" not in response.data
    response.close()


def test_checkout_asks_for_consent_and_links_the_notice(client):
    response = client.get("/")
    assert b'id="consent"' in response.data
    assert b'href="/privacy"' in response.data
    response.close()


def test_every_photo_used_is_there_and_credited(client):
    folder = Path(__file__).parent.parent / "static"
    pages = [(folder / name).read_text(encoding="utf-8")
             for name in ("index.html", "app.js", "packages.js", "ideas.js", "admin.js", "site.css")]
    named = set(re.findall(r"photos/([a-z0-9-]+)\.jpg", "".join(pages)))
    named |= set(re.findall(r'picture: "([a-z-]+)"', "".join(pages)))
    for lists in re.findall(r"photos: \[([^\]]*)\]", "".join(pages)):
        named |= set(re.findall(r'"([a-z0-9-]+)"', lists))
    for name in named:
        assert (folder / "photos" / f"{name}.jpg").is_file(), name

    response = client.get("/credits")
    assert response.status_code == 200
    credits = response.get_data(as_text=True)
    assert credits.count("commons.wikimedia.org/wiki/") == credits.count("<li>") == 37
    response.close()


def test_customer_page_does_not_link_to_admin(client):
    response = client.get("/")
    assert b"admin" not in response.data.lower()
    response.close()


@pytest.mark.parametrize("name", ["common.js", "app.js", "admin.js", "admin-charts.js", "style.css", "site.css",
                                  "packages.js", "join.js", "header.css", "art/logo.svg", "art/logo-light.svg",
                                  "art/logo-mark.svg", "hero.js", "hero.css", "footer.css", "ideas.js",
                                  "photos/hero.jpg", "credits.html"])
def test_static_files(client, name):
    response = client.get(f"/static/{name}")
    assert response.status_code == 200
    assert response.data
    response.close()
