"""Load real vendors from a spreadsheet saved as CSV (build step 28).

    python import_vendors.py my_vendors.csv   add or update the vendors in it
    python import_vendors.py --hide-samples   hide the sample vendors
    python import_vendors.py --check          are we ready for the pilot?

Columns: see vendors_template.csv. `city` must be in Delhi NCR, or Bijnor. `serves` lists the
cities they work in, like Delhi;Noida (empty: only their own). `blocked_dates` holds dates like
2027-02-10;2027-02-11. `permission` must be "yes": only list vendors who agreed.
"""

import csv
import sys

from werkzeug.exceptions import HTTPException

import db as database
from app import block_dates, build_vendor, parse_blackout_dates
from config import load_env_file, today

COLUMNS = ["name", "category", "city", "serves", "price", "rating", "portfolio_url",
           "phone", "blocked_dates", "permission"]
MINIMUM_VENDORS = 8


def parse_row(row):
    """Return (vendor, blocked dates), or raise ValueError saying what is wrong."""
    value = {column: (row.get(column) or "").strip() for column in COLUMNS}
    if value["permission"].lower() != "yes":
        raise ValueError('permission must be "yes"')
    try:
        price = int(value["price"].replace(",", ""))
        rating = float(value["rating"])
    except ValueError:
        raise ValueError("price and rating must be numbers") from None
    serves = [c.strip() for c in value["serves"].split(";") if c.strip()]
    try:
        vendor = build_vendor({
            "name": value["name"],
            "category": value["category"].lower(),
            "city": value["city"],
            "serves": serves or None,
            "price": price,
            "rating": rating,
            "portfolio_url": value["portfolio_url"],
            "phone": value["phone"],
        })
        dates = [d.strip() for d in value["blocked_dates"].split(";") if d.strip()]
        return vendor, parse_blackout_dates(dates) if dates else []
    except HTTPException as error:
        raise ValueError(error.description) from None


def import_file(db, path):
    """Load every row, or none if any row is wrong. Returns (count, problems)."""
    # utf-8-sig: Excel starts its CSV files with an invisible marker.
    try:
        with open(path, newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)
            columns = reader.fieldnames or []
            rows = list(reader)
    except UnicodeDecodeError:
        return 0, ['save the file as "CSV UTF-8" and try again']
    missing = [c for c in COLUMNS if c not in columns]
    if missing:
        return 0, [f"missing columns: {', '.join(missing)}"]

    parsed, problems = [], []
    for number, row in enumerate(rows, start=2):
        try:
            parsed.append((number, *parse_row(row)))
        except ValueError as error:
            problems.append(f"line {number}: {error}")
    if problems:
        return 0, problems

    for number, vendor, days in parsed:
        key = {k: vendor[k] for k in ("city", "category", "name")}
        db.vendors.update_one(
            key, {"$set": vendor}, upsert=True, collation=database.CASE_INSENSITIVE
        )
        saved = db.vendors.find_one(key, collation=database.CASE_INSENSITIVE)
        if days:
            try:
                block_dates(db, saved, days)
            except HTTPException as error:  # already booked on one of them
                problems.append(f"line {number}: {error.description}")
    return len(parsed), problems


def hide_samples(db):
    return db.vendors.update_many(
        {"is_sample": True}, {"$set": {"hidden": True}}
    ).modified_count


def readiness(db):
    """Step 28's "done when", as a list of (passed, message)."""
    visible = list(db.vendors.find({"hidden": {"$ne": True}}))
    real = [v for v in visible if not v.get("is_sample")]
    blocked = set(db.vendor_blackouts.distinct("vendor_id",
                                               {"blocked_date": {"$gte": today()}}))
    without = [v["name"] for v in real if v["_id"] not in blocked]
    offered = {}  # city -> services a family there can book
    for vendor in real:
        for city in vendor.get("serves") or [vendor["city"]]:
            offered.setdefault(city.title(), set()).add(vendor["category"])
    complete = sorted(city for city, services in offered.items()
                      if services.issuperset(database.CORE_CATEGORIES))
    missing = [c for c in database.CORE_CATEGORIES
               if c not in {v["category"] for v in real}]
    return [
        (len(real) >= MINIMUM_VENDORS,
         f"at least {MINIMUM_VENDORS} real vendors (now {len(real)})"),
        (bool(complete), "a city where all main services can be booked "
         f"(now: {', '.join(complete) or 'none'})"),
        (not missing, "every main category covered"
         + (f" (missing: {', '.join(missing)})" if missing else "")),
        (len(real) == len(visible),
         f"no sample vendors showing (now {len(visible) - len(real)})"),
        (bool(real) and not without,
         "every real vendor has at least one blocked date"
         + (f" (without: {', '.join(without)})" if without else "")),
    ]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    load_env_file()
    database_ = database.get_database()
    database.init_db(database_)
    if sys.argv[1] == "--check":
        checks = readiness(database_)
        for passed, text in checks:
            print("PASS" if passed else "TODO", text)
        raise SystemExit(0 if all(passed for passed, _ in checks) else 1)
    if sys.argv[1] == "--hide-samples":
        print("Sample vendors hidden:", hide_samples(database_))
    else:
        count, problems = import_file(database_, sys.argv[1])
        print(f"Vendors loaded: {count}")
        for problem in problems:
            print("Problem:", problem)
        raise SystemExit(1 if problems else 0)
