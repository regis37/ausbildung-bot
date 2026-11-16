from pathlib import Path

from ..config import ROOT
from .base import Storage
from .files import FileStorage
from .migrate import migrate
from .sqlite import DATABASE_NAME, SqliteStorage

_current: Storage | None = None


def database_path(root: Path = ROOT) -> Path:
    return root / "data" / DATABASE_NAME


def open_storage(root: Path = ROOT) -> Storage:
    return SqliteStorage(root) if database_path(root).exists() else FileStorage(root)


def current() -> Storage:
    global _current
    if _current is None:
        _current = open_storage()
    return _current


def use(storage: Storage | None) -> None:
    global _current
    _current = storage


__all__ = ["FileStorage", "SqliteStorage", "Storage", "current", "database_path", "migrate", "open_storage", "use"]
