"""GST on invoices, money passed to vendors, settings, themes and vendor upkeep."""

import re
from pathlib import Path

import pytest
from bson import ObjectId

import mailer
import money
import site_settings
from app import create_app
from helpers import in_days

KEY = "test-admin-key-0123456789"
AUTH = {"X-Admin-Key": KEY}
GSTIN = "07ABCDE1234F1Z5"  # made up, for tests only
DETAILS = {"legal_name": "Vihara Test Co", "address": "1 Test Road, Delhi", "gstin": GSTIN,
           "sac": "998596"}
STATIC = Path(__file__).parent.parent / "static"


class Outbox:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    sender = mailer.Mailer(box, "bookings@vihara.example", "Vihara", 200)
    monkeypatch.setattr("mailer.from_env", lambda online, name: sender)
    monkeypatch.setenv("SITE_URL", "https://vihara.example")
    return box


@pytest.fixture
def client(db):
    return create_app(db, admin_key=KEY).test_client()


def add_vendor(client, name, category, price, **more):
    response = client.post("/api/admin/vendors", headers=AUTH, json={
        "name": name, "category": category, "city": "Delhi", "price": price, "rating": 4.5,
        **more,
    })
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def package(client, **more):
    """A confirmed 20 lakh booking: three vendors, 10% commission."""
    ids = [add_vendor(client, "Palace", "venue", 1_200_000, **more),
           add_vendor(client, "Feast", "caterer", 500_000, **more),
           add_vendor(client, "Frames", "photographer", 300_000, **more)]
    response = client.post("/api/bookings", json={
        "customer_name": "Priya Sharma", "customer_phone": "9000000001",
        "customer_email": "family@example.com",
        "city": "Delhi", "event_date": in_days(60), "consent": True,
        "items": [{"vendor_id": i} for i in ids],
    })
    assert response.status_code == 201, response.get_json()
    booking_id = response.get_json()["id"]
    status(client, booking_id, "confirmed")
    return booking_id, ids


def status(client, booking_id, value):
    return client.post(f"/api/admin/bookings/{booking_id}/status", json={"status": value},
                       headers=AUTH)


def receive(client, booking_id, amount, **more):
    return client.post(f"/api/admin/bookings/{booking_id}/payments", headers=AUTH, json={
        "amount": amount, "method": "bank", "date": in_days(0), **more})


def share_out(client, booking_id, splits, **more):
    body = {"splits": [{"vendor_id": v, "amount": a} for v, a in splits],
            "method": "upi", "date": in_days(0), **more}
    return client.post(f"/api/admin/bookings/{booking_id}/payouts", json=body, headers=AUTH)


def row(client, booking_id):
    rows = client.get("/api/admin/bookings", headers=AUTH).get_json()["bookings"]
    return next(r for r in rows if r["id"] == booking_id)


def due(booking):
    return {v["vendor_id"]: v for v in booking["vendor_money"]}


def settings(client, **changes):
    return client.patch("/api/admin/settings", json=changes, headers=AUTH)


def add_gst(client, booking_id, **changes):
    body = {"rate": 18, "mode": "extra", "tax_type": "cgst_sgst", **changes}
    return client.put(f"/api/admin/bookings/{booking_id}/gst", json=body, headers=AUTH)


def remove_gst(client, booking_id):
    return client.delete(f"/api/admin/bookings/{booking_id}/gst", headers=AUTH)


def invoice(client, booking_id):
    return client.post(f"/api/admin/bookings/{booking_id}/invoice", headers=AUTH).get_json()


# --- passing the advance on to vendors ---


def test_each_vendors_share_is_their_price_less_commission(client):
    booking_id, (palace, feast, frames) = package(client)
    shares = {v: m["share"] for v, m in due(row(client, booking_id)).items()}
    assert shares == {palace: 1_080_000, feast: 450_000, frames: 270_000}


@pytest.mark.parametrize("prices, commission", [
    ([1, 1, 1], 1), ([333, 333, 334], 100), ([7, 11, 13], 3), ([5, 0, 0], 1), ([100, 1], 101),
])
def test_shares_always_add_up_to_the_total_less_commission(prices, commission):
    items = [{"vendor_id": ObjectId(), "price": price} for price in prices]
    shares = money.vendor_shares(
        {"items": items, "total": sum(prices), "commission": commission})
    assert sum(shares.values()) == sum(prices) - commission
    assert all(0 <= shares[i["vendor_id"]] <= i["price"] for i in items)


