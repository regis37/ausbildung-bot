import json
from datetime import date
from pathlib import Path

from .base import FolderLayout
from .history import History

STATUS_FILE = "status.json"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class FileStorage(FolderLayout):
    state_files = (STATUS_FILE,)

    def history(self) -> History:
        return History(self.data_dir / "history.json")

    def status(self, candidate_id: str, refnr: str) -> dict:
        return read_json(self.application_folder(candidate_id, refnr) / STATUS_FILE)

    def update_status(self, candidate_id: str, refnr: str, **values) -> dict:
        status = self.status(candidate_id, refnr) | values
        _write_json(self.application_folder(candidate_id, refnr) / STATUS_FILE, status)
        return status

    def update_existing_status(self, candidate_id: str, refnr: str, **values) -> bool:
        """Like update_status, but never creates a status. False when there is none."""
        if not (self.application_folder(candidate_id, refnr) / STATUS_FILE).exists():
            return False
        self.update_status(candidate_id, refnr, **values)
        return True

    def statuses(self, candidate_id: str) -> dict[str, dict]:
        return {
            folder.name: read_json(folder / STATUS_FILE)
            for folder in self.application_folders(candidate_id)
            if (folder / STATUS_FILE).exists()
        }

    @property
    def _pause_file(self) -> Path:
        return self.data_dir / "PAUSED"

    def is_paused(self) -> bool:
        return self._pause_file.exists()

    def pause_note(self) -> str:
        return self._pause_file.read_text(encoding="utf-8").strip() if self.is_paused() else ""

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

    def all_alerts(self) -> dict[str, str]:
        return read_json(self.data_dir / "alerts.json")

    def alert_day(self, candidate_id: str) -> str | None:
        return self.all_alerts().get(candidate_id)

    def mark_alert(self, candidate_id: str, day: date) -> None:
        _write_json(self.data_dir / "alerts.json", self.all_alerts() | {candidate_id: day.isoformat()})

    def all_seen_replies(self) -> dict[str, list[str]]:
        return read_json(self.data_dir / "replies.json")

    def seen_replies(self, candidate_id: str) -> set[str]:
        return set(self.all_seen_replies().get(candidate_id, []))

    def save_seen_replies(self, candidate_id: str, message_ids: set[str]) -> None:
        _write_json(self.data_dir / "replies.json", self.all_seen_replies() | {candidate_id: sorted(message_ids)})
