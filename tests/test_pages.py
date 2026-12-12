"""The customer page and its files are served (build step 18)."""

import re
from pathlib import Path

import pytest

import content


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
    for name in named | set(content.PICTURES):
        assert (folder / "photos" / f"{name}.jpg").is_file(), name

    response = client.get("/credits")
    assert response.status_code == 200
    credits = response.get_data(as_text=True)
    assert credits.count("commons.wikimedia.org/wiki/") == credits.count("<li>") == 37
    response.close()


def test_customer_page_links_to_admin_sign_in_only(client):
    # The owner asked for an "Admin login" link (2026-12-06). It must only lead
    # to the sign-in page: no admin data or keys on the family page.
    response = client.get("/")
    page = response.data.decode().lower()
    response.close()
    assert set(re.findall(r'href="(/admin[^"]*)"', page)) == {"/admin"}
    assert "admin_key" not in page and "/api/admin" not in page


@pytest.mark.parametrize("name", ["common.js", "app.js", "admin.js", "admin-charts.js", "style.css", "site.css",
                                  "packages.js", "join.js", "header.css", "art/logo.svg", "art/logo-light.svg",
                                  "art/logo-mark.svg", "art/logo-paper.svg", "motion.js", "mode.js", "fonts/poppins-latin-700.woff2", "fonts/playfair-display-latin.woff2", "fonts/playfair-display-latin-ext.woff2", "fonts/poppins-latin-400.woff2", "fonts/poppins-latin-500.woff2", "art/icon-moon.svg", "art/icon-sun.svg", "art/icon-lock.svg", "hero.js", "hero.css", "footer.css", "ideas.js",
                                  "photos/hero.jpg", "credits.html",
                                  "admin-money.js", "admin-money.css",
                                  "admin-share.js", "art/icon-settings.svg",
                                  "admin-office.js", "admin-site.js", "admin-more.css",
                                  "admin-requests.js", "admin-desk.js", "admin-calendar.js", "admin-team.js", "admin-offers.js", "admin-payouts.js", "admin-enquiries.js", "admin-extra.js", "admin-shell.js", "admin.css", "contact.js", "quote.js", "contact.html", "quote.html", "tips.js", "art/icon-shield.svg", "art/icon-bundle.svg",
                                  "vendor.html", "vendor.js", "review.html", "review.js",
                                  "portal.css"])
def test_static_files(client, name):
    response = client.get(f"/static/{name}")
    assert response.status_code == 200
    assert response.data
    response.close()