def test_twenty_percent_advance_is_shared_among_the_vendors(client):
    booking_id, (palace, feast, frames) = package(client)
    receive(client, booking_id, 400_000)  # 20% of 20 lakh
    response = share_out(client, booking_id,
                         [(palace, 216_000), (feast, 90_000), (frames, 54_000)],
                         reference="UTR 7")
    assert response.status_code == 201, response.get_json()
    booking = response.get_json()
    assert booking["paid_out"] == 360_000
    assert booking["held"] == 40_000  # our 10% of what came in
    assert due(booking)[palace] == {"vendor_id": palace, "share": 1_080_000,
                                    "paid": 216_000, "due": 864_000}
    assert [p["amount"] for p in booking["payouts"]] == [216_000, 90_000, 54_000]


def test_vendors_cannot_be_given_more_than_has_come_in(client):
    booking_id, (palace, feast, _) = package(client)
    receive(client, booking_id, 100_000)
    response = share_out(client, booking_id, [(palace, 80_000), (feast, 20_001)])
    assert response.status_code == 400
    assert response.get_json() == {
        "error": "only ₹1,00,000 of the family's money is left to share"}
    assert row(client, booking_id)["payouts"] == []  # all or nothing


def test_a_vendor_cannot_be_given_more_than_their_share(client):
    booking_id, (_, _, frames) = package(client)
    receive(client, booking_id, 1_000_000)
    share_out(client, booking_id, [(frames, 200_000)])
    response = share_out(client, booking_id, [(frames, 70_001)])
    assert response.get_json() == {"error": "Frames is due ₹70,000 more, not ₹70,001"}
    assert share_out(client, booking_id, [(frames, 70_000)]).status_code == 201


@pytest.mark.parametrize("splits", [
    [], [("nonsense", 1)], [("000000000000000000000000", 1)],
])
def test_bad_splits_are_refused(client, splits):
    booking_id, _ = package(client)
    receive(client, booking_id, 1000)
    assert share_out(client, booking_id, splits).status_code == 400


@pytest.mark.parametrize("amount", [0, -1, 1.5, "10", True, None])
def test_bad_split_amounts_are_refused(client, amount):
    booking_id, (palace, _, _) = package(client)
    receive(client, booking_id, 1000)
    assert share_out(client, booking_id, [(palace, amount)]).status_code == 400


def test_a_vendor_is_listed_once_and_the_booking_must_be_confirmed(client):
    booking_id, (palace, _, _) = package(client)
    receive(client, booking_id, 1000)
    assert share_out(client, booking_id, [(palace, 1), (palace, 1)]).status_code == 400
    status(client, booking_id, "pending")
    response = share_out(client, booking_id, [(palace, 1)])
    assert response.get_json() == {"error": "confirm the booking before paying its vendors"}


def test_a_struck_out_payout_frees_the_money(client):
    booking_id, (palace, _, _) = package(client)
    receive(client, booking_id, 1000)
    entry = share_out(client, booking_id, [(palace, 1000)]).get_json()["payouts"][0]
    path = f"/api/admin/bookings/{booking_id}/payouts/{entry['id']}/void"
    booking = client.post(path, headers=AUTH).get_json()
    assert (booking["paid_out"], booking["held"]) == (0, 1000)
    assert booking["payouts"][0]["voided"] is True
    assert client.post(path, headers=AUTH).get_json() == {
        "error": "this entry is already struck out"}


def test_the_vendor_is_emailed_what_was_sent_but_not_who_the_family_is(db, outbox):
    client = create_app(db, admin_key=KEY).test_client()
    booking_id, (palace, _, _) = package(client, email="vendor@example.com")
    receive(client, booking_id, 400_000, reference="PRIYA-REF")
    entry = share_out(client, booking_id, [(palace, 216_000)],
                      reference="UTR 55").get_json()["payouts"][0]
    outbox.messages.clear()
    response = client.post(f"/api/admin/bookings/{booking_id}/payouts/{entry['id']}/email",
                           headers=AUTH)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["payouts"][0]["emailed"] is True
    [message] = outbox.messages
    assert message["To"] == "vendor@example.com"
    assert "₹2,16,000" in message["Subject"]
    for part in ("plain", "html"):
        body = message.get_body(preferencelist=(part,)).get_content()
        for expected in (booking_id, "UTR 55", "₹12,00,000", "₹1,20,000", "₹10,80,000",
                         "₹8,64,000"):
            assert expected in body, (part, expected)
        for secret in ("Priya", "PRIYA-REF", "9000000001", "family@example.com"):
            assert secret not in body


def test_a_payout_email_needs_mail_and_an_address(client):
    booking_id, (palace, _, _) = package(client)
    receive(client, booking_id, 100)
    entry = share_out(client, booking_id, [(palace, 100)]).get_json()["payouts"][0]
    path = f"/api/admin/bookings/{booking_id}/payouts/{entry['id']}/email"
    assert client.post(path, headers=AUTH).get_json()["error"].startswith("email is not set up")


