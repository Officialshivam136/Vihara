"""Shared fixtures. Tests need a running MongoDB server.

Each test gets its own throwaway database, which is dropped afterwards, so the
development database is never touched.
"""

import uuid

import pytest

import config
import db as database
from app import create_app


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    """Settings in the developer's shell must not change test results."""
    monkeypatch.delenv("ADMIN_KEY", raising=False)
    monkeypatch.delenv("COMMISSION_PERCENT", raising=False)
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    for name in ("PENDING_EXPIRY_DAYS", "RETENTION_MONTHS", "PENDING_PER_PHONE",
                 "BUSINESS_NAME", "OTP_SECRET", "OTP_COUNTRY_CODES", "OTP_DAILY_LIMIT", "OTP_CHANNELS",
                 "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_VERIFY_SERVICE_SID",
                 "SHARED_LIMITS", "VERCEL", "ADMIN_USERNAME", "ADMIN_PASSWORD_HASH",
                 "CLERK_PUBLISHABLE_KEY", "CLERK_SECRET_KEY",
                 "EMAIL_PROVIDER", "EMAIL_DAILY_LIMIT", "SMTP_HOST", "SMTP_PORT",
                 "SMTP_USERNAME", "SMTP_PASSWORD", "MAIL_FROM", "SITE_URL",
                 "CRON_SECRET", "WHATSAPP_PROVIDER", "TWILIO_WHATSAPP_FROM",
                 "TWILIO_TEMPLATE_PAYMENT", "TWILIO_TEMPLATE_WEDDING", "ADMIN_PHONE"):
        monkeypatch.delenv(name, raising=False)
    # No phone check unless a test asks for one (tests/test_otp.py).
    monkeypatch.setenv("OTP_PROVIDER", "off")
    # High, so only the tests about limits ever reach one.
    monkeypatch.setenv("BOOKINGS_PER_HOUR", "1000")
    monkeypatch.setenv("PRIVACY_CONTACT", "privacy@example.test")


@pytest.fixture
def db():
    name = f"wedding_bundle_test_{uuid.uuid4().hex}"
    test_db = database.get_database(config.test_uri(), name)
    database.init_db(test_db)
    yield test_db
    test_db.client.drop_database(test_db.name)
    test_db.client.close()


@pytest.fixture
def client(db):
    return create_app(db).test_client()
