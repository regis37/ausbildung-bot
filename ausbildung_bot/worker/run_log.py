"""The bot's log (data/auto.log), also shown in the web app."""
from datetime import datetime
from pathlib import Path

from ..config import DATA_DIR

LOG_FILE = DATA_DIR / "auto.log"


def log(message: str, path: Path | None = None) -> None:
    print(message)
    path = path or LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
