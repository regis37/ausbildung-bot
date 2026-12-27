import math
import random
import smtplib
import time
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path

import anthropic
import yaml

from .. import storage
from ..config import CONFIG_DIR, DATA_DIR, Candidate
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.reply_kinds import AUTOMATIC_KINDS
from ..core.templates import build_letter, build_mail, load_template, template_path
from ..integrations.jobboard import JobSearchClient
from ..integrations.mail import build_forward, build_message, build_text_message, domain_receives_mail, password_key, save_eml, send_message
from ..integrations.pdf import display_name
from ..integrations.writer import DEFAULT_API_MODEL, ApiWriter, generate_letter
from ..services import settings as app_settings
from ..services.applications import Application, build_pdf, candidate_documents, first_email, message_body, parse_offer, split_letter
from ..services.letters import SelectedOffer, prepare_letters
from ..services.portal_claims import DONE, PortalClaims
from ..services.priority import ERROR, SENDING, SENT, PriorityList, Target
from ..services.replies import applications as reply_applications
from ..services.replies import fetch_replies, forward_intro, notification, record_reply, sync_sent_drafts
from ..services.reply_log import ReplyLog
from ..services.secrets import runtime_env
from ..services.sent import sent_applications, write_sent_list
from ..storage.history import History, employer_key

AUTOMATION_FILE = CONFIG_DIR / "automation.yaml"
LOG_FILE = DATA_DIR / "auto.log"
DEFAULTS = {
    "daily_limit": 10,
    "max_per_run": 4,
    "pause_between_sends_seconds": [60, 180],
    "min_score": 50,
    "max_offer_age_days": 90,
    "visa_lead_months": 5,
    "max_attempts_per_candidate": 8,
    "max_priority_per_day": 5,
    "max_per_mailbox_per_day": 30,
    "writer": "template",
    "model": DEFAULT_API_MODEL,
    "effort": "medium",
    "alert_after_days_without_send": 3,
    "alert_errors_from_hour": 18,
    "max_run_minutes": 90,
    "alert_to": None,
}
STATE_TO_HISTORY = {"sent": "applied", "portal": "applied", "sending": "selected", "drafted": "selected", "eml": "selected"}


def load_settings(path: Path = AUTOMATION_FILE) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    settings = DEFAULTS | (data or {})
    connection = getattr(storage.current(), "connection", None)
    return app_settings.apply(settings, app_settings.overrides(connection)) if connection is not None else settings


def log(message: str, path: Path | None = None) -> None:
    print(message)
    path = path or LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def sync_history(history: History, candidates: list[Candidate]) -> None:
    store = storage.current()
    for candidate in candidates:
        for folder in store.application_folders(candidate.id):
            status = store.status(candidate.id, folder.name)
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


def sent_today(candidate: Candidate, today: date) -> int:
    count = 0
    for status in storage.current().statuses(candidate.id).values():
        if status.get("state") in ("sent", "sending") and str(status.get("sent_at", "")).startswith(today.isoformat()):
            count += 1
    return count


def mailbox_group(candidate: Candidate) -> list[Candidate]:
    """The candidates (this one included) who send from the same mailbox address."""
    address = ((candidate.mailbox or {}).get("address") or "").strip().lower()
    if not address:
        return [candidate]
    group = [c for c in storage.current().candidates() if ((c.mailbox or {}).get("address") or "").strip().lower() == address]
    return group if any(c.id == candidate.id for c in group) else [candidate, *group]


def taken_by_group(history: History, group: list[Candidate]) -> tuple[set[str], set[str]]:
    """Employers and e-mail addresses that another candidate of the same mailbox already applied to."""
    ids = {c.id for c in group}
    entries = [e for e in history.entries.values() if e["candidate"] in ids and e.get("status") in ("selected", "applied")]
    return {employer_key(e.get("employer", "")) for e in entries}, {(e.get("email") or "").lower() for e in entries if e.get("email")}


def priority_sent_today(candidate: Candidate, today: date) -> int:
    """Priority applications sent (or being sent) today: they live in folders named prio-<id>."""
    return sum(
        1 for refnr, status in storage.current().statuses(candidate.id).items()
        if refnr.startswith("prio-") and status.get("state") in ("sent", "sending") and str(status.get("sent_at", "")).startswith(today.isoformat())
    )


