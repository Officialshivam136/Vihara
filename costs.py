"""What the business spends each month, such as ads, salaries and tools, so the
reports can show the real profit: our commission less these costs.

Commission is counted in the month of the wedding, as on the rest of the
reports, from confirmed and completed bookings.
"""

import re
from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, jsonify

from config import today
from forms import json_object, optional_text

KINDS = {"ads": "Ads", "salaries": "Salaries", "tools": "Tools and software",
         "rent": "Rent", "travel": "Travel", "fees": "Bank and payment fees",
         "other": "Other"}
SHOWN_MONTHS = 24


def cost_json(row):
    return {"id": str(row["_id"]), "month": row["month"], "kind": row["kind"],
            "amount": row["amount"], **({"note": row["note"]} if row.get("note") else {})}


def build(data):
    month = data.get("month")
    if not isinstance(month, str) or not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month):
        abort(400, "month must be a month such as 2026-12")
    if month > today()[:7]:
        abort(400, "month cannot be in the future")
    kind = data.get("kind")
    if kind not in KINDS:
        abort(400, "kind must be one of: " + ", ".join(KINDS))
    amount = data.get("amount")
    if type(amount) is not int or not 0 < amount <= 10**10:
        abort(400, "amount must be a whole number of rupees above 0")
    row = {"month": month, "kind": kind, "amount": amount,
           "created_at": datetime.now(timezone.utc)}
    note = optional_text(data, "note", 120)
    if note:
        row["note"] = note
    return row


def profit(db, commission_months):
    """Each month with commission or costs, newest first: commission, costs, profit."""
    spent = {}
    for row in db.costs.find():
        month = spent.setdefault(row["month"], {"total": 0, "kinds": {}})
        month["total"] += row["amount"]
        month["kinds"][row["kind"]] = month["kinds"].get(row["kind"], 0) + row["amount"]
    earned = {m["month"]: m["commission"] for m in commission_months}
    # Weddings still to come earn later: only months up to now are counted.
    months = sorted({*spent, *(m for m in earned if m <= today()[:7])}, reverse=True)
    return [{"month": m, "commission": earned.get(m, 0), "costs": spent.get(m, {}).get("total", 0),
             "by_kind": spent.get(m, {}).get("kinds", {}),
             "profit": earned.get(m, 0) - spent.get(m, {}).get("total", 0)}
            for m in months[:SHOWN_MONTHS]]


def register(app, db, commission_by_month):
    def listing(code=200):
        rows = db.costs.find().sort([("month", -1), ("created_at", -1)]).limit(500)
        return jsonify(costs=[cost_json(r) for r in rows], kinds=KINDS,
                       months=profit(db, commission_by_month(db))), code

    @app.get("/api/admin/costs")
    def admin_costs():
        return listing()

    @app.post("/api/admin/costs")
    def admin_add_cost():
        db.costs.insert_one(build(json_object()))
        return listing(201)

    @app.delete("/api/admin/costs/<cost_id>")
    def admin_delete_cost(cost_id):
        found = db.costs.find_one({"_id": ObjectId(cost_id)}) if ObjectId.is_valid(cost_id) else None
        if found is None:
            abort(404, "cost not found")
        db.costs.delete_one({"_id": found["_id"]})
        return listing()
