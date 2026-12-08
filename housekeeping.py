"""Time-based rules: unconfirmed requests lapse and old personal data is erased.

All run before every API request and at startup, so no scheduler is needed.
"""

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

import desk
import enquiries
import requests_log
from config import today

ERASED = "(erased)"
# A vendor application nobody has decided on is deleted after this.
APPLICATION_DAYS = 90


def run(db, retention_months):
    expire_pending(db)
    erase_old_details(db, retention_months)
    drop_old_applications(db)
    requests_log.drop_old(db)
    desk.drop_old(db)
    enquiries.drop_old(db)


def drop_old_applications(db):
    cutoff = datetime.now(timezone.utc) - timedelta(days=APPLICATION_DAYS)
    old = {"created_at": {"$lt": cutoff}}
    # Their work photos go with them.
    for application in db.vendor_applications.find(old, {"work_photos": 1}):
        if application.get("work_photos"):
            db.work_photos.delete_many({"_id": {"$in": application["work_photos"]}})
    return db.vendor_applications.delete_many(old).deleted_count


def expire_pending(db):
    """Cancel requests nobody confirmed in time, which frees their dates."""
    now = datetime.now(timezone.utc)
    return db.bookings.update_many(
        # Never one that money has been taken for: the founder decides about those.
        {"status": "pending", "expires_at": {"$lt": now}, "paid": {"$not": {"$gt": 0}}},
        {
            "$set": {"status": "cancelled", "active": False, "expired_at": now},
            "$unset": {"expires_at": ""},
        },
    ).modified_count


def months_before(day, months):
    """The same day of the month, `months` earlier (or that month's last day)."""
    value = date.fromisoformat(day)
    year, month = divmod(value.year * 12 + value.month - 1 - months, 12)
    month += 1
    return date(year, month, min(value.day, monthrange(year, month)[1])).isoformat()


def erase_old_details(db, retention_months):
    """Erase names, phones and emails once the wedding is long enough ago."""
    cutoff = months_before(today(), retention_months)
    return erase(db, {"event_date": {"$lt": cutoff}, "erased_at": None})


def erase(db, query):
    """Remove who the family was. Amounts and vendors stay for the reports."""
    # Notes, plan labels and review words may all say who they were.
    ids = [b["_id"] for b in db.bookings.find(query, {"_id": 1})]
    db.reviews.update_many({"booking_id": {"$in": ids}}, {"$unset": {"comment": ""}})
    db.bookings.update_many(
        query, {"$unset": {"notes": "", "follow_up": "", "review_key": ""}})
    db.bookings.update_many({**query, "schedule": {"$exists": True}},
                            {"$set": {"schedule.$[].label": "Payment"}})
    # A payment reference may name them or their bank account.
    db.bookings.update_many({**query, "payments.reference": {"$exists": True}},
                            {"$unset": {"payments.$[].reference": ""}})
    return db.bookings.update_many(
        query,
        {
            "$set": {
                "customer_name": ERASED,
                "customer_phone": ERASED,
                "erased_at": datetime.now(timezone.utc),
            },
            "$unset": {"phone_key": "", "customer_email": ""},
        },
    ).modified_count
