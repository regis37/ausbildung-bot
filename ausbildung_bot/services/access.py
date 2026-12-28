import sqlite3
from dataclasses import dataclass
from datetime import datetime

from ..config import Candidate
from .users import User


@dataclass(frozen=True)
class Ownership:
    candidate_id: str
    owner_id: int | None
    created_by: int
    created_at: str


class Access:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def ownerships(self) -> dict[str, Ownership]:
        rows = self.connection.execute("SELECT candidate_id, owner_id, created_by, created_at FROM candidate_access")
        return {row[0]: Ownership(*row) for row in rows}

    def ownership(self, candidate_id: str) -> Ownership | None:
        return self.ownerships().get(candidate_id)

    def set_owner(self, candidate_id: str, owner_id: int | None, actor: User) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT INTO candidate_access VALUES (?, ?, ?, ?) ON CONFLICT (candidate_id) DO UPDATE SET owner_id = excluded.owner_id",
                (candidate_id, owner_id, actor.id, datetime.now().isoformat(timespec="seconds")),
            )

    def can_access(self, user: User, candidate_id: str) -> bool:
        if not user.active:
            return False
        if user.sees_all:
            return True
        ownership = self.ownership(candidate_id)
        return ownership is not None and ownership.owner_id == user.id

    def visible(self, user: User, candidates: list[Candidate]) -> list[Candidate]:
        if not user.active:
            return []
        if user.sees_all:
            return candidates
        owners = self.ownerships()
        return [candidate for candidate in candidates if candidate.id in owners and owners[candidate.id].owner_id == user.id]
