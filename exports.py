"""Monthly figures, spreadsheet files for the accountant and a copy of the database."""

import csv
import gzip
import io
from collections import defaultdict
from datetime import datetime

from bson import json_util
from flask import abort, g, jsonify

import db as database
import money
import team
from config import IST, today

EARNING = ("confirmed", "completed")


def dump(db):
    """The whole database, as the bytes of a .json.gz file backup.py can restore."""
    data = {name: list(db[name].find()) for name in database.VALIDATORS}
    text = json_util.dumps(data, json_options=json_util.CANONICAL_JSON_OPTIONS)
    return gzip.compress(text.encode("utf-8"))


def safe_cell(value):
    """A spreadsheet runs text that starts like a formula, so mark it as text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(headings, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headings)
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    return "﻿" + out.getvalue()  # the mark tells Excel it is UTF-8


def vendor_names(db):
    return {v["_id"]: v["name"] for v in db.vendors.find({}, {"name": 1})}


def invoice_day(booking):
    return booking["invoiced_at"].astimezone(IST).date().isoformat()


def gst_rows(db):
    """Every issued invoice that carries GST, in number order."""
    query = {"gst": {"$exists": True}, "invoice_seq": {"$exists": True},
             "status": {"$in": list(EARNING)}}
    for booking in db.bookings.find(query).sort("invoice_seq", 1):
        gst = money.gst_json(booking)
        parts = {p["name"].split()[0]: p["amount"] for p in gst["parts"]}
        yield booking, gst, parts


def bookings_table(db):
    names = vendor_names(db)
    headings = ["Booking ID", "Requested on", "Status", "Customer", "Phone", "Email", "City",
                "Wedding date", "Vendors", "Total", "Discount", "GST added", "Commission",
                "Received", "Balance", "Sent to vendors", "Invoice number"]
    rows = [[
        b["_id"], b["created_at"].astimezone(IST).date().isoformat(), b["status"],
        b["customer_name"], b["customer_phone"], b.get("customer_email", ""), b["city"],
        b["event_date"], "; ".join(names.get(i["vendor_id"], "") for i in b["items"]),
        b["total"], b.get("discount", 0), b.get("gst", {}).get("added", 0), b["commission"],
        money.paid_on(b), money.balance_of(b), b.get("paid_out", 0),
        money.invoice_number(b) or "",
    ] for b in db.bookings.find().sort("created_at", 1)]
    return headings, rows


def payments_table(db):
    headings = ["Date", "Booking ID", "Customer", "Type", "How", "Reference", "Amount",
                "Struck out"]
    rows = [[
        e["date"], b["_id"], b["customer_name"], e["kind"], e["method"], e.get("reference", ""),
        e["amount"], "yes" if "voided_at" in e else "",
    ] for b in db.bookings.find({"payments": {"$exists": True}}) for e in b["payments"]]
    return headings, sorted(rows, key=lambda r: r[0])


def payouts_table(db):
    names = vendor_names(db)
    headings = ["Date", "Booking ID", "Vendor", "How", "Reference", "Amount", "Struck out"]
    rows = [[
        e["date"], b["_id"], names.get(e["vendor_id"], ""), e["method"], e.get("reference", ""),
        e["amount"], "yes" if "voided_at" in e else "",
    ] for b in db.bookings.find({"payouts": {"$exists": True}}) for e in b["payouts"]]
    return headings, sorted(rows, key=lambda r: r[0])


def gst_table(db):
    headings = ["Invoice number", "Invoice date", "Booking ID", "Customer", "Your GSTIN", "SAC",
                "Rate %", "Taxable value", "CGST", "SGST", "IGST", "Invoice total"]
    rows = [[
        money.invoice_number(b), invoice_day(b), b["_id"], b["customer_name"], gst["gstin"],
        gst.get("sac", ""), gst["rate"], gst["taxable"], parts.get("CGST", 0),
        parts.get("SGST", 0), parts.get("IGST", 0), gst["taxable"] + gst["tax"],
    ] for b, gst, parts in gst_rows(db)]
    return headings, rows


TABLES = {"bookings": bookings_table, "payments": payments_table, "payouts": payouts_table,
          "gst": gst_table}


def monthly(db):
    """Two tables by month: what money moved and the GST invoiced."""
    cash = defaultdict(lambda: {"received": 0, "refunded": 0, "to_vendors": 0})
    for b in db.bookings.find({"$or": [{"payments": {"$exists": True}},
                                       {"payouts": {"$exists": True}}]}):
        for e in b.get("payments", []):
            if "voided_at" not in e:
                field = "received" if e["kind"] == "received" else "refunded"
                cash[e["date"][:7]][field] += e["amount"]
        for e in b.get("payouts", []):
            if "voided_at" not in e:
                cash[e["date"][:7]]["to_vendors"] += e["amount"]

    taxes = defaultdict(lambda: {"invoices": 0, "taxable": 0, "cgst": 0, "sgst": 0, "igst": 0})
    for b, gst, parts in gst_rows(db):
        row = taxes[invoice_day(b)[:7]]
        row["invoices"] += 1
        row["taxable"] += gst["taxable"]
        for name in ("CGST", "SGST", "IGST"):
            row[name.lower()] += parts.get(name, 0)

    listed = lambda table: [{"month": month, **row} for month, row in sorted(table.items())]
    return {
        "cash": [{**row, "kept": row["received"] - row["refunded"] - row["to_vendors"]}
                 for row in listed(cash)],
        "gst": listed(taxes),
    }


def register(app, db):
    def download(body, mimetype, name):
        response = app.response_class(body, mimetype=mimetype)
        response.headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return response

    @app.get("/api/admin/reports")
    def admin_reports():
        return jsonify(monthly(db))

    @app.get("/api/admin/export/<kind>.csv")
    def admin_export(kind):
        if kind not in TABLES:
            abort(404, "no such export")
        team.record(db, g.who, g.role, f"downloaded the {kind} spreadsheet")
        return download(to_csv(*TABLES[kind](db)), "text/csv", f"vihara-{kind}-{today()}.csv")

    @app.get("/api/admin/backup")
    def admin_backup():
        team.record(db, g.who, g.role, "downloaded a backup")
        name = f"vihara-backup-{datetime.now(IST):%Y%m%d-%H%M}.json.gz"
        return download(dump(db), "application/gzip", name)