def pick_offers(history: History, candidate: Candidate, settings: dict, today: date, reserved_emails: set[str] = frozenset()) -> list[dict]:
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
        if employer in taken_employers | employers or email in taken_emails | emails or email.lower() in reserved_emails:
            continue
        picked.append(entry)
        employers.add(employer)
        emails.add(email)
    return picked


def _examples(candidate: Candidate, limit: int = 2) -> list[str]:
    store = storage.current()
    states = {refnr: status.get("state") for refnr, status in store.statuses(candidate.id).items()}
    folders = [
        store.application_folder(candidate.id, refnr) for refnr, state in states.items()
        if state in ("sent", "drafted", "eml") and (store.application_folder(candidate.id, refnr) / "letter.txt").exists()
    ]
    folders.sort(key=lambda f: (states[f.name] == "sent", (f / "letter.txt").stat().st_mtime), reverse=True)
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
    jobs.last_detail_status = ""
    prepare_letters([offer], jobs)
    application = Application(candidate, offer.folder)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    if "(description not available)" in offer_text:
        (offer.folder / "offer.md").unlink()
        if jobs.last_detail_status == "not_found":
            return False, _skip(application, history, "unavailable", "offer no longer online")
        raise RuntimeError("offer details could not be downloaded, tried again at the next run")
    if not parse_offer(offer.folder / "offer.md").get("employer"):
        return False, _skip(application, history, "skipped", "no employer name in the ad")

    if not application.letter_path.exists():
        if writer is None:
            details = parse_offer(offer.folder / "offer.md") | ({"start": start} if start else {})
            template = load_template(candidate)
            letter = build_letter(template, candidate, details, offer_text)
            mail = build_mail(template, candidate, details, offer_text)
            if mail and not letter.startswith(SKIP_PREFIX):
                (offer.folder / "email.txt").write_text(mail + "\n", encoding="utf-8")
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
    subject, _ = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment, draft=dry_run)
    if dry_run:
        save_eml(message, offer.folder / "draft.eml")
        application.save_status(state="dry_run", recipient=recipient, attachment=attachment.name)
        return False, f"dry run: {offer.folder / 'draft.eml'} for {recipient}"

    # A DNS outage (None) does not stop the send; only a domain that clearly takes no mail does.
    if domain_receives_mail(recipient) is False:
        return False, _skip(application, history, "skipped", f"address {recipient}: the domain does not receive mail")

    now = datetime.now().isoformat(timespec="seconds")
    application.save_status(state="sending", recipient=recipient, attachment=attachment.name, sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "selected")
    history.save()
    try:
        send_message(message, provider, sender, env[password_key(candidate.id)])
    except smtplib.SMTPRecipientsRefused as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        return False, _skip(application, history, "skipped", f"address {recipient} refused by the mail server")
    except Exception as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        history.set_status(candidate.id, entry["refnr"], "new")
        raise
    save_eml(message, offer.folder / "sent.eml")
    application.save_status(state="sent", sent_at=now)
    history.set_status(candidate.id, entry["refnr"], "applied")
    history.save()
    return True, f"sent to {recipient}"


