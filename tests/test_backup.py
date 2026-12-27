import sqlite3
from datetime import date

from ausbildung_bot import storage
from ausbildung_bot.config import CODE_DIR, CONFIG_DIR, SCORING_FILE
from ausbildung_bot.storage.backup import backup_database


def test_backup_copies_the_database_and_keeps_the_last_ones(tmp_path):
    store = storage.SqliteStorage(tmp_path / "root")
    store.update_status("c1", "r1", state="sent")
    for day in range(1, 5):
        backup_database(store.path, tmp_path / "backups", date(2026, 11, day), keep=2)
    store.close()
    kept = sorted(path.name for path in (tmp_path / "backups").iterdir())
    assert kept == ["bot-2026-11-03.db", "bot-2026-11-04.db"]
    copy = sqlite3.connect(tmp_path / "backups" / "bot-2026-11-04.db")
    assert copy.execute("SELECT refnr FROM application_status").fetchall() == [("r1",)]
    copy.close()


def test_config_files_come_with_the_code():
    assert CONFIG_DIR == CODE_DIR / "config" and SCORING_FILE.exists()
