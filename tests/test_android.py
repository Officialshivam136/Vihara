"""The Android APK wrapper: which servers it will talk to, and what it asks for."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ANDROID = Path(__file__).resolve().parent.parent / "android"

spec = importlib.util.spec_from_file_location("build_apk", ANDROID / "build_apk.py")
build_apk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_apk)

HARNESS = """
import com.weddingbundle.ServerAddress;

public class Harness {
    public static void main(String[] args) {
        if (args[0].equals("clean")) {
            System.out.print(ServerAddress.clean(args[1]));
        } else {
            System.out.print(ServerAddress.sameServer(args[1], args[2]));
        }
    }
}
"""


@pytest.fixture(scope="module")
def java(tmp_path_factory):
    javac, runner = build_apk.java_tool("javac"), shutil.which("java")
    if not javac or not runner:
        pytest.skip("Java is not installed")
    folder = tmp_path_factory.mktemp("java")
    (folder / "Harness.java").write_text(HARNESS, encoding="utf-8")
    subprocess.run(
        [javac, "-d", str(folder), str(folder / "Harness.java"),
         str(ANDROID / "src" / "com" / "weddingbundle" / "ServerAddress.java")],
        check=True, capture_output=True,
    )

    def ask(*args):
        return subprocess.run([runner, "-cp", str(folder), "Harness", *args],
                              check=True, capture_output=True, text=True).stdout

    return ask


@pytest.mark.parametrize("typed, expected", [
    ("https://example.com", "https://example.com"),
    ("example.com", "https://example.com"),
    ("  HTTPS://Example.COM/app?x=1#y ", "https://example.com"),
    ("https://example.com:8443/", "https://example.com:8443"),
    ("localhost:5000", "http://localhost:5000"),
    ("127.0.0.1:5000/admin", "http://127.0.0.1:5000"),
    ("localhost.example.com", "https://localhost.example.com"),
])
def test_accepted_addresses(java, typed, expected):
    assert java("clean", typed) == expected


@pytest.mark.parametrize("typed", [
    "   ", "http://example.com","http://192.168.1.5:5000", "http://localhost.example.com",
    "http://localhost@example.com", "https://example.com@evil.example", "ftp://example.com",
    "file:///sdcard/page.html", "javascript:alert(1)", "https://", "https://exa mple.com",
    "https://example.com:99999",
])
def test_refused_addresses(java, typed):
    assert java("clean", typed) == "null"


@pytest.mark.parametrize("link, same", [
    ("https://example.com/privacy", True),
    ("https://EXAMPLE.com:443/app#vendors", True),
    ("http://example.com/app", False),
    ("https://example.com:444/app", False),
    ("https://example.com.evil.example/app", False),
    ("https://sub.example.com/app", False),
    ("https://example.com@evil.example/app", False),
    ("https://evil.example/?u=https://example.com", False),
    ("tel:+919876543210", False),
])
def test_only_the_server_stays_inside_the_app(java, link, same):
    assert java("sameServer", "https://example.com", link) == ("true" if same else "false")


@pytest.mark.parametrize("app", build_apk.APPS.values(), ids=list(build_apk.APPS))
def test_the_app_asks_for_internet_and_nothing_else(app):
    manifest = build_apk.manifest(app, 1, False)

    assert manifest.count("<uses-permission") == 1
    assert 'android.permission.INTERNET' in manifest
    assert 'android:allowBackup="false"' in manifest
    assert 'android:debuggable="false"' in manifest


def test_plain_http_is_only_allowed_to_the_phone_itself():
    assert '<base-config cleartextTrafficPermitted="false" />' in build_apk.NETWORK
    assert build_apk.NETWORK.count("<domain ") == 2
    assert ">localhost<" in build_apk.NETWORK and ">127.0.0.1<" in build_apk.NETWORK


def test_the_two_apps_can_be_installed_side_by_side():
    family, admin = build_apk.APPS["family"], build_apk.APPS["admin"]

    assert family["id"] != admin["id"]
    assert (family["path"], admin["path"]) == ("/app", "/admin")


def test_the_pages_get_no_bridge_into_the_phone():
    source = (ANDROID / "src" / "com" / "weddingbundle" / "MainActivity.java").read_text("utf-8")

    assert "addJavascriptInterface" not in source
    assert "handler.proceed" not in source
