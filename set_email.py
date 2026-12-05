"""Set up the email that sends families their booking ID and invoice.

    python set_email.py          asks, sends a test email, then saves to .env
    python set_email.py --off    stop sending email

With Gmail, use an "app password", not your normal password:
  1. Turn on 2-Step Verification for the Google account.
  2. Open https://myaccount.google.com/apppasswords and create one.
Type it here, in your own terminal. Restart the app afterwards.
"""

import argparse
import getpass
import os
from pathlib import Path

import mailer
from config import ROOT, load_env_file

NAMES = ("EMAIL_PROVIDER", "SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD")


def save(path, values, names=NAMES):
    """Replace the lines called `names`, leaving every other line of the file as it was."""
    path = Path(path)
    text = path.read_bytes().decode("utf-8-sig") if path.is_file() else ""
    newline = "\r\n" if "\r\n" in text else "\n"
    kept = [line for line in text.splitlines() if line.partition("=")[0].strip() not in names]
    kept += [f"{name}={value}" for name, value in values.items()]
    path.write_bytes((newline.join(kept) + newline).encode("utf-8"))


def send_test(host, port, username, password, business_name):
    """One email to the sender, to prove the settings work. Raises MailError."""
    sender = mailer.SmtpSender(host, port, username, password)
    mailer.Mailer(sender, username, business_name).send(
        username,
        f"{business_name}: email is set up",
        "This is a test. Families will receive their booking ID and invoice from here.",
        "<p>This is a test. Families will receive their booking ID and invoice from here.</p>",
    )


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--off", action="store_true", help="stop sending email")
    parser.add_argument("--host", default=mailer.GMAIL_HOST, help="mail server (default Gmail)")
    parser.add_argument("--port", type=int, default=587)
    parser.add_argument("--env", default=ROOT / ".env", help="the settings file to change")
    options = parser.parse_args(arguments)

    if options.off:
        save(options.env, {"EMAIL_PROVIDER": "off"})
        print("Email is off. Restart the app.")
        return

    load_env_file()
    business = os.environ.get("BUSINESS_NAME", "").strip() or "Vihara"
    username = input("Email address to send from: ").strip()
    if not mailer.is_address(username):
        raise SystemExit("That is not an email address. Nothing was changed.")
    password = getpass.getpass("App password (not shown as you type): ").strip()
    if options.host == mailer.GMAIL_HOST:
        password = password.replace(" ", "")
    if not password:
        raise SystemExit("No password. Nothing was changed.")

    print("Sending a test email to that address...")
    try:
        send_test(options.host, options.port, username, password, business)
    except mailer.MailError as error:
        raise SystemExit(f"It was not sent ({error}). Nothing was changed.\n"
                         "With Gmail, check that you used an app password.") from None
    save(options.env, {
        "EMAIL_PROVIDER": "smtp",
        "SMTP_HOST": options.host,
        "SMTP_PORT": options.port,
        "SMTP_USERNAME": username,
        "SMTP_PASSWORD": password,
    })
    print("Sent and saved. Look in that inbox (and spam), then restart the app.")


if __name__ == "__main__":
    main()
