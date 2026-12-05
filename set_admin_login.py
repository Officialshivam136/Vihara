"""Choose the username and password for the admin page, and save them in .env.

    python set_admin_login.py                asks for both
    python set_admin_login.py --generate     makes a password and writes it to a file

Only a one-way hash of the password goes into .env. Restart the app afterwards.
"""

import argparse
import getpass
import re
import secrets
from pathlib import Path

from config import ROOT, data_home
from security import MIN_PASSWORD_LENGTH, hash_password

# No letters or digits that are easily mistaken for each other.
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def random_password():
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))


def check(username, password):
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", username):
        raise SystemExit("The username needs 3 to 40 letters, digits, dots, - or _.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")


def save(path, username, password):
    """Set the two lines, leaving every other line of the file as it was."""
    path = Path(path)
    text = path.read_bytes().decode("utf-8-sig") if path.is_file() else ""
    newline = "\r\n" if "\r\n" in text else "\n"
    names = ("ADMIN_USERNAME", "ADMIN_PASSWORD_HASH")
    kept = [line for line in text.splitlines() if line.partition("=")[0].strip() not in names]
    kept += [f"ADMIN_USERNAME={username}", f"ADMIN_PASSWORD_HASH={hash_password(password)}"]
    path.write_bytes((newline.join(kept) + newline).encode("utf-8"))


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--generate", action="store_true", help="make a password for me")
    parser.add_argument("--username", help="default with --generate: admin")
    parser.add_argument("--env", default=ROOT / ".env", help="the settings file to change")
    options = parser.parse_args(arguments)

    if options.generate:
        username, password = options.username or "admin", random_password()
        check(username, password)
        note = data_home() / "admin-login.txt"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"Vihara admin\nUsername: {username}\nPassword: {password}\n\n"
                        "Save these in a password manager, then delete this file.\n",
                        encoding="utf-8")
        save(options.env, username, password)
        print(f"Saved. The username and password are in:\n  {note}")
    else:
        username = options.username or input("Username: ").strip()
        password = getpass.getpass("Password (not shown as you type): ")
        check(username, password)
        if getpass.getpass("Password again: ") != password:
            raise SystemExit("The two passwords differ. Nothing was changed.")
        save(options.env, username, password)
        print("Saved.")
    print("Restart the app for the change to take effect.")


if __name__ == "__main__":
    main()
