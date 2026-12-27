"""Reservations of portal applications, so several Claude sessions can apply at the same time without meeting.

One row per employer. The primary key makes a reservation atomic: when two sessions ask for the same employer, only one
gets it. A finished application keeps its row for a day, which covers a process that read the history just before.
The bot takes a reservation too, for the time of one e-mail.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..storage.history import employer_key
from ..storage import SqliteStorage, Storage

OPEN, WAITING, DONE = "open", "waiting", "done"
BOT = "bot"  # worker name of the automatic run
# An open reservation expires, so a session that was closed does not block its employer. A waiting one has a filled
# form that needs a person (CAPTCHA, password), however long that takes: only portal-done or portal-skip closes it.
LIFETIME = {OPEN: timedelta(hours=3), DONE: timedelta(days=1)}
COLUMNS = "employer, candidate, refnr, worker, state, note, updated_at"


@dataclass(frozen=True)
class Claim:
    employer: str
    candidate: str
    refnr: str
    worker: str
    state: str
    note: str
    updated_at: str


class PortalClaims:
    def __init__(self, store: SqliteStorage):
        self.connection = store.connection

    @classmethod
    def of(cls, store: Storage) -> "PortalClaims | None":
        return cls(store) if isinstance(store, SqliteStorage) else None

    def _expire(self, now: datetime) -> None:
        for state, lifetime in LIFETIME.items():
            limit = (now - lifetime).isoformat(timespec="seconds")
            self.connection.execute("DELETE FROM portal_claims WHERE state = ? AND updated_at < ?", (state, limit))

    def claim(self, worker: str, candidate_id: str, refnr: str, employer: str, now: datetime | None = None) -> bool:
        """Reserve the employer for this session. False when another session has it."""
        now = now or datetime.now()
        with self.connection:
            self._expire(now)
            cursor = self.connection.execute(
                f"INSERT OR IGNORE INTO portal_claims ({COLUMNS}) VALUES (?, ?, ?, ?, ?, '', ?)",
                (employer_key(employer), candidate_id, refnr, worker, OPEN, now.isoformat(timespec="seconds")),
            )
        return cursor.rowcount == 1

    def renew(self, worker: str, candidate_id: str, refnr: str, now: datetime | None = None) -> bool:
        """Start the lifetime of this session's reservation again. False when the session no longer has it."""
        with self.connection:
            cursor = self.connection.execute(
                "UPDATE portal_claims SET updated_at = ? WHERE worker = ? AND candidate = ? AND refnr = ? AND state != ?",
                ((now or datetime.now()).isoformat(timespec="seconds"), worker, candidate_id, refnr, DONE),
            )
        return cursor.rowcount == 1

    @contextmanager
    def for_one_email(self, candidate_id: str, refnr: str, employer: str):
        """Hold the employer while the bot writes to it. Yields False when a session has it."""
        if not employer_key(employer):
            yield True
            return
        if not self.claim(BOT, candidate_id, refnr, employer):
            yield False
            return
        try:
            yield True
        finally:
            self.release(candidate_id, refnr)

    def holder(self, employer: str) -> Claim | None:
        return next((claim for claim in self.live() if claim.employer == employer_key(employer)), None)

    def set_state(self, candidate_id: str, refnr: str, state: str, note: str = "", now: datetime | None = None) -> bool:
        with self.connection:
            cursor = self.connection.execute(
                "UPDATE portal_claims SET state = ?, note = ?, updated_at = ? WHERE candidate = ? AND refnr = ?",
                (state, note, (now or datetime.now()).isoformat(timespec="seconds"), candidate_id, refnr),
            )
        return cursor.rowcount == 1

    def release(self, candidate_id: str, refnr: str) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM portal_claims WHERE candidate = ? AND refnr = ?", (candidate_id, refnr))

    def live(self, now: datetime | None = None) -> list[Claim]:
        with self.connection:
            self._expire(now or datetime.now())
        return [Claim(*row) for row in self.connection.execute(f"SELECT {COLUMNS} FROM portal_claims ORDER BY worker, updated_at")]

    def employers(self, now: datetime | None = None) -> set[str]:
        return {claim.employer for claim in self.live(now)}
