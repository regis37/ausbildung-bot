"""One automatic run: for each candidate, the approved priority letters first, then the best offers of the job board."""
import math
import random
import smtplib
import time
from contextlib import nullcontext
from datetime import date, datetime

from .. import storage
from ..config import Candidate
from ..core.templates import template_path
from ..integrations.jobboard import JobSearchClient
from ..integrations.mail import password_key
from ..services.applications import first_email, parse_offer
from ..services.offer_choice import mailbox_group, pick_offers, priority_sent_today, sent_today, taken_by_group
from ..services.portal_claims import DONE, PortalClaims
from ..services.priority import ERROR, PriorityList
from ..services.secrets import runtime_env
from ..services.sending import apply_to, make_writer, send_priority
from ..services.sent import sent_applications, write_sent_list
from ..storage.history import History, employer_key
from .alerts import alert_reasons, last_sent, send_alert
from .run_log import log
from .run_settings import load_settings

STATE_TO_HISTORY = {"sent": "applied", "portal": "applied", "sending": "selected", "drafted": "selected", "eml": "selected"}
# Errors that mean the mailbox itself refuses us (wrong app password, blocked account): retrying other offers cannot help.
MAILBOX_REFUSED = (smtplib.SMTPAuthenticationError, smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)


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


def is_paused() -> bool:
    return storage.current().is_paused()


def searched_today(today: date) -> bool:
    return storage.current().last_search() == today.isoformat()


def mark_searched(today: date) -> None:
    storage.current().mark_searched(today)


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


def update_sent_lists(candidates: list[Candidate]) -> None:
    for candidate in candidates:
        try:
            write_sent_list(candidate, sent_applications(candidate))
        except PermissionError:
            log(f"sent list: {candidate.id}: file is open in another program, updated on the next run")
