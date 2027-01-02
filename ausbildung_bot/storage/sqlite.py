import json
import sqlite3
from datetime import date
from pathlib import Path

from ..config import ROOT
from .base import FolderLayout
from .history import TAKEN_STATUSES, History

DATABASE_NAME = "bot.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    key TEXT PRIMARY KEY,
    candidate TEXT NOT NULL,
    refnr TEXT NOT NULL,
    status TEXT NOT NULL,
    entry TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_candidate_status ON history (candidate, status);
CREATE TABLE IF NOT EXISTS application_status (
    candidate TEXT NOT NULL,
    refnr TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (candidate, refnr)
);
CREATE TABLE IF NOT EXISTS run_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts (candidate TEXT PRIMARY KEY, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen_replies (
    candidate TEXT NOT NULL,
    message_id TEXT NOT NULL,
    PRIMARY KEY (candidate, message_id)
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    see_all INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    approved_by INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    csrf TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_access (
    candidate_id TEXT PRIMARY KEY,
    owner_id INTEGER,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mailbox_secrets (
    candidate_id TEXT PRIMARY KEY,
    token TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);
CREATE TABLE IF NOT EXISTS replies (
    candidate TEXT NOT NULL,
    message_id TEXT NOT NULL,
    refnr TEXT,
    received TEXT NOT NULL,
    sender TEXT NOT NULL,
    subject TEXT NOT NULL,
    kind TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    forwarded_at TEXT,
    notified_at TEXT,
    PRIMARY KEY (candidate, message_id)
);
CREATE TABLE IF NOT EXISTS priority_targets (
    id INTEGER PRIMARY KEY,
    candidate TEXT NOT NULL,
    position INTEGER NOT NULL,
    employer TEXT NOT NULL,
    occupation TEXT NOT NULL,
    email TEXT,
    link TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    salutation TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '',
    personal TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    created_by INTEGER,
    approved_at TEXT,
    approved_by INTEGER,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS priority_candidate_state ON priority_targets (candidate, state);
CREATE TABLE IF NOT EXISTS portal_claims (
    employer TEXT PRIMARY KEY,
    candidate TEXT NOT NULL,
    refnr TEXT NOT NULL,
    worker TEXT NOT NULL,
    state TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor_id INTEGER,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT ''
);
"""


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False)


def _merged_status(values: dict) -> tuple[str, list[str]]:
    """SQL that changes only these values. One statement does it, so the web app and the worker never undo each other's change."""
    parameters = [part for name, value in values.items() for part in (f'$."{name}"', _dump(value))]
    return f"json_set(status{', ?, json(?)' * len(values)})", parameters


class SqliteHistory(History):
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.entries = {key: json.loads(entry) for key, entry in connection.execute("SELECT key, entry FROM history ORDER BY rowid")}
        self._dirty: set[str] = set()

    def record(self, candidate_id: str, refnr: str, employer: str, score: int, **details) -> None:
        super().record(candidate_id, refnr, employer, score, **details)
        self._dirty.add(self.key(candidate_id, refnr))

    def set_status(self, candidate_id: str, refnr: str, status: str) -> None:
        super().set_status(candidate_id, refnr, status)
        self._dirty.add(self.key(candidate_id, refnr))

    def refresh(self, candidate_id: str, refnr: str) -> None:
        key = self.key(candidate_id, refnr)
        row = self.connection.execute("SELECT entry FROM history WHERE key = ?", (key,)).fetchone()
        if row and key not in self._dirty:
            self.entries[key] = json.loads(row[0])

    def refresh_taken(self) -> None:
        marks = ",".join("?" * len(TAKEN_STATUSES))
        for key, entry in self.connection.execute(f"SELECT key, entry FROM history WHERE status IN ({marks})", TAKEN_STATUSES):
            if key not in self._dirty:
                self.entries[key] = json.loads(entry)

    def import_entries(self, entries: dict[str, dict]) -> None:
        self.entries.update(entries)
        self._dirty.update(entries)

    def save(self) -> None:
        rows = [
            (key, entry["candidate"], entry["refnr"], entry.get("status", "new"), _dump(entry))
            for key, entry in self.entries.items()
            if key in self._dirty
        ]
        with self.connection:
            self.connection.executemany(
                "INSERT INTO history VALUES (?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET status = excluded.status, entry = excluded.entry",
                rows,
            )
        self._dirty.clear()


class SqliteStorage(FolderLayout):
    def __init__(self, root: Path = ROOT, path: Path | None = None):
        super().__init__(root)
        self.path = path or self.data_dir / DATABASE_NAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript(SCHEMA)

    def close(self) -> None:
        self.connection.close()

    def history(self) -> History:
        return SqliteHistory(self.connection)

    def status(self, candidate_id: str, refnr: str) -> dict:
        row = self.connection.execute("SELECT status FROM application_status WHERE candidate = ? AND refnr = ?", (candidate_id, refnr)).fetchone()
        return json.loads(row[0]) if row else {}

    def update_status(self, candidate_id: str, refnr: str, **values) -> dict:
        merge, parameters = _merged_status(values)
        with self.connection:
            self.connection.execute(
                f"INSERT INTO application_status VALUES (?, ?, ?) ON CONFLICT (candidate, refnr) DO UPDATE SET status = {merge}",
                (candidate_id, refnr, _dump(values), *parameters),
            )
        return self.status(candidate_id, refnr)

    def update_existing_status(self, candidate_id: str, refnr: str, **values) -> bool:
        """Like update_status, but never creates a status. False when there is none."""
        merge, parameters = _merged_status(values)
        with self.connection:
            updated = self.connection.execute(f"UPDATE application_status SET status = {merge} WHERE candidate = ? AND refnr = ?", (*parameters, candidate_id, refnr))
        return updated.rowcount > 0

    def statuses(self, candidate_id: str) -> dict[str, dict]:
        rows = self.connection.execute("SELECT refnr, status FROM application_status WHERE candidate = ? ORDER BY refnr", (candidate_id,))
        return {refnr: json.loads(status) for refnr, status in rows}

    def _state(self, key: str) -> str | None:
        row = self.connection.execute("SELECT value FROM run_state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set_state(self, key: str, value: str | None) -> None:
        with self.connection:
            if value is None:
                self.connection.execute("DELETE FROM run_state WHERE key = ?", (key,))
            else:
                self.connection.execute("INSERT OR REPLACE INTO run_state VALUES (?, ?)", (key, value))

    def is_paused(self) -> bool:
        return self._state("paused") is not None

    def pause_note(self) -> str | None:
        return self._state("paused")

    def pause(self, note: str) -> None:
        self._set_state("paused", note)

    def resume(self) -> None:
        self._set_state("paused", None)

    def last_search(self) -> str | None:
        return self._state("last_search")

    def mark_searched(self, day: date) -> None:
        self._set_state("last_search", day.isoformat())

    def alert_day(self, candidate_id: str) -> str | None:
        row = self.connection.execute("SELECT day FROM alerts WHERE candidate = ?", (candidate_id,)).fetchone()
        return row[0] if row else None

    def mark_alert(self, candidate_id: str, day: date) -> None:
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO alerts VALUES (?, ?)", (candidate_id, day.isoformat()))

    def seen_replies(self, candidate_id: str) -> set[str]:
        return {row[0] for row in self.connection.execute("SELECT message_id FROM seen_replies WHERE candidate = ?", (candidate_id,))}

    def save_seen_replies(self, candidate_id: str, message_ids: set[str]) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM seen_replies WHERE candidate = ?", (candidate_id,))
            self.connection.executemany("INSERT INTO seen_replies VALUES (?, ?)", [(candidate_id, message_id) for message_id in sorted(message_ids)])
