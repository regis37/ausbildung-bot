import json
from datetime import date, datetime, timedelta
from pathlib import Path

import anthropic
import yaml

from .api import JobSearchClient
from .applications import STATUS_FILE, Application, build_pdf, candidate_documents, email_body, first_email, parse_offer, split_letter
from .config import DATA_DIR, ROOT, Candidate
from .history import History, employer_key
from .letters import LETTERS_DIR, SelectedOffer, prepare_letters
from .mail import build_message, build_text_message, load_env, password_key, save_eml, send_message
from .pdf import display_name
from .templates import build_letter, load_template, template_path
from .writer import DEFAULT_API_MODEL, SKIP_PREFIX, ApiWriter, generate_letter, letter_problems

AUTOMATION_FILE = ROOT / "config" / "automation.yaml"
LOG_FILE = DATA_DIR / "auto.log"
PAUSE_FILE = DATA_DIR / "PAUSED"
ALERTS_FILE = DATA_DIR / "alerts.json"
DEFAULTS = {
    "daily_limit": 3,
    "min_score": 60,
    "max_offer_age_days": 45,
    "visa_lead_months": 5,
    "max_attempts_per_candidate": 8,
    "writer": "template",
    "model": DEFAULT_API_MODEL,
    "effort": "medium",
    "alert_after_days_without_send": 3,
    "alert_to": None,
}
STATE_TO_HISTORY = {"sent": "applied", "sending": "selected", "drafted": "selected", "eml": "selected"}


def load_settings(path: Path = AUTOMATION_FILE) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return DEFAULTS | (data or {})


def log(message: str, path: Path = LOG_FILE) -> None:
    print(message)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def _status(folder: Path) -> dict:
    path = folder / STATUS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def sync_history(history: History, candidates: list[Candidate], letters_dir: Path = LETTERS_DIR) -> None:
    for candidate in candidates:
        for folder in sorted((letters_dir / candidate.id).glob("*")):
            status = _status(folder)
            if (folder / "skipped.txt").exists():
                target = "skipped"
            else:
                target = STATE_TO_HISTORY.get(status.get("state"))
            if not target:
                continue
            if not history.seen(candidate.id, folder.name) and (folder / "offer.md").exists():
                offer = parse_offer(folder / "offer.md")
                history.record(candidate.id, folder.name, offer.get("employer", ""), 0, email=first_email(offer.get("email", "")))
            history.set_status(candidate.id, folder.name, target)


def sent_today(candidate: Candidate, today: date, letters_dir: Path = LETTERS_DIR) -> int:
    count = 0
    for folder in (letters_dir / candidate.id).glob("*"):
        status = _status(folder)
        if status.get("state") in ("sent", "sending") and str(status.get("sent_at", "")).startswith(today.isoformat()):
            count += 1
    return count


def pick_offers(history: History, candidate: Candidate, settings: dict, today: date) -> list[dict]:
    earliest = today + timedelta(days=round(settings["visa_lead_months"] * 30.44))
    if candidate.earliest_start and candidate.earliest_start > earliest:
        earliest = candidate.earliest_start
    oldest = today - timedelta(days=settings["max_offer_age_days"])
    taken_employers, taken_emails = history.taken_employers(), history.taken_emails()
    picked, employers, emails = [], set(), set()
    entries = sorted(
        (e for e in history.entries.values() if e["candidate"] == candidate.id),
        key=lambda e: (e.get("score", 0), e.get("published") or ""),
        reverse=True,
    )
    for entry in entries:
        employer, email = employer_key(entry.get("employer", "")), entry.get("email")
        if entry.get("status") != "new" or entry.get("score", 0) < settings["min_score"] or not email:
            continue
        if entry.get("start") and date.fromisoformat(entry["start"]) < earliest:
            continue
        if entry.get("published") and date.fromisoformat(entry["published"]) < oldest:
            continue
        if employer in taken_employers | employers or email in taken_emails | emails:
            continue
        picked.append(entry)
        employers.add(employer)
        emails.add(email)
    return picked


