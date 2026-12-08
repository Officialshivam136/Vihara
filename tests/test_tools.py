"""Vendor import (step 28), weekly report (step 30), backups and .env."""

import os
import time
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId

import backup
import config
import import_vendors
import report
from helpers import booking, in_days, item

HEADER = "name,category,city,serves,price,rating,portfolio_url,phone,blocked_dates,permission\n"
DAY = in_days(60)


def write_csv(tmp_path, *rows, header=HEADER):
    path = tmp_path / "vendors.csv"
    path.write_text(header + "".join(f"{r}\n" for r in rows), encoding="utf-8-sig")
    return path


def row(name="Real Studio", category="photographer", city="Delhi", price="50000",
        rating="4.5", link="https://example.test/a", dates=DAY, permission="yes",
        serves="", phone=""):
    return f'{name},{category},{city},{serves},"{price}",{rating},{link},{phone},{dates},{permission}'


# --- import ---


def test_import_adds_vendors_and_blocked_dates(db, tmp_path):
    path = write_csv(tmp_path, row(price="1,50,000", dates=f"{DAY}; {in_days(61)}"))
    assert import_vendors.import_file(db, path) == (1, [])
    vendor = db.vendors.find_one()
    assert vendor["price"] == 150000
    assert "is_sample" not in vendor
    assert db.vendor_blackouts.count_documents({"vendor_id": vendor["_id"]}) == 2


def test_importing_again_updates_without_duplicating(db, tmp_path):
    import_vendors.import_file(db, write_csv(tmp_path, row()))
    again = write_csv(tmp_path, row(name="real studio", price="60000"))
    assert import_vendors.import_file(db, again) == (1, [])
    assert db.vendors.count_documents({}) == 1
    assert db.vendors.find_one()["price"] == 60000


@pytest.mark.parametrize(
    "bad, message",
    [
        ({"permission": "no"}, 'permission must be "yes"'),
        ({"permission": ""}, 'permission must be "yes"'),
        ({"price": "cheap"}, "price and rating must be numbers"),
        ({"rating": "9"}, "rating must be"),
        ({"category": "florist"}, "category must be one of"),
        ({"link": "javascript:alert(1)"}, "portfolio_url must be"),
        ({"dates": "soon"}, "dates must be a valid date"),
        ({"dates": "2020-01-01"}, "dates cannot be in the past"),
    ],
)
def test_one_bad_row_loads_nothing(db, tmp_path, bad, message):
    path = write_csv(tmp_path, row(), row(name="Other", **bad))
    count, problems = import_vendors.import_file(db, path)
    assert count == 0
    assert len(problems) == 1 and problems[0].startswith("line 3: ")
    assert message in problems[0]
    assert db.vendors.count_documents({}) == 0


def test_missing_column_is_reported(db, tmp_path):
    path = write_csv(tmp_path, header="name,category\n")
    count, problems = import_vendors.import_file(db, path)
    assert count == 0 and "missing columns" in problems[0]


def test_wrong_text_encoding_is_explained(db, tmp_path):
    path = tmp_path / "vendors.csv"
    path.write_bytes((HEADER + row(name="Café Caterers")).encode("cp1252"))
    count, problems = import_vendors.import_file(db, path)
    assert count == 0 and "CSV UTF-8" in problems[0]
    assert db.vendors.count_documents({}) == 0


def test_template_has_the_expected_columns():
    first = (config.ROOT / "vendors_template.csv").read_text(encoding="utf-8")
    assert first.strip().split(",") == import_vendors.COLUMNS


def test_readiness_for_the_pilot(db, tmp_path):
    db.vendors.insert_one(
        {"name": "Sample X", "category": "caterer", "city": "Delhi", "price": 1,
         "rating": 1, "is_sample": True}
    )
    assert not any(passed for passed, _ in import_vendors.readiness(db)[:1])

    categories = ["photographer", "caterer", "decorator", "honeymoon"] * 2
    rows = [row(name=f"Real {i}", category=c) for i, c in enumerate(categories)]
    import_vendors.import_file(db, write_csv(tmp_path, *rows))
    assert [p for p, _ in import_vendors.readiness(db)] == [
        True, True, True, False, True,  # a sample is still showing
    ]
    assert import_vendors.hide_samples(db) == 1
    assert all(passed for passed, _ in import_vendors.readiness(db))


def test_readiness_names_vendors_without_a_blocked_date(db, tmp_path):
    import_vendors.import_file(db, write_csv(tmp_path, row(dates="")))
    passed, text = import_vendors.readiness(db)[-1]
    assert not passed and "Real Studio" in text


# --- report ---


NOW = datetime.now(timezone.utc)


def add_vendor(db, name, category, age_days=90, **extra):
    # a unique id whose built-in timestamp is `age_days` ago
    joined = ObjectId.from_datetime(NOW - timedelta(days=age_days))
    vendor_id = ObjectId(joined.binary[:4] + ObjectId().binary[4:])
    db.vendors.insert_one(
        {"_id": vendor_id, "name": name, "category": category, "city": "Delhi",
         "price": 1000, "rating": 4, **extra}
    )
    return vendor_id


def add_booking(db, booking_id, status, vendor_ids, total, day, age_days=1, **extra):
    db.bookings.insert_one(
        booking(
            booking_id, vendor_ids[0], status, total=total,
            commission=total // 10, items=[item(v, day) for v in vendor_ids],
            created_at=NOW - timedelta(days=age_days), **extra,
        )
    )


