import json
from datetime import date
from pathlib import Path

from .config import DATA_DIR

HISTORY_FILE = DATA_DIR / "history.json"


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

    def record(self, candidate_id: str, refnr: str, employer: str, score: int) -> None:
        key = self.key(candidate_id, refnr)
        if key not in self.entries:
            self.entries[key] = {
                "candidate": candidate_id,
                "refnr": refnr,
                "employer": employer,
                "score": score,
                "first_seen": date.today().isoformat(),
                "status": "new",
            }

    def other_candidates_at_employer(self, candidate_id: str, employer: str) -> list[str]:
        employer_key = employer.strip().lower()
        return sorted({
            entry["candidate"]
            for entry in self.entries.values()
            if entry["candidate"] != candidate_id
            and entry.get("employer", "").strip().lower() == employer_key
            and entry.get("status") in ("selected", "applied")
        })

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, indent=2, ensure_ascii=False), encoding="utf-8")
