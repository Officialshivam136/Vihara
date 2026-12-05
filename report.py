"""Weekly pilot report for the hypotheses in the plan (build step 30).

    python report.py                          all requests, and the last 7 days
    python report.py --since 2027-01-01       count from the pilot's start date
    python report.py --ops-cost 2000          your cost of handling one booking
    python report.py --include-samples        count requests for sample vendors
    python report.py --out pilot-report.md    save to a file instead

The report holds no family names or phone numbers.
"""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import db as database
from config import IST, load_env_file, parse_day, today

BOOKED = ("confirmed", "completed")
# (continue at or above, stop below), from section 11 of the plan.
TARGETS = {"bundles": (60, 30), "addon": (20, 5), "conversion": (30, 10),
           "active": (80, 50)}


def signal(value, name):
    if value is None:
        return "no data yet"
    keep, stop = TARGETS[name]
    return "continue" if value >= keep else "stop or pivot" if value < stop else "watch"


def percent(part, whole):
    return round(100 * part / whole, 1) if whole else None


def request_figures(bookings):
    booked = [b for b in bookings if b["status"] in BOOKED]

    def share(group, test):
        return percent(sum(1 for b in group if test(b)), len(group))

    def bundle(b):
        return len(b["items"]) >= 2

    def addon(b):
        return "honeymoon" in b["categories"]

    return {
        "requests": len(bookings),
        "pending": sum(1 for b in bookings if b["status"] == "pending"),
        "booked": len(booked),
        "cancelled": sum(1 for b in bookings if b["status"] == "cancelled"),
        "lapsed": sum(1 for b in bookings if "expired_at" in b),
        "bundles_all": share(bookings, bundle),
        "bundles": share(booked, bundle),
        "addon_all": share(bookings, addon),
        "addon": share(booked, addon),
        "conversion": percent(len(booked), len(bookings)),
        "value": sum(b["total"] for b in booked),
        "commission": sum(b["commission"] for b in booked),
    }


def load(db, since=None, include_samples=False):
    """Requests made on or after `since` (India time), and the vendors."""
    vendors = {v["_id"]: v for v in db.vendors.find()}
    query = {}
    if since:
        start = datetime.fromisoformat(since).replace(tzinfo=IST)
        query["created_at"] = {"$gte": start}
    bookings, skipped = [], 0
    for booking in db.bookings.find(query):
        used = [vendors[i["vendor_id"]] for i in booking["items"]
                if i["vendor_id"] in vendors]
        if not include_samples and any(v.get("is_sample") for v in used):
            skipped += 1
            continue
        booking["categories"] = {v["category"] for v in used}
        bookings.append(booking)
    return bookings, vendors, skipped


def vendor_figures(bookings, vendors, include_samples=False, now=None):
    now = now or datetime.now(timezone.utc)
    listed = [v for v in vendors.values()
              if include_samples or not v.get("is_sample")]
    # A MongoDB id records when it was made: that is when the vendor joined.
    old = [v for v in listed
           if v["_id"].generation_time <= now - timedelta(days=60)]
    per_vendor = {v["_id"]: 0 for v in listed}
    for booking in bookings:
        if booking["status"] in BOOKED:
            for item in booking["items"]:
                if item["vendor_id"] in per_vendor:
                    per_vendor[item["vendor_id"]] += 1
    return {
        "onboarded": len(listed),
        "with_booking": sum(1 for n in per_vendor.values() if n),
        "per_vendor": sorted(
            ((vendors[i]["name"], n) for i, n in per_vendor.items()),
            key=lambda row: (-row[1], row[0]),
        ),
        "older_than_60_days": len(old),
        "active": percent(sum(1 for v in old if not v.get("hidden")), len(old)),
    }


def show(value, suffix="%"):
    return "-" if value is None else f"{value}{suffix}"


def save(text, path):
    """As UTF-8: a shell redirect on Windows would garble Hindi names."""
    path.write_text(text, encoding="utf-8")


def build_report(db, since=None, ops_cost=None, include_samples=False, now=None):
    now = now or datetime.now(timezone.utc)
    bookings, vendors, skipped = load(db, since, include_samples)
    week = [b for b in bookings if b["created_at"] >= now - timedelta(days=7)]
    total, recent = request_figures(bookings), request_figures(week)
    supply = vendor_figures(bookings, vendors, include_samples, now)

    lines = [
        f"# Pilot report, {today()}",
        "",
        f"Counting requests {'since ' + since if since else 'from the beginning'}."
        + (f" {skipped} request(s) for sample vendors left out." if skipped else ""),
        "",
        "## Requests",
        "",
        "| | Last 7 days | Total |",
        "|---|---|---|",
    ]
    for label, key in [("Requests", "requests"), ("Waiting", "pending"),
                       ("Confirmed or completed", "booked"),
                       ("Cancelled", "cancelled"), ("of which lapsed", "lapsed")]:
        lines.append(f"| {label} | {recent[key]} | {total[key]} |")
    lines.append(f"| Booking value (Rs) | {recent['value']} | {total['value']} |")
    lines.append(f"| Commission (Rs) | {recent['commission']} | {total['commission']} |")

    lines += [
        "",
        "## Hypotheses (totals)",
        "",
        "| Measure | All requests | Confirmed | Continue at | Stop below | Signal |",
        "|---|---|---|---|---|---|",
        f"| H1 bookings with 2+ vendors | {show(total['bundles_all'])} | "
        f"{show(total['bundles'])} | 60% | 30% | {signal(total['bundles'], 'bundles')} |",
        f"| H3 honeymoon add-on rate | {show(total['addon_all'])} | "
        f"{show(total['addon'])} | 20% | 5% | {signal(total['addon'], 'addon')} |",
        f"| H4 request to confirmed | {show(total['conversion'])} | - | 30% | 10% | "
        f"{signal(total['conversion'], 'conversion')} |",
        f"| Vendors still active after 60 days | {show(supply['active'])} | - | "
        f"80% | 50% | {signal(supply['active'], 'active')} |",
        "",
        "Signals use the confirmed column where there is one. The targets are the "
        "plan's placeholders: agree them before the pilot.",
        "",
        "## Commission per confirmed booking",
        "",
    ]
    average = round(total["commission"] / total["booked"]) if total["booked"] else None
    if average is None:
        lines.append("No confirmed bookings yet.")
    elif not ops_cost:
        lines.append(f"Rs {average} on average. Add --ops-cost to compare.")
    else:
        verdict = ("covers the cost" if average >= ops_cost
                   else "below half the cost" if average < ops_cost / 2
                   else "below the cost")
        lines.append(f"Rs {average} on average, against a cost of Rs {ops_cost}: "
                     f"{verdict}.")

    lines += [
        "",
        "## H2: vendors",
        "",
        f"{supply['onboarded']} vendors onboarded; {supply['with_booking']} have a "
        "confirmed booking.",
        "",
        "| Vendor | Confirmed bookings |",
        "|---|---|",
    ]
    lines += [f"| {name.replace('|', '/')} | {count} |"
              for name, count in supply["per_vendor"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Weekly pilot report")
    parser.add_argument("--since", type=parse_day, help="YYYY-MM-DD")
    parser.add_argument("--ops-cost", type=int, help="rupees per booking")
    parser.add_argument("--include-samples", action="store_true")
    parser.add_argument("--out", type=Path, help="file to write")
    options = parser.parse_args()
    load_env_file()
    text = build_report(database.get_database(), options.since, options.ops_cost,
                        options.include_samples)
    if options.out:
        save(text, options.out)
        print("Report written to", options.out)
    else:
        print(text)
