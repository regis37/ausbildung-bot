"""Settings an admin may change in the web app, on top of config/automation.yaml.

Only plain numbers whose effect is easy to predict are here. A value set in the app is kept in the database
(run_state, key "setting:<name>") and wins over the file; clearing it goes back to the file's value.
"""
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..config import CONFIG_DIR

AUTOMATION_FILE = CONFIG_DIR / "automation.yaml"
PREFIX = "setting:"
RUNS_PER_DAY = 4


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    help: str
    minimum: int
    maximum: int
    default: int  # when neither the file nor the app sets it, as in auto.DEFAULTS


SETTINGS = (
    Setting("daily_limit", "Envois par jour et par candidat",
            "Nombre maximal de candidatures envoyées chaque jour pour une même candidate.", 1, 60, 10),
    Setting("max_per_mailbox_per_day", "Envois par jour d'une boîte commune",
            "Total pour toutes les candidates qui partagent la même adresse mail. À monter doucement : une boîte récente peut être bloquée.", 1, 150, 30),
    Setting("max_priority_per_day", "Lettres prioritaires par jour",
            "Lettres de la liste prioritaire envoyées chaque jour par candidate, avant les offres de la Bundesagentur.", 0, 20, 5),
    Setting("min_score", "Score minimum d'une offre",
            "Les offres sous ce score sont ignorées. Plus bas : plus d'offres, mais moins adaptées.", 0, 100, 50),
    Setting("max_offer_age_days", "Âge maximum d'une offre (jours)",
            "Les offres publiées depuis plus longtemps sont ignorées.", 7, 365, 90),
    Setting("alert_after_days_without_send", "Alerte après … jours sans envoi",
            "Un mail d'alerte part quand une candidate n'a rien envoyé pendant ce nombre de jours.", 1, 30, 3),
)
BY_KEY = {s.key: s for s in SETTINGS}


def file_values(path: Path = AUTOMATION_FILE) -> dict:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def overrides(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute("SELECT key, value FROM run_state WHERE key LIKE ?", (PREFIX + "%",)).fetchall()
    values = {}
    for key, value in rows:
        name = key[len(PREFIX):]
        if name in BY_KEY:
            try:
                values[name] = int(value)
            except ValueError:
                continue
    return values


def apply(settings: dict, changed: dict[str, int]) -> dict:
    """The settings with the app's values on top. A higher daily limit also raises the sends per run, so the four
    daily runs can reach it."""
    result = dict(settings) | changed
    if "daily_limit" in changed:
        needed = math.ceil(result["daily_limit"] / RUNS_PER_DAY) + 1
        result["max_per_run"] = max(int(settings.get("max_per_run") or 0), needed)
    return result


def effective(connection: sqlite3.Connection | None, path: Path = AUTOMATION_FILE) -> dict:
    """Value of every editable setting as the bot applies it: app value, else file value, else default."""
    base = {s.key: s.default for s in SETTINGS} | {k: v for k, v in file_values(path).items() if k in BY_KEY or k == "max_per_run"}
    return apply(base, overrides(connection) if connection is not None else {})


def validate(key: str, raw: str) -> int | None:
    """The value to store for a form field: None clears it (back to the file), ValueError when out of range."""
    setting = BY_KEY.get(key)
    if setting is None:
        raise ValueError(f"unknown setting {key}")
    raw = (raw or "").strip()
    if not raw:
        return None
    value = int(raw)
    if not setting.minimum <= value <= setting.maximum:
        raise ValueError(f"{setting.label} : entre {setting.minimum} et {setting.maximum}")
    return value


def save(connection: sqlite3.Connection, key: str, value: int | None) -> None:
    with connection:
        if value is None:
            connection.execute("DELETE FROM run_state WHERE key = ?", (PREFIX + key,))
        else:
            connection.execute("INSERT OR REPLACE INTO run_state VALUES (?, ?)", (PREFIX + key, str(value)))
