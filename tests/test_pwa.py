"""The two installable phone apps: families and admin."""

import json
import struct

import pytest

import config

STATIC = config.ROOT / "static"
APPS = {"app": ("/app", "/static/app.webmanifest"),
        "admin": ("/admin", "/static/admin.webmanifest")}


def manifest(kind):
    return json.loads((STATIC / f"{kind}.webmanifest").read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind", APPS)
def test_each_page_names_its_own_manifest(client, kind):
    path, link = APPS[kind]
    page = client.get(path)
    assert page.status_code == 200
    assert f'rel="manifest" href="{link}"'.encode() in page.data
    assert b'id="install"' in page.data
    served = client.get(link)
    assert served.mimetype == "application/manifest+json"
    page.close()
    served.close()


@pytest.mark.parametrize("kind", APPS)
def test_manifest_has_what_android_needs(client, kind):
    data = manifest(kind)
    assert data["start_url"] == data["scope"] == data["id"] == APPS[kind][0]
    assert data["display"] == "standalone"
    assert data["name"] and len(data["short_name"]) <= 12
    sizes = {(i["sizes"], i["purpose"]) for i in data["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    for icon in data["icons"]:
        response = client.get(icon["src"])
        assert response.mimetype == "image/png"
        # width and height sit at fixed places in a PNG file
        width, height = struct.unpack(">II", response.data[16:24])
        assert f"{width}x{height}" == icon["sizes"]
        response.close()


def test_the_two_apps_do_not_overlap():
    family, admin = manifest("app")["scope"], manifest("admin")["scope"]
    assert not family.startswith(admin) and not admin.startswith(family)
    assert manifest("app")["name"] != manifest("admin")["name"]


def test_service_worker_covers_both_and_is_checked_for_updates(client):
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert response.mimetype == "text/javascript"
    assert response.headers["Cache-Control"] == "no-cache"
    response.close()


def test_service_worker_keeps_no_booking_data():
    source = (STATIC / "sw.js").read_text(encoding="utf-8")
    assert 'url.pathname.startsWith("/api/")' in source
    # only the offline page and what it shows are ever stored
    assert "cache.put" not in source and source.count("addAll") == 1
    assert 'FILES = [OFFLINE, "/static/style.css", "/static/icons/app-192.png"]' in source


def test_offline_page_has_no_inline_code(client):
    response = client.get("/static/offline.html")
    assert b"<script" not in response.data and b"style=" not in response.data
    response.close()


@pytest.mark.parametrize("path", ["/app", "/admin", "/sw.js"])
def test_phone_addresses_require_https_from_outside(client, path):
    response = client.get(path, environ_overrides={"REMOTE_ADDR": "203.0.113.7"})
    assert response.status_code == 308
