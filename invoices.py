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


def invoice_wording(kind, paid, balance, gst=False):
    """The words for this kind of invoice, given the money held so far."""
    wording = dict(WORDING[kind])
    wording["tax_note"] = "This is not a tax invoice."
    if gst and kind == "invoice":
        wording["title"], wording["tax_note"] = "Tax invoice", ""
    if paid and kind == "proforma":
        wording["payment"] = "Awaiting confirmation."
    elif paid and balance:
        wording["payment"] = ("No payment has been taken online: pay the balance as "
                              "agreed with us on the phone.")
    elif paid:
        wording["payment"] = "Paid in full. No payment was taken online."
    return wording


METHOD_NAMES = {"upi": "UPI", "cash": "Cash", "bank": "Bank transfer", "card": "Card",
                "cheque": "Cheque"}


def payout_email(booking, entry, vendor, business):
    """What a vendor is told about money sent to them. Returns (subject, text, html).

    Nothing about who the family is: the booking ID is enough to match it.
    """
    from money import paid_to, vendor_shares  # money.py uses rupees() from here

    item = next(i for i in booking["items"] if i["vendor_id"] == vendor["_id"])
    share = vendor_shares(booking)[vendor["_id"]]
    paid = paid_to(booking, vendor["_id"])
    context = {
        "business": business,
        "vendor": printable_name(vendor.get("contact_name") or vendor["name"]),
        "rows": [
            ("Booking ID", booking["_id"]),
            ("Service", SERVICE_NAMES.get(vendor["category"], vendor["category"])),
            ("Date of work", f"{nice_day(item['service_date'])}, {booking['city']}"),
            ("Sent now", rupees(entry["amount"])),
            ("Sent on", f"{nice_day(entry['date'])}, {METHOD_NAMES[entry['method']]}"),
            *([("Reference", entry["reference"])] if entry.get("reference") else []),
            ("Your price", rupees(item["price"])),
            ("Our commission", rupees(item["price"] - share)),
            ("Your share", rupees(share)),
            ("Sent so far", rupees(paid)),
            ("Still to come", rupees(max(share - paid, 0))),
        ],
    }
    subject = f"{business['name']}: payment of {rupees(entry['amount'])} sent to you"
    return (subject, render_template("payout.txt", **context),
            render_template("payout.html", **context))


def request_email(booking, vendor, business):
    """A vendor is told of a new booking request. Returns (subject, text, html).

    Nothing about who the family is: they answer from their private link.
    """
    items = [i for i in booking["items"] if i["vendor_id"] == vendor["_id"]]
    rows = [("Booking ID", booking["_id"])]
    for item in items:
        rows.append(("Date of work", f"{nice_day(item['service_date'])}, {booking['city']}"))
        if item.get("package"):
            rows.append(("Package", item["package"]["name"]))
        rows.append(("Your price", rupees(item["price"])))
    context = {
        "business": business,
        "vendor": printable_name(vendor.get("contact_name") or vendor["name"]),
        "rows": rows,
    }
    subject = f"{business['name']}: new booking request for {nice_day(items[0]['service_date'])}"
    return (subject, render_template("request.txt", **context),
            render_template("request.html", **context))


def invoice_email(kind, booking, customer_name, business, site, number=None, dated=None,
                  money=None, colour="#6e1631", cancel_words=""):
    """`booking` is the public view of it. Returns (subject, text, html)."""
    paid = money["paid"] if money else 0
    balance = money["balance"] if money else booking["total"]
    gst = money.get("gst") if money else None
    wording = invoice_wording(kind, paid, balance, gst=bool(gst))
    entries = [e for e in money["payments"] if not e["voided"]] if money else []
    context = {
        "business": business,
        "booking": booking,
        "name": printable_name(customer_name),
        "title": wording["title"],
        "opening": wording["opening"],
        "payment": wording["payment"],
        "cancel_words": cancel_words,
        "confirm_by": nice_day(booking["confirm_by"])
        if kind == "proforma" and "confirm_by" in booking else "",
        "dated": nice_day(dated or today()),
        "number": number,
        "money": [
            {
                "label": f"{'Received' if e['kind'] == 'received' else 'Refunded'} "
                         f"{nice_day(e['date'])}, {METHOD_NAMES[e['method']]}",
                "amount": ("" if e["kind"] == "received" else "+ ") + rupees(e["amount"]),
            }
            for e in entries
        ],
        "balance": rupees(balance),
        "colour": colour,
        "tax_note": wording["tax_note"],
        "gst": gst and {
            **gst,
            "taxable": rupees(gst["taxable"]),
            "parts": [{"name": p["name"], "amount": rupees(p["amount"])} for p in gst["parts"]],
            "extra": gst["mode"] == "extra",
        },
        "payable": rupees(money["payable"] if money else booking["total"]),
        "discount": rupees(booking["discount"]) if booking.get("discount") else "",
        "plan": [
            {"label": f"{p['label']}, by {nice_day(p['due_date'])}",
             "amount": rupees(p["amount"]), "paid": not p["due"]}
            for p in (money or {}).get("schedule", [])
        ] if balance else [],
        "wedding": nice_day(booking["event_date"]),
        "total": rupees(booking["total"]),
        "link": f"{site}/#/booking/{booking['id']}",
        "lines": [
            {
                "vendor": item["vendor_name"],
                "service": SERVICE_NAMES.get(item["category"], item["category"])
                + (f", {item['package']['name']} package" if item.get("package") else ""),
                "day": nice_day(item["service_date"]),
                # the vendor's own price: the extras are listed under it
                "price": rupees(item["price"]
                                - sum(o["price"] for o in item.get("options", []))),
                "extras": [{"name": o["name"], "price": rupees(o["price"])}
                           for o in item.get("options", [])],
            }
            for item in booking["items"]
        ],
    }
    subject = f"{business['name']}: {wording['subject'].format(id=booking['id'])}"
    return (subject, render_template("invoice.txt", **context),
            render_template("invoice.html", **context))