def send_priority(target: Target, candidate: Candidate, history: History, priority: PriorityList, env: dict[str, str], dry_run: bool = False) -> tuple[bool, str]:
    """Sends an approved priority application. The text was reviewed by a person, so it is sent as it is."""
    application = Application(candidate, priority.folder(target))
    if not application.letter_path.exists():
        priority.set_state(target, ERROR, "the letter is missing")
        return False, "not sent: the letter is missing"
    recipient = target.email
    sender = (candidate.mailbox or {}).get("address")
    provider = (candidate.mailbox or {}).get("provider") or ""
    attachment = build_pdf(application)
    subject, _ = split_letter(application.letter_path.read_text(encoding="utf-8"))
    message = build_message(display_name(candidate.profile), sender, recipient, subject, message_body(application), attachment, draft=dry_run)
    if dry_run:
        save_eml(message, application.folder / "draft.eml")
        return False, f"dry run: {application.folder / 'draft.eml'} for {recipient}"

    if domain_receives_mail(recipient) is False:
        priority.set_state(target, ERROR, "the address's domain does not receive mail")
        return False, f"not sent: the domain of {recipient} does not receive mail"

    now = datetime.now().isoformat(timespec="seconds")
    application.save_status(state="sending", recipient=recipient, attachment=attachment.name, sent_at=now)
    priority.set_state(target, SENDING)
    try:
        send_message(message, provider, sender, env[password_key(candidate.id)])
    except Exception as error:
        application.save_status(state="error", error=f"{type(error).__name__}: {error}", sent_at=None)
        refused = isinstance(error, smtplib.SMTPRecipientsRefused)
        priority.set_state(target, ERROR, "address refused by the mail server" if refused else f"{type(error).__name__}: {error}")
        if refused:
            return False, f"not sent: address {recipient} refused by the mail server"
        raise
    save_eml(message, application.folder / "sent.eml")
    application.save_status(state="sent", sent_at=now)
    priority.set_state(target, SENT)
    history.record(candidate.id, target.refnr, target.employer, 0, email=recipient, title=f"Initiativbewerbung {target.occupation}", priority=True)
    history.set_status(candidate.id, target.refnr, "applied")
    history.save()
    return True, f"sent to {recipient}"


def make_writer(settings: dict, env: dict[str, str]):
    if settings["writer"] == "api":
        client = anthropic.Anthropic(api_key=env["ANTHROPIC_API_KEY"]) if env.get("ANTHROPIC_API_KEY") else anthropic.Anthropic()
        return ApiWriter(client, settings["model"], settings["effort"])
    return None


def is_paused() -> bool:
    return storage.current().is_paused()


def last_sent(candidate: Candidate) -> date | None:
    dates = [
        date.fromisoformat(str(status["sent_at"])[:10])
        for status in storage.current().statuses(candidate.id).values()
        if status.get("state") == "sent" and status.get("sent_at")
    ]
    return max(dates, default=None)


def searched_today(today: date) -> bool:
    return storage.current().last_search() == today.isoformat()


def mark_searched(today: date) -> None:
    storage.current().mark_searched(today)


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


def run_auto(candidates: list[Candidate], history: History, dry_run: bool = False, today: date | None = None) -> int:
    today = today or date.today()
    if is_paused():
        log("auto: paused (python -m ausbildung_bot resume to restart), nothing done")
        return 0
    settings = load_settings()
    env = runtime_env()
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
            reasons = alert_reasons(problems, sent_today(candidate, today), last_sent(candidate), settings, today, datetime.now().hour)
            if reasons:
                send_alert(candidate, reasons, settings, env, today)
    return 1 if failures else 0


# Errors that mean the mailbox itself refuses us (wrong app password, blocked account): retrying other offers cannot help.
MAILBOX_REFUSED = (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)


def reserve(claims: PortalClaims | None, candidate_id: str, refnr: str, employer: str):
    """Hold the employer during one e-mail, so no session starts on its portal meanwhile."""
    return claims.for_one_email(candidate_id, refnr, employer) if claims else nullcontext(True)


