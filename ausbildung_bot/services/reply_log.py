from dataclasses import dataclass
from datetime import datetime

from ..core.reply_kinds import AUTOMATIC_KINDS, OUTCOME_FOR_KIND, classify
from ..storage import Storage, SqliteStorage

COLUMNS = "candidate, message_id, refnr, received, sender, subject, kind, snippet, forwarded_at, notified_at"
KIND_PRIORITY = {"out_of_office": 0, "acknowledgement": 1, "other": 2, "invitation": 3, "rejection": 4}


@dataclass(frozen=True)
class LoggedReply:
    candidate: str
    message_id: str
    refnr: str | None
    received: str
    sender: str
    subject: str
    kind: str
    snippet: str
    forwarded_at: str | None
    notified_at: str | None

    @property
    def automatic(self) -> bool:
        return self.kind in AUTOMATIC_KINDS


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class ReplyLog:
    def __init__(self, store: SqliteStorage):
        self.connection = store.connection

    @classmethod
    def of(cls, store: Storage) -> "ReplyLog | None":
        return cls(store) if isinstance(store, SqliteStorage) else None

    def record(self, candidate_id: str, message_id: str, refnr: str | None, received: str, sender: str, subject: str, kind: str, snippet: str, done_at: str | None = None) -> None:
        with self.connection:
            self.connection.execute(
                f"INSERT OR IGNORE INTO replies ({COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (candidate_id, message_id, refnr, received, sender, subject, kind, snippet, done_at, done_at),
            )

    def update_text(self, candidate_id: str, message_id: str, kind: str, snippet: str) -> None:
        with self.connection:
            self.connection.execute("UPDATE replies SET kind = ?, snippet = ? WHERE candidate = ? AND message_id = ?", (kind, snippet, candidate_id, message_id))

    def get(self, candidate_id: str, message_id: str) -> LoggedReply | None:
        row = self.connection.execute(f"SELECT {COLUMNS} FROM replies WHERE candidate = ? AND message_id = ?", (candidate_id, message_id)).fetchone()
        return LoggedReply(*row) if row else None

    def mark(self, candidate_id: str, message_id: str, column: str) -> None:
        if column not in ("forwarded_at", "notified_at"):
            raise ValueError(column)
        with self.connection:
            self.connection.execute(f"UPDATE replies SET {column} = ? WHERE candidate = ? AND message_id = ?", (_now(), candidate_id, message_id))

    def for_candidate(self, candidate_id: str) -> list[LoggedReply]:
        rows = self.connection.execute(f"SELECT {COLUMNS} FROM replies WHERE candidate = ? ORDER BY received DESC", (candidate_id,))
        return [LoggedReply(*row) for row in rows]


def status_values(status: dict, received: str, sender: str, subject: str, kind: str, replace: bool = False) -> dict:
    values = {}
    if not status.get("reply_at"):
        values.update(reply_at=received, reply_from=sender, reply_subject=subject)
    current = status.get("reply_kind") or (classify(status["reply_subject"]) if status.get("reply_subject") else None)
    if replace or current is None or KIND_PRIORITY.get(kind, 0) > KIND_PRIORITY.get(current, 0):
        values["reply_kind"] = kind
    elif current != status.get("reply_kind"):
        values["reply_kind"] = current
    outcome = OUTCOME_FOR_KIND.get(values.get("reply_kind", current))
    if outcome and not status.get("outcome"):
        values.update(outcome=outcome, outcome_by="reply")
    elif status.get("outcome_by") == "reply" and status.get("outcome") != outcome:
        values.update(outcome=outcome, outcome_by="reply" if outcome else None)
    return values


def reply_kind(status: dict) -> str | None:
    if status.get("reply_kind"):
        return status["reply_kind"]
    return classify(status["reply_subject"]) if status.get("reply_subject") else None
