import sqlite3
from datetime import date
from pathlib import Path

BACKUP_PREFIX = "bot-"


def backup_database(database: Path, backup_dir: Path, today: date, keep: int = 14) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{BACKUP_PREFIX}{today.isoformat()}.db"
    partial = target.with_suffix(".db.partial")
    source = sqlite3.connect(database)
    copy = sqlite3.connect(partial)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    partial.replace(target)
    for old in sorted(backup_dir.glob(f"{BACKUP_PREFIX}*.db"))[:-keep]:
        old.unlink()
    return target
