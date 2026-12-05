"""Settings shared by the app and the command-line tools."""

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent

# "Today" is the date in India, wherever the server runs.
IST = timezone(timedelta(hours=5, minutes=30))


def today():
    return datetime.now(IST).date().isoformat()


def parse_day(value):
    """For command-line options: a "YYYY-MM-DD" date."""
    return date.fromisoformat(value).isoformat()


def env_file_values():
    """The NAME=value lines of .env (never committed: it holds passwords)."""
    path = Path(os.environ.get("WEDDINGBUNDLE_ENV_FILE", ROOT / ".env"))
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.strip().partition("=")
        if separator and not name.startswith("#"):
            values[name.strip()] = value.strip()
    return values


def load_env_file():
    """Put the settings from .env into the environment.

    Variables already set in the environment win. Only the entry points call
    this, so tests never pick up the app's own database or admin key.
    """
    for name, value in env_file_values().items():
        os.environ.setdefault(name, value)


def test_uri():
    """Where tests create their throwaway databases. Only this is read from .env."""
    return (os.environ.get("TEST_MONGODB_URI")
            or env_file_values().get("TEST_MONGODB_URI")
            or "mongodb://localhost:27017")


def data_home():
    """Folder outside the project for the database files and backups."""
    if os.environ.get("WEDDINGBUNDLE_HOME"):
        return Path(os.environ["WEDDINGBUNDLE_HOME"])
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    return Path(base) / "WeddingBundle"


def whole_number(name, default, minimum=0):
    """A setting that must be a whole number, e.g. a limit or a number of days."""
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    if not value.isdigit() or int(value) < minimum:
        raise ValueError(f"{name} must be a whole number, at least {minimum}")
    return int(value)
