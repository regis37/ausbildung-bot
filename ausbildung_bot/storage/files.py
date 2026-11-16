import json
from datetime import date
from pathlib import Path

from ..config import ROOT, Candidate, load_candidates
from ..history import History

STATUS_FILE = "status.json"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class FileStorage:
    def __init__(self, root: Path = ROOT):
        self.candidates_dir = root / "candidates"
        self.data_dir = root / "data"
        self.letters_dir = root / "letters"

    def candidates(self) -> list[Candidate]:
        return load_candidates(self.candidates_dir)

    def history(self) -> History:
        return History(self.data_dir / "history.json")

    def application_folder(self, candidate_id: str, refnr: str) -> Path:
        return self.letters_dir / candidate_id / refnr

    def application_folders(self, candidate_id: str) -> list[Path]:
        return sorted(p for p in (self.letters_dir / candidate_id).glob("*") if p.is_dir())

    def status(self, candidate_id: str, refnr: str) -> dict:
        return _read_json(self.application_folder(candidate_id, refnr) / STATUS_FILE)

    def update_status(self, candidate_id: str, refnr: str, **values) -> dict:
        status = self.status(candidate_id, refnr) | values
        _write_json(self.application_folder(candidate_id, refnr) / STATUS_FILE, status)
        return status

    def statuses(self, candidate_id: str) -> dict[str, dict]:
        return {
            folder.name: _read_json(folder / STATUS_FILE)
            for folder in self.application_folders(candidate_id)
            if (folder / STATUS_FILE).exists()
        }

    @property
    def _pause_file(self) -> Path:
        return self.data_dir / "PAUSED"

    def is_paused(self) -> bool:
        return self._pause_file.exists()

    def pause(self, note: str) -> None:
        self._pause_file.parent.mkdir(parents=True, exist_ok=True)
        self._pause_file.write_text(note + "\n", encoding="utf-8")

    def resume(self) -> None:
        self._pause_file.unlink(missing_ok=True)

    def last_search(self) -> str | None:
        path = self.data_dir / "last_search.txt"
        return path.read_text(encoding="utf-8").strip() if path.exists() else None

    def mark_searched(self, day: date) -> None:
        path = self.data_dir / "last_search.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(day.isoformat(), encoding="utf-8")

    def alert_day(self, candidate_id: str) -> str | None:
        return _read_json(self.data_dir / "alerts.json").get(candidate_id)

    def mark_alert(self, candidate_id: str, day: date) -> None:
        path = self.data_dir / "alerts.json"
        _write_json(path, _read_json(path) | {candidate_id: day.isoformat()})

    def seen_replies(self, candidate_id: str) -> set[str]:
        return set(_read_json(self.data_dir / "replies.json").get(candidate_id, []))

    def save_seen_replies(self, candidate_id: str, message_ids: set[str]) -> None:
        path = self.data_dir / "replies.json"
        _write_json(path, _read_json(path) | {candidate_id: sorted(message_ids)})
