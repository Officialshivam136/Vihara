"""The email a family gets: their booking ID and an invoice.

Before the founder confirms, it is a pro forma invoice (what it would cost);
after, an invoice. Neither is a GST tax invoice, and no money is taken online.
"""

from datetime import date

from flask import render_template

from config import today
from mailer import printable_name

SERVICE_NAMES = {
    "photographer": "Photography",
    "caterer": "Catering",
    "decorator": "Decor",
    "venue": "Venue",
    "makeup": "Makeup",
    "entertainment": "Entertainment",
    "invites": "Invitations",
    "mehendi": "Mehendi",
    "honeymoon": "Honeymoon",
}

# Which email goes with each status. A cancelled booking gets none.
KIND_FOR_STATUS = {"pending": "proforma", "confirmed": "invoice", "completed": "invoice"}

WORDING = {
    "proforma": {
        "subject": "Your booking request {id}",
        "title": "Pro forma invoice",
        "opening": "We have your request. We will phone you to confirm it with each "
                   "vendor. Keep your booking ID for that call.",
        "payment": "Awaiting confirmation. Nothing has been paid.",
    },
    "invoice": {
        "subject": "Booking confirmed {id}",
        "title": "Invoice",
        "opening": "Your booking is confirmed.",
        "payment": "No payment has been taken online: pay as agreed with us on the phone.",
    },
}


def rupees(amount):
    """Indian grouping: 1234567 becomes "₹12,34,567"."""
    digits = str(amount)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        head, group = head[:-2], head[-2:]
        groups.insert(0, group)
    return "₹" + ",".join([*groups, tail])


def nice_day(value):
    day = date.fromisoformat(value)
    return f"{day.day} {day:%B %Y}"


def invoice_email(kind, booking, customer_name, business, site):
    """`booking` is the public view of it. Returns (subject, text, html)."""
    wording = WORDING[kind]
    context = {
        "business": business,
        "booking": booking,
        "name": printable_name(customer_name),
        "title": wording["title"],
        "opening": wording["opening"],
        "payment": wording["payment"],
        "confirm_by": nice_day(booking["confirm_by"])
        if kind == "proforma" and "confirm_by" in booking else "",
        "dated": nice_day(today()),
        "wedding": nice_day(booking["event_date"]),
        "total": rupees(booking["total"]),
        "link": f"{site}/#/booking/{booking['id']}",
        "lines": [
            {
                "vendor": item["vendor_name"],
                "service": SERVICE_NAMES.get(item["category"], item["category"]),
                "day": nice_day(item["service_date"]),
                "price": rupees(item["price"]),
            }
            for item in booking["items"]
        ],
    }
    subject = f"{business['name']}: {wording['subject'].format(id=booking['id'])}"
    return (subject, render_template("invoice.txt", **context),
            render_template("invoice.html", **context))
