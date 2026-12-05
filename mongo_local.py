"""A password-protected MongoDB used only by this app, on this computer.

    python mongo_local.py setup    once: create it, its logins and .env
    python mongo_local.py start    after every restart of the computer
    python mongo_local.py stop
    python mongo_local.py status

Other MongoDB servers on this computer are not changed. Database files live
outside the project, in %LOCALAPPDATA%\\WeddingBundle.
"""

import glob
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import PyMongoError

import db as database
from config import ROOT, data_home

APP_DB = database.DEFAULT_DB_NAME
APP_USER = "wb_app"
ADMIN_USER = "wb_admin"
PORT = int(os.environ.get("WEDDINGBUNDLE_MONGO_PORT", "27018"))
OLD_SERVER = os.environ.get("WEDDINGBUNDLE_COPY_FROM", database.DEFAULT_URI)


def paths():
    home = data_home()
    return home / "mongo-data", home / "mongod.log", home / "mongo-admin.json"


def env_file():
    return Path(os.environ.get("WEDDINGBUNDLE_ENV_FILE", ROOT / ".env"))


def find_mongod():
    found = shutil.which("mongod")
    if found:
        return found
    installed = sorted(glob.glob(r"C:\Program Files\MongoDB\Server\*\bin\mongod.exe"))
    if not installed:
        raise SystemExit("mongod was not found. Install MongoDB Community Server.")
    return installed[-1]


def connect(user=None, password=None, auth_db="admin", timeout=2000):
    login = {"username": user, "password": password, "authSource": auth_db}
    return MongoClient(
        "127.0.0.1", PORT, serverSelectionTimeoutMS=timeout, tz_aware=True,
        **(login if user else {}),
    )


def is_running(timeout=1000):
    client = connect(timeout=timeout)
    try:
        client.admin.command("ping")  # allowed without a login
        return True
    except PyMongoError:
        return False
    finally:
        client.close()


def start():
    data, log, _ = paths()
    if is_running():
        print(f"MongoDB is already running on port {PORT}.")
        return
    data.mkdir(parents=True, exist_ok=True)
    detached = (
        {"creationflags": subprocess.DETACHED_PROCESS
                          | subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    subprocess.Popen(
        [find_mongod(), "--auth", "--bind_ip", "127.0.0.1", "--port", str(PORT),
         "--dbpath", str(data), "--logpath", str(log), "--logappend"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, **detached,
    )
    for _ in range(30):
        if is_running():
            print(f"MongoDB started on port {PORT} (password required).")
            return
        time.sleep(1)
    raise SystemExit(f"MongoDB did not start. See {log}")


def admin_client():
    _, _, admin_file = paths()
    if not admin_file.is_file():
        raise SystemExit("Not set up yet. Run: python mongo_local.py setup")
    password = json.loads(admin_file.read_text(encoding="utf-8"))["password"]
    return connect(ADMIN_USER, password)


def stop():
    if not is_running():
        print("MongoDB is not running.")
        return
    try:
        admin_client().admin.command("shutdown")
    except PyMongoError:
        pass  # the server closes the connection as it shuts down
    for _ in range(30):
        if not is_running(timeout=500):
            print("MongoDB stopped.")
            return
        time.sleep(0.5)
    raise SystemExit("MongoDB did not stop.")


def write_env(settings):
    """Add or replace settings in .env, keeping the other lines."""
    path = env_file()
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    present = {line.partition("=")[0].strip() for line in lines}
    for name, value in settings.items():
        line = f"{name}={value}"
        if name == "ADMIN_KEY" and name in present:
            continue  # never replace a key someone is already using
        if name in present:
            lines = [line if x.partition("=")[0].strip() == name else x for x in lines]
        else:
            lines.append(line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def setup():
    _, _, admin_file = paths()
    if admin_file.is_file():
        raise SystemExit(f"Already set up ({admin_file}). Use: python mongo_local.py start")
    start()

    admin_password = secrets.token_urlsafe(24)
    app_password = secrets.token_urlsafe(24)
    # MongoDB lets this computer create the very first user without a login.
    connect().admin.command(
        "createUser", ADMIN_USER, pwd=admin_password,
        roles=[{"role": "root", "db": "admin"}],
    )
    admin_file.write_text(json.dumps({"password": admin_password}), encoding="utf-8")

    # The app may use its own database and nothing else.
    connect(ADMIN_USER, admin_password)[APP_DB].command(
        "createUser", APP_USER, pwd=app_password,
        roles=[{"role": "readWrite", "db": APP_DB}, {"role": "dbAdmin", "db": APP_DB}],
    )
    uri = (f"mongodb://{APP_USER}:{app_password}@127.0.0.1:{PORT}/{APP_DB}"
           f"?authSource={APP_DB}")
    write_env({
        "MONGODB_URI": uri,
        "MONGODB_DB": APP_DB,
        "ADMIN_KEY": secrets.token_urlsafe(24),
    })
    print(f"Logins created. Settings written to {env_file()} (keep it private).")

    target = connect(APP_USER, app_password, APP_DB)[APP_DB]
    database.init_db(target)
    copy_existing(target)


def copy_existing(target):
    """Bring data across from the old server without passwords, if there is any."""
    source = MongoClient(OLD_SERVER, serverSelectionTimeoutMS=2000, tz_aware=True)[APP_DB]
    try:
        names = source.list_collection_names()
    except PyMongoError:
        print("No old database found to copy.")
        return
    copied = {}
    for name in database.VALIDATORS:
        documents = list(source[name].find()) if name in names else []
        if documents and not target[name].count_documents({}):
            target[name].insert_many(documents)
            copied[name] = len(documents)
    print(f"Copied from {OLD_SERVER}: {copied or 'nothing'}. The old copy is unchanged.")


COMMANDS = {
    "setup": setup,
    "start": start,
    "stop": stop,
    "status": lambda: print(
        f"MongoDB on port {PORT} is {'running' if is_running() else 'not running'}."
    ),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv[1]]()
