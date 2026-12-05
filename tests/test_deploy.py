"""What running on Vercel relies on."""

import ast
import json
import shutil
import subprocess
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import create_app
from security import SharedRateLimiter

ROOT = Path(__file__).resolve().parent.parent
KEY = "k" * 20


def test_limits_are_shared_between_copies_of_the_app(db):
    one = SharedRateLimiter(db.rate_limits, "secret")
    two = SharedRateLimiter(db.rate_limits, "secret")
    key = ("wrong-key", "203.0.113.9")

    assert [one.take(key, 3, 60), two.take(key, 3, 60), one.take(key, 3, 60)] == [True] * 3
    assert two.take(key, 3, 60) is False
    one.give_back(key)
    assert two.take(key, 3, 60) is True


def test_shared_limits_forget_after_the_window(db):
    now = [datetime.now(timezone.utc)]
    limiter = SharedRateLimiter(db.rate_limits, "secret", clock=lambda: now[0])
    assert limiter.take(("a",), 1, 60)
    assert not limiter.take(("a",), 1, 60)

    now[0] += timedelta(seconds=61)

    assert limiter.take(("a",), 1, 60)


def test_requests_arriving_together_cannot_pass_a_limit(db):
    limiter = SharedRateLimiter(db.rate_limits, "secret")

    with ThreadPoolExecutor(max_workers=20) as pool:
        allowed = list(pool.map(lambda _: limiter.take(("b",), 5, 60), range(40)))

    assert sum(allowed) == 5


def test_no_address_or_phone_is_stored_and_records_expire(db):
    limiter = SharedRateLimiter(db.rate_limits, "secret")
    limiter.take(("code-phone", "+919876543210"), 3, 60)

    assert "9876543210" not in str(list(db.rate_limits.find()))
    indexes = db.rate_limits.index_information().values()
    assert any(index.get("expireAfterSeconds") == 0 for index in indexes)


def test_wrong_admin_keys_are_counted_across_copies(db, monkeypatch):
    monkeypatch.setenv("SHARED_LIMITS", "1")
    copies = [create_app(db, admin_key=KEY).test_client() for _ in range(2)]

    codes = [copies[i % 2].get("/api/admin/bookings", headers={"X-Admin-Key": "x"}).status_code
             for i in range(12)]

    assert codes == [401] * 10 + [429] * 2


def test_static_files_are_served_and_nothing_outside_them(db):
    client = create_app(db).test_client()

    assert client.get("/static/style.css").status_code == 200
    for path in ("/static/../app.py", "/static/%2e%2e/app.py", "/static/..%2f.env",
                 "/app.py", "/.env"):
        assert client.get(path).status_code in (308, 404), path


def local_imports(path, seen):
    """The project's own modules that this file needs, directly or indirectly."""
    if path in seen:
        return seen
    seen.add(path)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            module = ROOT / f"{name.split('.')[0]}.py"
            if module.is_file():
                local_imports(module, seen)
    return seen


def test_only_the_running_app_is_uploaded(tmp_path):
    """.vercelignore follows .gitignore rules, so let git apply them."""
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    shutil.copyfile(ROOT / ".vercelignore", tmp_path / ".gitignore")
    needed = {p.name for p in local_imports(ROOT / "vercel_entry.py", set())}
    wanted = needed | {"pyproject.toml", "requirements.txt", "vercel.json",
                       ".python-version", "static/index.html", "templates/privacy.html"}
    private = {".env", "ddd.pdf", "QA_REPORT.md", "SECURITY.md", "mongo_local.py",
               "tests/conftest.py", "android/build_apk.py", "backup.py",
               "local_mongo_27017/logins.py", "seed/vendors.json", "document.md",
               "vendors_template.csv", "my_vendors.csv"}
    for name in wanted | private:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    listed = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"],
                            cwd=tmp_path, check=True, capture_output=True, text=True)

    assert set(listed.stdout.splitlines()) - {".gitignore"} == wanted


def test_vercel_installs_the_versions_we_test():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pinned = (ROOT / "requirements.txt").read_text(encoding="utf-8").split()

    assert set(project["project"]["dependencies"]) <= set(pinned)
    assert project["tool"]["vercel"]["entrypoint"] == "vercel_entry:app"


def test_vercel_is_told_to_run_the_app():
    """Without this a new Vercel project publishes the folder as plain files,
    source code included, and the app does not run (seen 2026-12-05)."""
    settings = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))

    assert settings["framework"] == "flask"