def process_candidate(candidate: Candidate, history: History, writer, jobs: JobSearchClient, settings: dict, env: dict[str, str], dry_run: bool, today: date) -> list[str]:  # noqa: C901
    sender = (candidate.mailbox or {}).get("address")
    if not sender or (not dry_run and not env.get(password_key(candidate.id))):
        problem = f"missing mailbox address or {password_key(candidate.id)} in .env"
        log(f"auto: {candidate.id}: {problem}, skipped")
        return [problem]
    if writer is None and not template_path(candidate).exists():
        problem = f"no letter template {template_path(candidate)}"
        log(f"auto: {candidate.id}: {problem}, skipped")
        return [problem]
    left_today = settings["daily_limit"] - sent_today(candidate, today)
    if left_today <= 0:
        log(f"auto: {candidate.id}: daily limit reached")
        return []
    group = mailbox_group(candidate)
    if len(group) > 1:
        mailbox_left = settings["max_per_mailbox_per_day"] - sum(sent_today(c, today) for c in group)
        if mailbox_left <= 0:
            log(f"auto: {candidate.id}: daily limit of the shared mailbox reached")
            return []
        # Each candidate of the mailbox who sends automatically gets an equal share, or the first ones in the list
        # would take the whole day. One without automatic sending (auto_apply off, paused) takes no share.
        senders = [c for c in group if c.id == candidate.id or (c.active and c.profile.get("auto_apply"))]
        share_left = math.ceil(settings["max_per_mailbox_per_day"] / len(senders)) - sent_today(candidate, today)
        if share_left <= 0:
            log(f"auto: {candidate.id}: own share of the shared mailbox reached")
            return []
        left_today = min(left_today, mailbox_left, share_left)
    to_send = min(left_today, settings["max_per_run"])
    problems = []
    done = 0
    priority = PriorityList.of(storage.current())
    claims = PortalClaims.of(storage.current())
    if priority:
        approved = priority.approved(candidate.id)
        room = max(0, settings["max_priority_per_day"] - priority_sent_today(candidate, today))
        if approved:
            log(f"auto: {candidate.id}: {len(approved)} approved priority application(s), up to {min(room, to_send)} sent first in this run")
        if len(group) > 1:
            group_employers, group_emails = taken_by_group(history, group)
            for target in [t for t in approved if (t.email or "").lower() in group_emails or employer_key(t.employer) in group_employers]:
                priority.set_state(target, ERROR, "another candidate of the same mailbox already applied here")
                log(f"auto: {candidate.id} | priority | {target.employer}: skipped, another candidate of the same mailbox already applied there")
            approved = priority.approved(candidate.id)
        for target in approved[:min(to_send, room)]:
            label = f"auto: {candidate.id} | priority | {target.employer}"
            if done:
                time.sleep(random.uniform(*settings["pause_between_sends_seconds"]))
            try:
                with reserve(claims, candidate.id, target.refnr, target.employer) as free:
                    if not free:
                        holder = claims.holder(target.employer)
                        if holder and holder.state == DONE:
                            priority.set_state(target, ERROR, "an application was just sent on their portal")
                        log(f"{label}: left out, a session is applying (or just applied) on this employer's portal")
                        continue
                    sent, message = send_priority(target, candidate, history, priority, env, dry_run)
            except Exception as error:
                problems.append(f"{target.employer}: {type(error).__name__}: {error}")
                log(f"{label}: ERROR {type(error).__name__}: {error}")
                if isinstance(error, MAILBOX_REFUSED):
                    log(f"auto: {candidate.id}: the mailbox refused the connection, nothing more tried in this run")
                    return problems
                continue
            log(f"{label}: {message}")
            if sent or dry_run and message.startswith("dry run"):
                done += 1
    if done >= to_send:
        return problems
    reserved = priority.reserved_emails() if priority else set()
    offers = pick_offers(history, candidate, settings, today, reserved)[: to_send - done + settings["max_attempts_per_candidate"]]
    log(f"auto: {candidate.id}: {to_send - done} to send in this run ({left_today - done} left today), {len(offers)} offer(s) eligible")
    if done and offers and not dry_run:
        time.sleep(random.uniform(*settings["pause_between_sends_seconds"]))
    for entry in offers:
        if done >= to_send:
            break
        label = f"auto: {candidate.id} | {entry.get('employer', '')} | {entry['refnr']}"
        try:
            with reserve(claims, candidate.id, entry["refnr"], entry.get("employer", "")) as free:
                if not free:
                    log(f"{label}: left out, a session is applying (or just applied) on this employer's portal")
                    continue
                sent, message = apply_to(entry, candidate, history, writer, jobs, settings, env, dry_run)
        except Exception as error:
            problems.append(f"{entry.get('employer', '')}: {type(error).__name__}: {error}")
            log(f"{label}: ERROR {type(error).__name__}: {error}")
            if isinstance(error, MAILBOX_REFUSED):
                # every further offer would fail the same way: stop, so the provider does not see a burst of failed logins
                log(f"auto: {candidate.id}: the mailbox refused the connection, nothing more tried in this run")
                return problems
            continue
        finally:
            history.save()
        log(f"{label}: {message}")
        if sent or dry_run and message.startswith("dry run"):
            done += 1
            if sent and done < to_send:
                time.sleep(random.uniform(*settings["pause_between_sends_seconds"]))
    if done < to_send:
        log(f"auto: {candidate.id}: only {done} of {to_send} done in this run, not enough eligible offers")
    return problems


