"""Builders shared by the test files."""

from datetime import date, datetime, timedelta, timezone

from app import today


def in_days(days):
    return (date.fromisoformat(today()) + timedelta(days=days)).isoformat()


def booking(booking_id, vendor_id, status="pending", **changes):
    """A valid booking document with one item. Override any field in changes."""
    base = {
        "_id": booking_id,
        "customer_name": "Test Family",
        "customer_phone": "0000000000",
        "city": "Delhi",
        "event_date": "2030-02-10",
        "status": status,
        "active": status != "cancelled",
        "total": 50000,
        "commission": 5000,
        "created_at": datetime.now(timezone.utc),
        "items": [item(vendor_id)],
    }
    return {**base, **changes}


def item(vendor_id, service_date="2030-02-10"):
    return {"vendor_id": vendor_id, "service_date": service_date, "price": 50000}