def _examples(candidate: Candidate, letters_dir: Path = LETTERS_DIR, limit: int = 2) -> list[str]:
    folders = [
        f for f in (letters_dir / candidate.id).glob("*")
        if (f / "letter.txt").exists() and _status(f).get("state") in ("sent", "drafted", "eml")
    ]
    folders.sort(key=lambda f: (_status(f).get("state") == "sent", (f / "letter.txt").stat().st_mtime), reverse=True)
    return [(f / "letter.txt").read_text(encoding="utf-8") for f in folders[:limit]]


def _skip(application: Application, history: History, status: str, reason: str) -> str:
    (application.folder / "skipped.txt").write_text(reason + "\n", encoding="utf-8")
    application.save_status(state="skipped", reason=reason)
    history.set_status(application.candidate.id, application.folder.name, status)
    return f"skipped: {reason}"


def apply_to(
    entry: dict,
    candidate: Candidate,
    history: History,
    writer,
    jobs: JobSearchClient,
    settings: dict,
    env: dict[str, str],
    dry_run: bool = False,
) -> tuple[bool, str]:
    start = date.fromisoformat(entry["start"]).strftime("%d.%m.%Y") if entry.get("start") else ""
    offer = SelectedOffer(candidate, entry["refnr"], entry.get("title", ""), entry.get("employer", ""), entry.get("city", ""), start, entry["email"])
    prepare_letters([offer], jobs)
    application = Application(candidate, offer.folder)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    if "(description not available)" in offer_text:
        return False, _skip(application, history, "unavailable", "offer no longer online")

    if not application.letter_path.exists():
        if writer is None:
            details = parse_offer(offer.folder / "offer.md") | ({"start": start} if start else {})
            letter = build_letter(load_template(candidate), candidate, details, offer_text)
        else:
            letter = generate_letter(writer, candidate, offer_text, candidate_documents(candidate), _examples(candidate))
        if letter.startswith(SKIP_PREFIX):
            return False, _skip(application, history, "skipped", letter[len(SKIP_PREFIX):].strip())
        problems = letter_problems(letter, candidate)
        if problems:
            (offer.folder / "letter_rejected.txt").write_text(letter + "\n", encoding="utf-8")
            return False, _skip(application, history, "letter_failed", "generated letter failed checks: " + "; ".join(problems))
        application.letter_path.write_text(letter + "\n", encoding="utf-8")

    recipient = first_email(entry["email"])
    sender = (candidate.mailbox or {}).get("address")
    provider = (candidate.mailbox or {}).get("provider") or ""
    attachment = build_pdf(application)
    subject, body = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, email_body(body), attachment, draft=dry_run)
    if dry_run:
        save_eml(message, offer.folder / "draft.eml")
        application.save_status(state="dry_run", recipient=recipient, attachment=attachment.name)
        return False, f"dry run: {offer.folder / 'draft.eml'} for {recipient}"

    now = datetime.now().isoformat(timespec="seconds")
    application.save_status(state="sending", recipient=recipient, attachment=attachment.name, sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "selected")
    history.save()
    try:
        send_message(message, provider, sender, env[password_key(candidate.id)])
    except Exception as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        history.set_status(candidate.id, entry["refnr"], "new")
        raise
    save_eml(message, offer.folder / "sent.eml")
    application.save_status(state="sent", sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "applied")
    history.save()
    return True, f"sent to {recipient}"


def make_writer(settings: dict, env: dict[str, str]):
    if settings["writer"] == "api":
        client = anthropic.Anthropic(api_key=env["ANTHROPIC_API_KEY"]) if env.get("ANTHROPIC_API_KEY") else anthropic.Anthropic()
        return ApiWriter(client, settings["model"], settings["effort"])
    return None


def is_paused() -> bool:
    return PAUSE_FILE.exists()


def last_sent(candidate: Candidate, letters_dir: Path = LETTERS_DIR) -> date | None:
    dates = [
        date.fromisoformat(str(status["sent_at"])[:10])
        for status in (_status(f) for f in (letters_dir / candidate.id).glob("*"))
        if status.get("state") == "sent" and status.get("sent_at")
    ]
    return max(dates, default=None)


