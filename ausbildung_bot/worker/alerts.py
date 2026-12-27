"""E-mails that warn when a candidate's sending does not work."""
from datetime import date

from .. import storage
from ..config import Candidate
from ..integrations.mail import build_text_message, password_key, send_message
from .run_log import log


def last_sent(candidate: Candidate) -> date | None:
    dates = [
        date.fromisoformat(str(status["sent_at"])[:10])
        for status in storage.current().statuses(candidate.id).values()
        if status.get("state") == "sent" and status.get("sent_at")
    ]
    return max(dates, default=None)


def alert_recipient(settings: dict, env: dict[str, str], sender: str) -> str:
    return env.get("ALERT_TO") or settings.get("alert_to") or sender


def alert_reasons(problems: list[str], sent: int, last: date | None, settings: dict, today: date, hour: int = 23) -> list[str]:
    day_incomplete = sent < settings["daily_limit"] and hour >= settings["alert_errors_from_hour"]
    reasons = list(problems) if day_incomplete else []
    limit = settings["alert_after_days_without_send"]
    if sent == 0 and (last is None or (today - last).days >= limit):
        since = f"since {last:%d.%m.%Y}" if last else "yet"
        reasons.append(f"no application sent {since} (alert after {limit} days)")
    return reasons


def send_alert(candidate: Candidate, reasons: list[str], settings: dict, env: dict[str, str], today: date) -> None:
    if storage.current().alert_day(candidate.id) == today.isoformat():
        return
    sender = (candidate.mailbox or {}).get("address")
    password = env.get(password_key(candidate.id))
    if not sender or not password:
        log(f"auto: {candidate.id}: cannot send alert (no mailbox address or password)")
        return
    recipient = alert_recipient(settings, env, sender)
    body = "\n".join([
        f"ausbildung-bot needs attention for {candidate.name} ({today:%d.%m.%Y}):",
        "",
        *(f"- {reason}" for reason in reasons),
        "",
        "Details: data/auto.log in the project folder.",
        "Stop all sending: python -m ausbildung_bot pause",
    ])
    try:
        send_message(build_text_message(sender, recipient, f"ausbildung-bot: problem for {candidate.name}", body), (candidate.mailbox or {}).get("provider") or "", sender, password)
    except Exception as error:
        log(f"auto: {candidate.id}: alert could not be sent: {type(error).__name__}: {error}")
        return
    storage.current().mark_alert(candidate.id, today)
    log(f"auto: {candidate.id}: alert sent to {recipient}")