# --- GST ---


def test_gst_needs_the_business_details_first(client):
    booking_id, _ = package(client)
    response = add_gst(client, booking_id)
    assert response.status_code == 400
    assert "under Settings" in response.get_json()["error"]


def test_gst_on_top_adds_to_what_is_owed(client):
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    booking = add_gst(client, booking_id).get_json()
    assert booking["total"] == 2_000_000 and booking["commission"] == 200_000
    assert booking["payable"] == booking["balance"] == 2_360_000
    assert booking["gst"]["taxable"] == 2_000_000 and booking["gst"]["tax"] == 360_000
    assert booking["gst"]["parts"] == [{"name": "CGST 9%", "amount": 180_000},
                                       {"name": "SGST 9%", "amount": 180_000}]
    public = client.get(f"/api/bookings/{booking_id}").get_json()
    assert (public["gst_added"], public["payable"]) == (360_000, 2_360_000)
    assert receive(client, booking_id, 2_360_000).status_code == 201
    one = invoice(client, booking_id)
    assert one["title"] == "Tax invoice" and one["tax_note"] == ""
    assert one["booking"]["gst"]["gstin"] == GSTIN


def test_gst_included_in_the_price_does_not_change_what_is_owed(client):
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    booking = add_gst(client, booking_id, mode="included", tax_type="igst").get_json()
    assert booking["payable"] == 2_000_000
    assert booking["gst"]["taxable"] == 1_694_915 and booking["gst"]["tax"] == 305_085
    assert booking["gst"]["parts"] == [{"name": "IGST 18%", "amount": 305_085}]
    assert "payable" not in client.get(f"/api/bookings/{booking_id}").get_json()


def test_gst_can_be_removed_unless_that_money_has_come_in(client):
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    add_gst(client, booking_id)
    receive(client, booking_id, 2_100_000)
    response = remove_gst(client, booking_id)
    assert "record a refund first" in response.get_json()["error"]
    receive(client, booking_id, 100_000, kind="refund")
    booking = remove_gst(client, booking_id).get_json()
    assert "gst" not in booking and booking["balance"] == 0
    one = invoice(client, booking_id)
    assert one["title"] == "Invoice" and one["tax_note"] == "This is not a tax invoice."


def test_an_issued_gst_keeps_the_details_it_was_made_with(client):
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    add_gst(client, booking_id, rate=5)
    settings(client, invoice={**DETAILS, "legal_name": "New Name"})
    assert row(client, booking_id)["gst"]["legal_name"] == "Vihara Test Co"


@pytest.mark.parametrize("changes", [
    {"rate": 0}, {"rate": 41}, {"rate": "18"}, {"rate": 1.234}, {"rate": None},
    {"mode": "free"}, {"tax_type": "vat"},
])
def test_bad_gst_choices_are_refused(client, changes):
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    assert add_gst(client, booking_id, **changes).status_code == 400
    assert "gst" not in row(client, booking_id)


def test_the_emailed_invoice_shows_the_gst(db, outbox):
    client = create_app(db, admin_key=KEY).test_client()
    settings(client, invoice=DETAILS)
    booking_id, _ = package(client)
    add_gst(client, booking_id)
    outbox.messages.clear()
    client.post(f"/api/admin/bookings/{booking_id}/email", headers=AUTH)
    [message] = outbox.messages
    for part in ("plain", "html"):
        body = message.get_body(preferencelist=(part,)).get_content()
        for expected in ("Tax invoice", GSTIN, "SAC 998596", "CGST 9%", "₹1,80,000",
                         "Total with GST", "₹23,60,000"):
            assert expected in body, (part, expected)
        assert "not a tax invoice" not in body


# --- settings and theme ---


def test_settings_need_the_key_and_are_saved(client):
    assert client.get("/api/admin/settings").status_code == 401
    assert client.patch("/api/admin/settings", json={"theme": "kesar"}).status_code == 401
    first = client.get("/api/admin/settings", headers=AUTH).get_json()
    assert first["theme"] == "rani" and first["invoice"] == {}
    assert [t["key"] for t in first["themes"]] == list(site_settings.THEMES)
    saved = settings(client, invoice={**DETAILS, "gstin": GSTIN.lower(), "rate": 18,
                                      "mode": "included", "tax_type": "igst"}).get_json()
    assert saved["invoice"]["gstin"] == GSTIN and saved["invoice"]["rate"] == 18
    assert settings(client, theme="kesar").get_json()["invoice"] == saved["invoice"]


