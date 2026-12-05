"""Build the two Android APKs (family and admin) without Android Studio.

    python android/build_apk.py                          the app asks for the server
    python android/build_apk.py --server https://x.com   that address built in
    python android/build_apk.py --version 2              for an update: raise this

Needs the Android SDK (build-tools and a platform) and a Java JDK. The APKs go to
android/dist. The signing key is kept outside the project, in
%LOCALAPPDATA%\\WeddingBundle\\android-signing: back it up, because an update has to
be signed with the same key.
"""

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from config import data_home

PACKAGE = "com.weddingbundle"
MIN_SDK, TARGET_SDK = 24, 34  # Android 7.0 and newer

APPS = {
    "family": {"id": f"{PACKAGE}.family", "name": "Vihara", "path": "/app",
               "colour": "#6e1631", "icon": "app", "file": "vihara.apk"},
    "admin": {"id": f"{PACKAGE}.admin", "name": "Vihara Admin", "path": "/admin",
              "colour": "#241a22", "icon": "admin", "file": "vihara-admin.apk"},
}


def manifest(app, version, debug):
    return f'''<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="{app["id"]}" android:versionCode="{version}" android:versionName="1.{version - 1}">
  <uses-sdk android:minSdkVersion="{MIN_SDK}" android:targetSdkVersion="{TARGET_SDK}" />
  <uses-permission android:name="android.permission.INTERNET" />
  <application android:label="@string/app_name" android:icon="@mipmap/ic_launcher"
      android:theme="@style/AppTheme" android:allowBackup="false"
      android:fullBackupContent="false" android:debuggable="{"true" if debug else "false"}"
      android:networkSecurityConfig="@xml/network_security_config">
    <activity android:name="{PACKAGE}.MainActivity" android:exported="true"
        android:launchMode="singleTask" android:windowSoftInputMode="adjustResize"
        android:configChanges="orientation|screenSize|smallestScreenSize|screenLayout|keyboardHidden|uiMode">
      <intent-filter>
        <action android:name="android.intent.action.MAIN" />
        <category android:name="android.intent.category.LAUNCHER" />
      </intent-filter>
      <meta-data android:name="android.app.shortcuts" android:resource="@xml/shortcuts" />
    </activity>
  </application>
</manifest>
'''


# Plain HTTP only to the phone itself (a USB cable); everything else must be HTTPS.
NETWORK = '''<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
  <base-config cleartextTrafficPermitted="false" />
  <domain-config cleartextTrafficPermitted="true">
    <domain includeSubdomains="false">localhost</domain>
    <domain includeSubdomains="false">127.0.0.1</domain>
  </domain-config>
</network-security-config>
'''


def resources(folder, app, server):
    def write(name, text):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    strings = {
        "app_name": app["name"],
        "start_path": app["path"],
        "default_server": server,
        "help": "Enter the address of your Vihara server. To change it later, "
                "press and hold the app icon.",
        "hint": "https://your-domain",
        "connect": "Connect",
        "change_server": "Change server",
        "bad_address": "That address cannot be used. It must start with https:// "
                       "(or be localhost over a USB cable).",
        "unreachable": "Could not reach the server. Check your connection and the "
                       "address, then press Connect.",
        "refused": "The server did not accept the request. Check the address.",
        "bad_certificate": "The connection is not secure, so it was stopped.",
    }

    def value(text):  # Android reads backslashes, quotes and a leading @ or ? specially
        text = text.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"')
        return escape("\\" + text if text[:1] in ("@", "?") else text)

    write("values/strings.xml", "<resources>\n" + "".join(
        f'  <string name="{key}">{value(text)}</string>\n' for key, text in strings.items()
    ) + "</resources>\n")
    write("values/colors.xml", f'<resources><color name="brand">{app["colour"]}</color></resources>\n')
    write("values/styles.xml", '''<resources>
  <style name="AppTheme" parent="@android:style/Theme.Material.Light.NoActionBar">
    <item name="android:statusBarColor">@color/brand</item>
    <item name="android:colorAccent">@color/brand</item>
  </style>
</resources>
''')
    write("xml/network_security_config.xml", NETWORK)
    write("xml/shortcuts.xml", f'''<shortcuts xmlns:android="http://schemas.android.com/apk/res/android">
  <shortcut android:shortcutId="change_server" android:enabled="true"
      android:icon="@mipmap/ic_launcher" android:shortcutShortLabel="@string/change_server">
    <intent android:action="{PACKAGE}.CHANGE_SERVER" android:targetPackage="{app["id"]}"
        android:targetClass="{PACKAGE}.MainActivity" />
  </shortcut>
</shortcuts>
''')
    write("mipmap-anydpi-v26/ic_launcher.xml", '''<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
  <background android:drawable="@color/brand" />
  <foreground android:drawable="@drawable/icon_full" />
</adaptive-icon>
''')
    icons = ROOT / "static" / "icons"
    for size, target in ((192, "mipmap-xxxhdpi/ic_launcher.png"),
                         (512, "drawable-nodpi/icon_full.png")):
        (folder / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icons / f'{app["icon"]}-{size}.png', folder / target)


def newest(folder, pattern):
    def numbers(path):
        return [int(n) for n in re.findall(r"\d+", path.name)]

    found = sorted((p for p in folder.glob(pattern) if p.is_dir()), key=numbers)
    if not found:
        raise SystemExit(f"Nothing matching {pattern} in {folder}")
    return found[-1]


