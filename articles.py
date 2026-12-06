"""Wedding tips, vendor spotlights and questions families often ask.

Written in the admin panel and shown to families only once published. Text is
kept as plain paragraphs and always shown as text, never as HTML.
"""

from datetime import datetime, timezone

from bson import ObjectId
from flask import abort, jsonify

from forms import check_storable, json_object, required_text

KINDS = ("tip", "spotlight", "faq")
MAX_PARAGRAPHS = 30
MAX_PARAGRAPH = 1500
MAX_ARTICLES = 200


def paragraphs(data):
    value = data.get("body")
    if not isinstance(value, str) or not value.strip():
        abort(400, "body is required")
    parts = [" ".join(p.split()) for p in value.replace("\r", "").split("\n\n")]
    parts = [p for p in parts if p]
    if len(parts) > MAX_PARAGRAPHS:
        abort(400, f"body can have at most {MAX_PARAGRAPHS} paragraphs")
    for part in parts:
        if len(part) > MAX_PARAGRAPH:
            abort(400, f"body paragraphs must be at most {MAX_PARAGRAPH} characters")
        check_storable(part, "body")
    return parts


def article_json(row, vendors, admin=False):
    vendor = vendors.get(row.get("vendor_id"))
    return {
        "id": str(row["_id"]), "kind": row["kind"], "title": row["title"], "body": row["body"],
        "updated": row["updated_at"].date().isoformat(),
        **({"vendor_id": str(row["vendor_id"]), "vendor_name": vendor["name"],
            "vendor_category": vendor["category"]} if vendor else {}),
        **({"published": row["published"]} if admin else {}),
    }


def register(app, db):
    def with_vendors(rows, admin=False):
        ids = [r["vendor_id"] for r in rows if r.get("vendor_id")]
        query = {"_id": {"$in": ids}} if admin else {"_id": {"$in": ids}, "hidden": {"$ne": True}}
        vendors = {v["_id"]: v for v in db.vendors.find(query, {"name": 1, "category": 1})}
        # A spotlight on a vendor families can no longer see is not shown to them.
        rows = [r for r in rows if admin or not r.get("vendor_id") or r["vendor_id"] in vendors]
        return [article_json(r, vendors, admin) for r in rows]

    def build(data):
        kind = data.get("kind")
        if kind not in KINDS:
            abort(400, "kind must be tip, spotlight or faq")
        row = {"kind": kind, "title": required_text(data, "title", 120), "body": paragraphs(data),
               "published": data.get("published") is True,
               "updated_at": datetime.now(timezone.utc)}
        vendor_id = data.get("vendor_id") or ""
        if kind == "spotlight":
            if not (isinstance(vendor_id, str) and ObjectId.is_valid(vendor_id)
                    and db.vendors.find_one({"_id": ObjectId(vendor_id)}, {"_id": 1})):
                abort(400, "vendor_id is required for a spotlight: choose the vendor")
            row["vendor_id"] = ObjectId(vendor_id)
        return row

    def admin_listing():
        rows = list(db.articles.find().sort("updated_at", -1))
        return jsonify(articles=with_vendors(rows, admin=True))

    @app.get("/api/articles")
    def public_articles():
        rows = list(db.articles.find({"published": True}).sort("updated_at", -1))
        return jsonify(articles=with_vendors(rows))

    @app.get("/api/admin/articles")
    def admin_articles():
        return admin_listing()

    @app.post("/api/admin/articles")
    def admin_add_article():
        if db.articles.count_documents({}) >= MAX_ARTICLES:
            abort(400, f"at most {MAX_ARTICLES} articles: delete an old one first")
        db.articles.insert_one(build(json_object()))
        return admin_listing(), 201

    def article_id(value):
        if not ObjectId.is_valid(value):
            abort(404, "article not found")
        return ObjectId(value)

    @app.put("/api/admin/articles/<article>")
    def admin_change_article(article):
        row = build(json_object())
        found = db.articles.replace_one({"_id": article_id(article)}, row).matched_count
        if not found:
            abort(404, "article not found")
        return admin_listing()

    @app.delete("/api/admin/articles/<article>")
    def admin_delete_article(article):
        if not db.articles.delete_one({"_id": article_id(article)}).deleted_count:
            abort(404, "article not found")
        return admin_listing()
