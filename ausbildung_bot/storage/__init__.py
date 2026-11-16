from .base import Storage
from .files import FileStorage

_current: Storage | None = None


def current() -> Storage:
    global _current
    if _current is None:
        _current = FileStorage()
    return _current


def use(storage: Storage | None) -> None:
    global _current
    _current = storage


__all__ = ["FileStorage", "Storage", "current", "use"]