def java_tool(name):
    """javac or keytool: from JAVA_HOME, the PATH, or beside the real javac."""
    exe = name + (".exe" if os.name == "nt" else "")
    folders = []
    if os.environ.get("JAVA_HOME"):
        folders.append(Path(os.environ["JAVA_HOME"]) / "bin")
    if shutil.which(name):
        return shutil.which(name)
    # Oracle's installer puts only some tools on the PATH
    folders += sorted(Path(os.environ.get("ProgramFiles", "")).glob("Java/jdk*/bin"), reverse=True)
    return next((str(f / exe) for f in folders if (f / exe).is_file()), None)


def tools():
    sdk = Path(os.environ.get("ANDROID_HOME")
               or Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk")
    if not sdk.is_dir():
        raise SystemExit("Android SDK not found. Set ANDROID_HOME.")
    build = newest(sdk / "build-tools", "34.*")
    exe, bat = (".exe", ".bat") if os.name == "nt" else ("", "")
    found = {
        "jar": sdk / "platforms" / f"android-{TARGET_SDK}" / "android.jar",
        "aapt2": build / f"aapt2{exe}",
        "d8": build / f"d8{bat}",
        "zipalign": build / f"zipalign{exe}",
        "apksigner": build / f"apksigner{bat}",
        "javac": java_tool("javac"),
        "keytool": java_tool("keytool"),
    }
    missing = [name for name, path in found.items() if not path or not Path(path).exists()]
    if missing:
        raise SystemExit(f"Missing tools: {', '.join(missing)}")
    return {name: str(path) for name, path in found.items()}


def run(*command, **options):
    done = subprocess.run(command, capture_output=True, text=True, **options)
    if done.returncode:
        raise SystemExit(f"{Path(command[0]).name} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def signing_key(tool, folder):
    """Make the signing key once. Passwords go through the environment, not the command line."""
    key, password_file = folder / "weddingbundle.p12", folder / "password.txt"
    if key.is_file() != password_file.is_file():
        raise SystemExit(f"{folder} is incomplete: restore both files from your backup.")
    if not key.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        password = secrets.token_urlsafe(24)
        run(tool["keytool"], "-genkeypair", "-keystore", str(key), "-storetype", "PKCS12",
            "-alias", "weddingbundle", "-keyalg", "RSA", "-keysize", "3072",
            "-validity", "10000", "-dname", "CN=Vihara", "-storepass:env", "WB_KEY_PASSWORD",
            env={**os.environ, "WB_KEY_PASSWORD": password})
        password_file.write_text(password, encoding="utf-8")
        print(f"New signing key made in {folder}. Back that folder up.")
    return key, password_file.read_text(encoding="utf-8").strip()


def build(tool, app, key, password, out, server="", version=1, debug=False):
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        resources(work / "res", app, server)
        (work / "AndroidManifest.xml").write_text(manifest(app, version, debug), encoding="utf-8")
        run(tool["aapt2"], "compile", "--dir", str(work / "res"), "-o", str(work / "res.zip"))
        run(tool["aapt2"], "link", "-o", str(work / "unsigned.apk"), "-I", tool["jar"],
            "--manifest", str(work / "AndroidManifest.xml"), "--java", str(work / "gen"),
            "--custom-package", PACKAGE, str(work / "res.zip"))
        sources = [*(HERE / "src").rglob("*.java"), *(work / "gen").rglob("*.java")]
        run(tool["javac"], "--release", "11", "-encoding", "utf-8", "-classpath", tool["jar"],
            "-d", str(work / "classes"), *map(str, sources))
        (work / "dex").mkdir()
        run(tool["d8"], "--release", "--min-api", str(MIN_SDK), "--lib", tool["jar"],
            "--output", str(work / "dex"), *map(str, (work / "classes").rglob("*.class")))
        with zipfile.ZipFile(work / "unsigned.apk", "a", zipfile.ZIP_DEFLATED) as apk:
            apk.write(work / "dex" / "classes.dex", "classes.dex")
        run(tool["zipalign"], "-f", "-p", "4", str(work / "unsigned.apk"), str(work / "aligned.apk"))
        out.parent.mkdir(parents=True, exist_ok=True)
        run(tool["apksigner"], "sign", "--ks", str(key), "--ks-key-alias", "weddingbundle",
            "--ks-pass", "env:WB_KEY_PASSWORD", "--v4-signing-enabled", "false",
            "--out", str(out), str(work / "aligned.apk"),
            env={**os.environ, "WB_KEY_PASSWORD": password})
        run(tool["apksigner"], "verify", str(out))
    return out


def main():
    parser = argparse.ArgumentParser(description="Build the Android APKs")
    parser.add_argument("--server", default="", help="https://your-domain to build in")
    parser.add_argument("--version", type=int, default=1, help="raise for each update")
    parser.add_argument("--debug", action="store_true", help="for testing only")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    options = parser.parse_args()
    if options.server and not re.fullmatch(
            r"https://[A-Za-z0-9.-]+(:\d{1,5})?|http://(localhost|127\.0\.0\.1)(:\d{1,5})?",
            options.server):
        parser.error("--server must be https://your-domain (no path)")
    if options.version < 1:
        parser.error("--version starts at 1")
    tool = tools()
    key, password = signing_key(tool, data_home() / "android-signing")
    for app in APPS.values():
        out = build(tool, app, key, password, options.out / app["file"],
                    options.server, options.version, options.debug)
        print(f"Built {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