def alert_reasons(problems: list[str], sent: int, last: date | None, settings: dict, today: date) -> list[str]:
    reasons = list(problems)
    limit = settings["alert_after_days_without_send"]
    if sent == 0 and (last is None or (today - last).days >= limit):
        since = f"since {last:%d.%m.%Y}" if last else "yet"
        reasons.append(f"no application sent {since} (alert after {limit} days)")
    return reasons


def send_alert(candidate: Candidate, reasons: list[str], settings: dict, env: dict[str, str], today: date, path: Path = ALERTS_FILE) -> None:
    alerts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if alerts.get(candidate.id) == today.isoformat():
        return
    sender = (candidate.mailbox or {}).get("address")
    password = env.get(password_key(candidate.id))
    if not sender or not password:
        log(f"auto: {candidate.id}: cannot send alert (no mailbox address or password)")
        return
    recipient = settings.get("alert_to") or sender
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
    alerts[candidate.id] = today.isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(alerts, indent=2), encoding="utf-8")
    log(f"auto: {candidate.id}: alert sent to {recipient}")


def run_auto(candidates: list[Candidate], history: History, dry_run: bool = False, today: date | None = None) -> int:
    today = today or date.today()
    if is_paused():
        log("auto: paused (python -m ausbildung_bot resume to restart), nothing done")
        return 0
    settings = load_settings()
    env = load_env()
    candidates = [c for c in candidates if c.active and (dry_run or c.profile.get("auto_apply"))]
    if not candidates:
        log("auto: no active candidate with 'auto_apply: true'")
        return 1
    sync_history(history, candidates)
    history.save()
    writer = make_writer(settings, env)
    jobs = JobSearchClient()
    failures = 0
    for candidate in candidates:
        problems = process_candidate(candidate, history, writer, jobs, settings, env, dry_run, today)
        failures += len(problems)
        if not dry_run:
            reasons = alert_reasons(problems, sent_today(candidate, today), last_sent(candidate), settings, today)
            if reasons:
                send_alert(candidate, reasons, settings, env, today)
    return 1 if failures else 0


def process_candidate(candidate: Candidate, history: History, writer, jobs: JobSearchClient, settings: dict, env: dict[str, str], dry_run: bool, today: date) -> list[str]:
    sender = (candidate.mailbox or {}).get("address")
    if not sender or (not dry_run and not env.get(password_key(candidate.id))):
        problem = f"missing mailbox address or {password_key(candidate.id)} in .env"
        log(f"auto: {candidate.id}: {problem}, skipped")
        return [problem]
    if writer is None and not template_path(candidate).exists():
        problem = f"no letter template {template_path(candidate)}"
        log(f"auto: {candidate.id}: {problem}, skipped")
        return [problem]
    remaining = settings["daily_limit"] - sent_today(candidate, today)
    if remaining <= 0:
        log(f"auto: {candidate.id}: daily limit reached")
        return []
    problems = []
    offers = pick_offers(history, candidate, settings, today)[: settings["max_attempts_per_candidate"]]
    log(f"auto: {candidate.id}: {remaining} to send, {len(offers)} offer(s) eligible")
    for entry in offers:
        if remaining <= 0:
            break
        label = f"auto: {candidate.id} | {entry.get('employer', '')} | {entry['refnr']}"
        try:
            sent, message = apply_to(entry, candidate, history, writer, jobs, settings, env, dry_run)
        except Exception as error:
            problems.append(f"{entry.get('employer', '')}: {type(error).__name__}: {error}")
            log(f"{label}: ERROR {type(error).__name__}: {error}")
            continue
        finally:
            history.save()
        log(f"{label}: {message}")
        if sent or dry_run and message.startswith("dry run"):
            remaining -= 1
    if remaining > 0:
        log(f"auto: {candidate.id}: only {settings['daily_limit'] - remaining} of {settings['daily_limit']} done today, not enough eligible offers")
    return problems