def check_replies(candidates: list[Candidate], settings: dict, env: dict[str, str], today: date) -> None:
    store = storage.current()
    reply_log = ReplyLog.of(store)
    for candidate in candidates:
        mailbox = candidate.mailbox or {}
        password = env.get(password_key(candidate.id))
        if not mailbox.get("address") or not password:
            continue
        try:
            for folder in sync_sent_drafts(candidate, password):
                log(f"replies: {candidate.id}: draft {folder.name} found in the Sent folder, marked as sent")
        except Exception as error:
            log(f"replies: {candidate.id}: Sent folder not checked ({type(error).__name__}: {error})")
        known_ids = store.seen_replies(candidate.id)
        try:
            others = [c for c in mailbox_group(candidate) if c.id != candidate.id]
            foreign_ids = tuple(a.sent_id for other in others for a in reply_applications(other) if a.sent_id)
            replies = fetch_replies(candidate, password, reply_applications(candidate), known_ids, today, shared=bool(others), foreign_ids=foreign_ids)
        except Exception as error:
            log(f"replies: {candidate.id}: {type(error).__name__}: {error}")
            continue
        alert_to = env.get("ALERT_TO") or settings.get("alert_to")
        forward_to = candidate.profile.get("forward_to")
        for reply in replies:
            record_reply(candidate.id, reply)
            if reply_log:
                refnr = reply.application.folder.name if reply.application else None
                reply_log.record(candidate.id, reply.message_id, refnr, reply.received, reply.sender, reply.subject, reply.kind, reply.snippet)
            log(f"replies: {candidate.id}: {reply.kind or 'reply'} from {reply.sender} ({reply.subject})")
            delivered = True
            if reply.kind not in AUTOMATIC_KINDS:  # acknowledgements and absences stay in the app only
                if forward_to and reply.raw:
                    subject, body = forward_intro(candidate, reply)
                    message = build_forward(mailbox["address"], forward_to, subject, body, reply.raw)
                    delivered &= _deliver(reply_log, candidate, reply, "forwarded_at", message, password, f"forwarded to {forward_to}")
                forwarded_to_alert = bool(forward_to and reply.raw and alert_to and forward_to.strip().lower() == alert_to.strip().lower())
                if forwarded_to_alert:
                    # the forward already reached that address, with the reply type in its subject: a second mail is noise
                    if reply_log and delivered and not getattr(reply_log.get(candidate.id, reply.message_id), "notified_at", None):
                        reply_log.mark(candidate.id, reply.message_id, "notified_at")
                elif alert_to:
                    subject, body = notification(candidate, reply)
                    message = build_text_message(mailbox["address"], alert_to, subject, body)
                    delivered &= _deliver(reply_log, candidate, reply, "notified_at", message, password, "notification")
            if delivered:
                known_ids.add(reply.message_id)
        store.save_seen_replies(candidate.id, known_ids)


def _deliver(reply_log: ReplyLog | None, candidate: Candidate, reply, column: str, message, password: str, label: str) -> bool:
    logged = reply_log.get(candidate.id, reply.message_id) if reply_log else None
    if logged and getattr(logged, column):
        return True
    mailbox = candidate.mailbox or {}
    try:
        send_message(message, mailbox.get("provider") or "", mailbox["address"], password)
    except Exception as error:
        log(f"replies: {candidate.id}: {label} not sent ({type(error).__name__}: {error}), retried next run")
        return False
    if reply_log:
        reply_log.mark(candidate.id, reply.message_id, column)
    if column == "forwarded_at":
        log(f"replies: {candidate.id}: {label}")
    return True


def update_sent_lists(candidates: list[Candidate]) -> None:
    for candidate in candidates:
        try:
            write_sent_list(candidate, sent_applications(candidate))
        except PermissionError:
            log(f"sent list: {candidate.id}: file is open in another program, updated on the next run")