@pytest.mark.parametrize("changes", [
    {}, {"theme": "neon"}, {"theme": 1}, {"theme": ["kesar"]}, {"invoice": "x"},
    {"invoice": {"gstin": "ABC"}}, {"invoice": {"sac": "12ab"}}, {"invoice": {"rate": 99}},
    {"invoice": {"mode": "x"}}, {"invoice": {"legal_name": "x" * 121}},
])
def test_bad_settings_are_refused(client, changes):
    assert settings(client, **changes).status_code == 400


def test_the_usual_theme_changes_nothing(client):
    response = client.get("/theme.css")
    assert response.mimetype == "text/css" and b"--accent" not in response.data
    logo = client.get("/theme/logo-light.svg")
    assert logo.mimetype == "image/svg+xml"
    assert "#d6246e" in logo.get_data(as_text=True).lower()  # the rani pink accent


def test_a_chosen_theme_recolours_the_pages_and_the_logo(client):
    settings(client, theme="peacock")
    css = client.get("/theme.css").get_data(as_text=True)
    assert "--accent: #0f766e;" in css
    for name in site_settings.LOGOS:
        svg = client.get(f"/theme/{name}").get_data(as_text=True).lower()
        assert not any(shade in svg for shade in site_settings.LOGO_SHADES)
    assert client.get("/theme/../app.py").status_code == 404
    assert client.get("/theme/style.css").status_code == 404


def test_the_usual_dark_accent_matches_style_css():
    style = (STATIC / "style.css").read_text("utf-8")
    dark = style[style.index(':root[data-mode="dark"]'):]
    dark = dark[:dark.index("}")]
    for name, value in site_settings.dark_colours(site_settings.DEFAULT_THEME).items():
        assert f"--{name}: {value};" in dark, name


def test_other_themes_have_a_dark_accent(client):
    settings(client, theme="neelam")
    css = client.get("/theme.css").get_data(as_text=True)
    assert ':root[data-mode="dark"]' in css and "--accent: #7683db;" in css


def test_every_theme_sets_every_colour_style_css_uses():
    style = (STATIC / "style.css").read_text("utf-8")
    defined = set(re.findall(r"^  --((?:accent|shade)[a-z-]*):", style, re.M))
    for theme in site_settings.THEMES:
        assert set(site_settings.colours(theme)) == defined, theme


@pytest.mark.parametrize("path", ["/app", "/admin", "/privacy", "/credits"])
def test_pages_load_the_theme(client, path):
    response = client.get(path)
    page = response.get_data(as_text=True)
    response.close()
    assert 'href="/theme.css"' in page
    assert "/static/art/logo" not in page


# --- looking after vendors ---


def edit(client, vendor_id, **changes):
    return client.patch(f"/api/admin/vendors/{vendor_id}", json=changes, headers=AUTH)


def test_name_city_and_description_can_be_changed(client):
    vendor_id = add_vendor(client, "Palace", "caterer", 100, serves=["Delhi", "Noida"])
    reply = edit(client, vendor_id, name="Royal Palace", city="Gurugram", about="Big halls",
                 contact_name="A Person")
    assert reply.status_code == 200, reply.get_json()
    saved = reply.get_json()
    assert (saved["name"], saved["city"], saved["about"]) == (
        "Royal Palace", "Gurugram", "Big halls")
    assert "Gurugram" in saved["serves"] and "Noida" in saved["serves"]
    assert edit(client, vendor_id, name="  ").status_code == 400
    assert edit(client, vendor_id, city="Mumbai").status_code == 400


def test_renaming_onto_another_vendor_is_refused(client):
    add_vendor(client, "Palace", "caterer", 100)
    other = add_vendor(client, "Feast", "caterer", 100)
    reply = edit(client, other, name="palace")
    assert reply.status_code == 400
    assert "already a caterer" in reply.get_json()["error"]


def test_only_a_vendor_never_booked_can_be_deleted(client, db):
    booking_id, (palace, _, _) = package(client)
    spare = add_vendor(client, "Spare", "mehendi", 100)
    client.post(f"/api/admin/vendors/{spare}/blackouts", json={"dates": [in_days(5)]},
                headers=AUTH)
    assert client.delete(f"/api/admin/vendors/{spare}").status_code == 401
    assert client.delete(f"/api/admin/vendors/{spare}", headers=AUTH).status_code == 200
    assert db.vendor_blackouts.count_documents({}) == 0
    refused = client.delete(f"/api/admin/vendors/{palace}", headers=AUTH)
    assert refused.status_code == 400 and "hide them" in refused.get_json()["error"]
    assert db.vendors.find_one({"_id": ObjectId(palace)}).get("hidden") is False
    assert row(client, booking_id)["items"][0]["vendor_name"]
