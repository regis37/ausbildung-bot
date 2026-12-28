import json
from datetime import date
from pathlib import Path

from ..config import DATA_DIR

HISTORY_FILE = DATA_DIR / "history.json"
TAKEN_STATUSES = ("selected", "applied")


def employer_key(employer: str) -> str:
    return " ".join((employer or "").lower().split())


class History:
    def __init__(self, path: Path = HISTORY_FILE):
        self.path = path
        self.entries: dict[str, dict] = {}
        if path.exists():
            self.entries = json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def key(candidate_id: str, refnr: str) -> str:
        return f"{candidate_id}:{refnr}"

    def seen(self, candidate_id: str, refnr: str) -> bool:
        return self.key(candidate_id, refnr) in self.entries

    def record(self, candidate_id: str, refnr: str, employer: str, score: int, **details) -> None:
        key = self.key(candidate_id, refnr)
        entry = self.entries.setdefault(key, {
            "candidate": candidate_id,
            "refnr": refnr,
            "first_seen": date.today().isoformat(),
            "status": "new",
        })
        entry.update({"employer": employer, "score": score}, **details)

    def set_status(self, candidate_id: str, refnr: str, status: str) -> None:
        entry = self.entries.get(self.key(candidate_id, refnr))
        if entry is not None:
            entry["status"] = status

    def refresh(self, candidate_id: str, refnr: str) -> None:
        """Read one entry again before changing it, in case another process wrote it (only the database can do that)."""

    def refresh_taken(self) -> None:
        """Read again every offer applied to, whoever did it since this history was loaded (database only)."""

    def taken_employers(self) -> set[str]:
        return {employer_key(entry.get("employer", "")) for entry in self.entries.values() if entry.get("status") in TAKEN_STATUSES}

    def taken_emails(self) -> set[str]:
        return {entry["email"] for entry in self.entries.values() if entry.get("status") in TAKEN_STATUSES and entry.get("email")}

    def other_candidates_at_employer(self, candidate_id: str, employer: str) -> list[str]:
        key = employer_key(employer)
        return sorted({
            entry["candidate"]
            for entry in self.entries.values()
            if entry["candidate"] != candidate_id
            and employer_key(entry.get("employer", "")) == key
            and entry.get("status") in TAKEN_STATUSES
        })

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, indent=2, ensure_ascii=False), encoding="utf-8")
