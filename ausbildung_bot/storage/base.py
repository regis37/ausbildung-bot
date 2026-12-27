from datetime import date
from pathlib import Path
from typing import Protocol

from ..config import ROOT, Candidate, load_candidates
from .history import History


class Storage(Protocol):
    def candidates(self) -> list[Candidate]: ...

    def history(self) -> History: ...

    def application_folder(self, candidate_id: str, refnr: str) -> Path: ...

    def application_folders(self, candidate_id: str) -> list[Path]: ...

    def status(self, candidate_id: str, refnr: str) -> dict: ...

    def update_status(self, candidate_id: str, refnr: str, **values) -> dict: ...

    def statuses(self, candidate_id: str) -> dict[str, dict]: ...

    def is_paused(self) -> bool: ...

    def pause(self, note: str) -> None: ...

    def resume(self) -> None: ...

    def last_search(self) -> str | None: ...

    def mark_searched(self, day: date) -> None: ...

    def alert_day(self, candidate_id: str) -> str | None: ...

    def mark_alert(self, candidate_id: str, day: date) -> None: ...

    def seen_replies(self, candidate_id: str) -> set[str]: ...

    def save_seen_replies(self, candidate_id: str, message_ids: set[str]) -> None: ...

    def close(self) -> None: ...


class FolderLayout:
    def __init__(self, root: Path = ROOT):
        self.root = root
        self.candidates_dir = root / "candidates"
        self.data_dir = root / "data"
        self.letters_dir = root / "letters"

    def candidates(self) -> list[Candidate]:
        return load_candidates(self.candidates_dir)

    def application_folder(self, candidate_id: str, refnr: str) -> Path:
        return self.letters_dir / candidate_id / refnr

    def application_folders(self, candidate_id: str) -> list[Path]:
        return sorted(path for path in (self.letters_dir / candidate_id).glob("*") if path.is_dir())

    def close(self) -> None:
        pass
