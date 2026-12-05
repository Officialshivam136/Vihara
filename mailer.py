"""Email to families: the booking ID and invoice.

Set EMAIL_PROVIDER to:
  smtp     send through a mail server, e.g. Gmail (see set_email.py)
  console  test mode on this computer: the email is printed in the server window
  off      send nothing (the default)

Passwords are read from the environment only and are never logged.
"""

import os
import re
import smtplib
import ssl
import sys
import unicodedata
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from config import whole_number

GMAIL_HOST = "smtp.gmail.com"
TIMEOUT_SECONDS = 15
# Deliberately plain: one address, no names, quotes, spaces or line breaks.
ADDRESS = re.compile(r"[A-Za-z0-9_%+'-]+(\.[A-Za-z0-9_%+'-]+)*"
                     r"@([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")


class MailError(Exception):
    """The email could not be handed to the mail server."""


def is_address(value):
    return len(value) <= 254 and ADDRESS.fullmatch(value) is not None


def inbox_of(address):
    """Different spellings of one inbox, as one, for counting what we send it."""
    local, _, domain = address.lower().rpartition("@")
    local = local.partition("+")[0]  # name+anything reaches name
    if domain in ("gmail.com", "googlemail.com"):  # Gmail ignores dots
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def printable_name(name):
    """The family's name, if it is only a name.

    Anyone can type anything into a booking and give someone else's address, so a
    web address or a message must not travel in an email from us.
    """
    if not name or len(name) > 60:
        return ""
    for position, char in enumerate(name):
        if unicodedata.category(char)[0] in "LM" or char in " '-‌‍":
            continue
        # "R. K. Sharma" is a name; "evil.example" is a link.
        if char == "." and name[position + 1:position + 2] in ("", " "):
            continue
        return ""
    return name


class SmtpSender:
    def __init__(self, host, port, username, password, factory=None):
        self.host, self.port = host, port
        self.username, self.password = username, password
        # Port 465 is encrypted from the start; others switch with STARTTLS.
        self.factory = factory or (smtplib.SMTP_SSL if port == 465 else smtplib.SMTP)

    def send(self, message):
        context = ssl.create_default_context()  # checks the server's certificate
        try:
            options = {"timeout": TIMEOUT_SECONDS}
            if self.port == 465:
                options["context"] = context
            with self.factory(self.host, self.port, **options) as server:
                if self.port != 465:
                    server.starttls(context=context)  # before the password is sent
                server.login(self.username, self.password)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as error:
            # The error's own text can quote the address, so keep only its kind.
            raise MailError(type(error).__name__) from None


class ConsoleSender:
    def __init__(self, show):
        self.show = show

    def send(self, message):
        text = message.get_body(preferencelist=("plain",)).get_content()
        shown = f"--- email to {message['To']}: {message['Subject']}\n{text}---"
        # An old Windows console cannot show every character, such as the rupee sign.
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        self.show(shown.encode(encoding, "replace").decode(encoding))


class Mailer:
    def __init__(self, sender, from_address, from_name, daily_limit=200):
        self.sender = sender
        self.from_address = from_address
        self.from_name = from_name
        self.daily_limit = daily_limit

    def send(self, to, subject, text, html):
        message = EmailMessage()  # refuses line breaks in any header
        message["From"] = formataddr((self.from_name, self.from_address))
        message["To"] = to
        message["Subject"] = subject
        # Mail without these looks like spam. The domain is given so that this
        # computer's own name is not put in the message.
        message["Date"] = formatdate(usegmt=True)
        message["Message-ID"] = make_msgid(domain=self.from_address.rpartition("@")[2])
        message.set_content(text)
        message.add_alternative(html, subtype="html")
        self.sender.send(message)


def from_env(online, business_name):
    """The mailer the settings ask for, or None to send nothing."""
    provider = os.environ.get("EMAIL_PROVIDER", "").strip().lower()
    if provider in ("", "off"):
        return None
    limit = whole_number("EMAIL_DAILY_LIMIT", 200, minimum=1)
    if provider == "console":
        if online:
            raise ValueError("EMAIL_PROVIDER=console shows emails in the log: "
                             "it is only for testing on this computer")
        sender = ConsoleSender(show=lambda text: print(text, flush=True))
        return Mailer(sender, "bookings@localhost.invalid", business_name, limit)
    if provider != "smtp":
        raise ValueError("EMAIL_PROVIDER must be smtp, console or off")

    host = os.environ.get("SMTP_HOST", "").strip() or GMAIL_HOST
    port = whole_number("SMTP_PORT", 587, minimum=1)
    username = os.environ.get("SMTP_USERNAME", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    if host == GMAIL_HOST:
        password = password.replace(" ", "")  # Google shows app passwords in groups
    if not username or not password:
        raise ValueError("EMAIL_PROVIDER=smtp also needs SMTP_USERNAME and SMTP_PASSWORD "
                         "(run set_email.py)")
    from_address = os.environ.get("MAIL_FROM", "").strip() or username
    if not is_address(from_address):
        raise ValueError("MAIL_FROM (or SMTP_USERNAME) must be an email address")
    return Mailer(SmtpSender(host, port, username, password), from_address, business_name, limit)
