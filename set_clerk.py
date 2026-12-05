"""Set up optional sign-in for families (Clerk).

    python set_clerk.py          asks for the two keys, checks them, saves to .env
    python set_clerk.py --off    remove them: no sign-in anywhere

Get the keys from https://dashboard.clerk.com, on the "API keys" page. Type them
here, in your own terminal: never put the secret key in chat, git or a screenshot.
Restart the app afterwards.
"""

import argparse
import getpass
import json
import os
import urllib.request

import accounts
import set_email
from config import ROOT, load_env_file

NAMES = ("CLERK_PUBLISHABLE_KEY", "CLERK_SECRET_KEY")


def public_keys(host):
    request = urllib.request.Request(f"https://{host}/.well-known/jwks.json",
                                     headers=accounts.AGENT)
    with urllib.request.urlopen(request, timeout=accounts.TIMEOUT) as response:
        return json.load(response)


def check(publishable_key, secret_key, ask=accounts.ask_clerk, published=public_keys):
    """Both keys work and belong to the same Clerk application. Raises ValueError."""
    service = accounts.Accounts(publishable_key, secret_key)
    try:
        ours = {key["kid"] for key in ask("/jwks", secret_key)["keys"]}
    except (accounts.ClerkDown, KeyError, TypeError) as error:
        raise ValueError(f"Clerk did not accept the secret key ({error})") from None
    try:
        theirs = {key["kid"] for key in published(service.host)["keys"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError("Clerk was not found at the address in the publishable key "
                         f"({type(error).__name__})") from None
    if not ours & theirs:
        raise ValueError("the two keys belong to different Clerk applications")
    return service


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--off", action="store_true", help="remove the keys")
    parser.add_argument("--env", default=ROOT / ".env", help="the settings file to change")
    options = parser.parse_args(arguments)

    if options.off:
        set_email.save(options.env, {}, NAMES)
        print("Sign-in is off. Restart the app.")
        return

    publishable = input("Publishable key (starts pk_): ").strip()
    secret = getpass.getpass("Secret key (starts sk_, not shown as you type): ").strip()
    print("Checking them with Clerk...")
    try:
        service = check(publishable, secret)
    except ValueError as error:
        raise SystemExit(f"{error}. Nothing was changed.") from None
    set_email.save(options.env, {"CLERK_PUBLISHABLE_KEY": publishable,
                                 "CLERK_SECRET_KEY": secret}, NAMES)
    print("Saved. Restart the app, then open /account.")
    if service.testing:
        print("These are development keys: fine for testing, limited to 100 users.")
    load_env_file()
    if os.environ.get("EMAIL_PROVIDER", "").strip() not in ("smtp", "console"):
        print("Email is not set up. Run set_email.py first, or the app will not start.")


if __name__ == "__main__":
    main()