@pytest.fixture
def pilot(db):
    photo = add_vendor(db, "Photo", "photographer")
    food = add_vendor(db, "Food", "caterer")
    trip = add_vendor(db, "Trip", "honeymoon")
    add_vendor(db, "Left", "decorator", hidden=True)
    add_vendor(db, "New", "decorator", age_days=5)
    sample = add_vendor(db, "Sample", "caterer", is_sample=True)

    add_booking(db, "a", "confirmed", [photo, food, trip], 3000, "2030-01-01")
    add_booking(db, "b", "completed", [photo], 1000, "2030-01-02", age_days=30)
    add_booking(db, "c", "pending", [food, trip], 2000, "2030-01-03")
    add_booking(db, "d", "cancelled", [photo], 1000, "2030-01-04", expired_at=NOW)
    add_booking(db, "e", "confirmed", [sample], 1000, "2030-01-05")


def test_report_figures_match_a_hand_calculation(db, pilot):
    bookings, vendors, skipped = report.load(db)
    figures = report.request_figures(bookings)
    assert skipped == 1  # the sample booking
    assert figures == {
        "requests": 4, "pending": 1, "booked": 2, "cancelled": 1, "lapsed": 1,
        "bundles_all": 50.0,  # a, c of 4
        "bundles": 50.0,      # a of a, b
        "addon_all": 50.0,    # a, c
        "addon": 50.0,        # a
        "conversion": 50.0,   # a, b of 4
        "value": 4000, "commission": 400,
    }
    supply = report.vendor_figures(bookings, vendors, now=NOW)
    assert supply["onboarded"] == 5
    assert supply["with_booking"] == 3
    assert supply["per_vendor"][0] == ("Photo", 2)
    assert supply["older_than_60_days"] == 4
    assert supply["active"] == 75.0  # one of the four is hidden


def test_report_text(db, pilot):
    text = report.build_report(db, ops_cost=300, now=NOW)
    assert "| Requests | 3 | 4 |" in text  # one is older than a week
    assert "| 50.0% | 50.0% | 60% | 30% | watch |" in text
    assert "Rs 200 on average, against a cost of Rs 300: below the cost." in text
    assert "1 request(s) for sample vendors left out" in text
    assert "Test Family" not in text and "0000000000" not in text


def test_report_since_a_date(db, pilot):
    since = (NOW - timedelta(days=10)).date().isoformat()
    bookings, _, _ = report.load(db, since)
    assert {b["_id"] for b in bookings} == {"a", "c", "d"}


def test_report_on_an_empty_database(db):
    text = report.build_report(db)
    assert "no data yet" in text and "No confirmed bookings yet." in text


def test_report_file_keeps_hindi_names(db, tmp_path):
    name = "शर्मा स्टूडियो"
    add_vendor(db, name, "photographer")
    path = tmp_path / "report.md"
    report.save(report.build_report(db), path)
    assert name in path.read_text(encoding="utf-8")


# --- backups ---


def test_backup_and_restore_keep_types(db, pilot, tmp_path):
    before = {n: list(db[n].find()) for n in ("vendors", "bookings")}
    path = backup.backup(db, tmp_path)
    with pytest.raises(SystemExit, match="not empty"):
        backup.restore(db, path)
    db.client.drop_database(db.name)
    counts = backup.restore(db, path)
    assert counts == {"vendors": 6, "vendor_applications": 0, "vendor_blackouts": 0, "bookings": 5,
                      "settings": 0, "photos": 0, "work_photos": 0, "privacy_requests": 0, "promo_codes": 0, "tickets": 0, "articles": 0,
                      "staff": 0, "activity": 0,
                      "reviews": 0, "enquiries": 0, "costs": 0, "quotes": 0}
    after = {n: list(db[n].find()) for n in before}
    assert after == before


def test_restore_erases_details_that_have_since_expired(db, tmp_path):
    vendor_id = add_vendor(db, "Photo", "photographer")
    day = in_days(-500)
    add_booking(db, "old", "completed", [vendor_id], 10, day, event_date=day)
    path = backup.backup(db, tmp_path)
    db.client.drop_database(db.name)
    backup.restore(db, path)
    assert db.bookings.find_one()["customer_phone"] == "(erased)"


def test_backups_older_than_thirty_days_are_deleted(tmp_path):
    old, new = tmp_path / "old.json.gz", tmp_path / "new.json.gz"
    for path in (old, new):
        path.write_bytes(b"x")
    then = time.time() - 31 * 86400
    os.utime(old, (then, then))
    assert backup.delete_old(tmp_path) == 1
    assert not old.exists() and new.exists()


# --- .env ---


def test_env_file_does_not_override_the_environment(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\nWB_TEST_A=from-file\nWB_TEST_B=x=y\n\nbad line\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WEDDINGBUNDLE_ENV_FILE", str(path))
    monkeypatch.setenv("WB_TEST_A", "from-shell")
    monkeypatch.delenv("WB_TEST_B", raising=False)
    config.load_env_file()
    assert os.environ["WB_TEST_A"] == "from-shell"
    assert os.environ.pop("WB_TEST_B") == "x=y"


def test_tests_take_only_their_own_address_from_env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "MONGODB_URI=mongodb://app\nTEST_MONGODB_URI=mongodb://tests\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WEDDINGBUNDLE_ENV_FILE", str(path))
    monkeypatch.delenv("TEST_MONGODB_URI", raising=False)
    monkeypatch.delenv("MONGODB_URI", raising=False)
    assert config.test_uri() == "mongodb://tests"
    assert "MONGODB_URI" not in os.environ
