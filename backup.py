"""Back up the database to a file, and restore it.

    python backup.py                 write a backup, delete ones over 30 days old
    python backup.py restore FILE    load a backup into an EMPTY database

Backups contain names, phone numbers and email addresses. They are kept outside the project, in
%LOCALAPPDATA%\\WeddingBundle\\backups, and are not encrypted.
"""

import gzip
import sys
import time
from datetime import datetime
from pathlib import Path

from bson import json_util

import db as database
import housekeeping
from app import BACKUP_DAYS
from config import data_home, load_env_file, whole_number


def backup(db, folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{db.name}-{datetime.now():%Y%m%d-%H%M%S}.json.gz"
    data = {name: list(db[name].find()) for name in database.VALIDATORS}
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(json_util.dumps(data, json_options=json_util.CANONICAL_JSON_OPTIONS))
    return path


def delete_old(folder, days=BACKUP_DAYS):
    """The privacy notice promises backups do not outlive `days`."""
    cutoff = time.time() - days * 86400
    old = [p for p in folder.glob("*.json.gz") if p.stat().st_mtime < cutoff]
    for path in old:
        path.unlink()
    return len(old)


def restore(db, path):
    if any(db[name].count_documents({}) for name in database.VALIDATORS):
        raise SystemExit("The database is not empty. Restore only into an empty one.")
    options = json_util.CANONICAL_JSON_OPTIONS.with_options(tz_aware=True)
    with gzip.open(path, "rt", encoding="utf-8") as file:
        data = json_util.loads(file.read(), json_options=options)
    database.init_db(db)
    for name in database.VALIDATORS:
        if data.get(name):
            db[name].insert_many(data[name])
    # Anything that has since passed its keeping time is erased again.
    housekeeping.run(db, whole_number("RETENTION_MONTHS", 12, minimum=1))
    return {name: len(data.get(name, [])) for name in database.VALIDATORS}


if __name__ == "__main__":
    load_env_file()
    database_ = database.get_database()
    folder = data_home() / "backups"
    if len(sys.argv) == 3 and sys.argv[1] == "restore":
        print("Restored:", restore(database_, Path(sys.argv[2])))
    elif len(sys.argv) == 1:
        print("Backup written to", backup(database_, folder))
        print("Old backups deleted:", delete_old(folder))
    else:
        raise SystemExit(__doc__)
