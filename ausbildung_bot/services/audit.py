import sqlite3
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Event:
    at: str
    actor_id: int | None
    action: str
    target: str
    details: str


def record(connection: sqlite3.Connection, actor_id: int | None, action: str, target: str = "", details: str = "") -> None:
    with connection:
        connection.execute(
            "INSERT INTO audit_log (at, actor_id, action, target, details) VALUES (?, ?, ?, ?, ?)",
            (datetime.now().isoformat(timespec="seconds"), actor_id, action, target, details),
        )


def recent(connection: sqlite3.Connection, limit: int = 50) -> list[Event]:
    rows = connection.execute("SELECT at, actor_id, action, target, details FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
    return [Event(*row) for row in rows]
