"""The settings of an automatic run: the defaults, then config/automation.yaml, then the app's Settings page."""
from pathlib import Path

import yaml

from .. import storage
from ..integrations.writer import DEFAULT_API_MODEL
from ..services import settings as app_settings
from ..services.settings import AUTOMATION_FILE

DEFAULTS = {setting.key: setting.default for setting in app_settings.SETTINGS} | {
    "max_per_run": 4,
    "pause_between_sends_seconds": [60, 180],
    "visa_lead_months": 5,
    "max_attempts_per_candidate": 8,
    "writer": "template",
    "model": DEFAULT_API_MODEL,
    "effort": "medium",
    "alert_errors_from_hour": 18,
    "max_run_minutes": 90,
    "alert_to": None,
}


def load_settings(path: Path = AUTOMATION_FILE) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    settings = DEFAULTS | (data or {})
    connection = getattr(storage.current(), "connection", None)
    return app_settings.apply(settings, app_settings.overrides(connection)) if connection is not None else settings
