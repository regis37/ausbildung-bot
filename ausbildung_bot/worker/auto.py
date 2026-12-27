"""One automatic run: for each candidate, the approved priority letters first, then the best offers of the job board."""
import random
import smtplib
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import partial

from .. import storage
from ..config import Candidate
from ..core.templates import template_path
from ..integrations.jobboard import JobSearchClient
from ..integrations.mail import password_key
from ..services.applications import first_email, parse_offer
from ..services.offer_choice import mailbox_group, pick_offers, priority_sent_today, sends_left, sent_today, taken_by
from ..services.portal_claims import DONE, PortalClaims
from ..services.priority import ERROR, PriorityList, Target
from ..services.secrets import runtime_env
from ..services.sending import apply_to, make_writer, send_priority
from ..services.sent import sent_applications, write_sent_list
from ..storage.history import History, employer_key
from .alerts import alert_reasons, last_sent, send_alert
from .run_log import log
from .run_settings import load_settings

STATE_TO_HISTORY = {"sent": "applied", "portal": "applied", "sending": "selected", "drafted": "selected", "eml": "selected"}
# Errors that mean the mailbox itself refuses us (wrong app password, blocked account): every further offer would fail the
# same way, so the run stops and the provider does not see a burst of failed logins.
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
    active_candidates = [
        candidate for candidate in candidates
        if candidate.active and (dry_run or candidate.profile.get("auto_apply"))
    ]
    if not active_candidates:
        log("auto: no active candidate with 'auto_apply: true'")
        return 1
    sync_history(history, active_candidates)
    history.save()
    writer = make_writer(settings, env)
    jobs = JobSearchClient()
    failures = 0
    just_used: set[str] = set()
    for candidate in active_candidates:
        problems = process_candidate(candidate, history, writer, jobs, settings, env, dry_run, today, just_used)
        failures += len(problems)
        if not dry_run:
            reasons = alert_reasons(problems, sent_today(candidate, today), last_sent(candidate), settings, today, datetime.now().hour)
            if reasons:
                send_alert(candidate, reasons, settings, env, today)
    return 1 if failures else 0


@dataclass
class CandidateRun:
    """The sends of one candidate in one run: counts them, spaces them out, and stops when the mailbox refuses us."""
    candidate: Candidate
    history: History
    settings: dict
    env: dict[str, str]
    dry_run: bool
    today: date
    claims: PortalClaims | None
    just_used: set[str]  # mailboxes that sent something since their last pause, shared by the candidates of the run
    done: int = 0
    refused: bool = False
    problems: list[str] = field(default_factory=list)

    @property
    def mailbox(self) -> str:
        return ((self.candidate.mailbox or {}).get("address") or "").strip().lower()

    def attempt(self, label: str, refnr: str, employer: str, send: Callable[[], tuple[bool, str]]) -> bool:
        """One send, with the employer reserved meanwhile so no session starts on its portal. False when a session has it."""
        if self.mailbox in self.just_used:
            time.sleep(random.uniform(*self.settings["pause_between_sends_seconds"]))
            self.just_used.discard(self.mailbox)
        try:
            with self.claims.for_one_email(self.candidate.id, refnr, employer) if self.claims else nullcontext(True) as free:
                if not free:
                    log(f"{label}: left out, a session is applying (or just applied) on this employer's portal")
                    return False
                sent, message = send()
        except Exception as error:
            self.problems.append(f"{employer}: {type(error).__name__}: {error}")
            log(f"{label}: ERROR {type(error).__name__}: {error}")
            if isinstance(error, MAILBOX_REFUSED) or isinstance(error.__cause__, MAILBOX_REFUSED):
                self.refused = True
                log(f"auto: {self.candidate.id}: the mailbox refused the connection, nothing more tried in this run")
            return True
        finally:
            self.history.save()
        log(f"{label}: {message}")
        if sent:
            self.just_used.add(self.mailbox)
        self.done += sent or self.dry_run and message.startswith("dry run")
        return True

    def withdraw(self, priority: PriorityList, target: Target, reason: str) -> None:
        """Takes an approved letter off the queue. A dry run only previews: it must not undo a person's approval."""
        if not self.dry_run:
            priority.set_state(target, ERROR, reason)


def send_priority_letters(run: CandidateRun, priority: PriorityList, group: list[Candidate], to_send: int) -> None:
    candidate = run.candidate
    room = max(0, run.settings["max_priority_per_day"] - priority_sent_today(candidate, run.today))
    approved = priority.approved(candidate.id)
    if approved:
        log(f"auto: {candidate.id}: {len(approved)} approved priority application(s), up to {min(room, to_send)} sent first in this run")
    employers, emails = taken_by(run.history, [member for member in group if member.id != candidate.id])
    free = []
    for target in approved:
        if (target.email or "").lower() in emails or employer_key(target.employer) in employers:
            run.withdraw(priority, target, "another candidate of the same mailbox already applied here")
            log(f"auto: {candidate.id} | priority | {target.employer}: skipped, another candidate of the same mailbox already applied there")
        else:
            free.append(target)
    for target in free[:min(to_send, room)]:
        if run.refused:
            break
        send = partial(send_priority, target, candidate, run.history, priority, run.env, run.dry_run)
        if not run.attempt(f"auto: {candidate.id} | priority | {target.employer}", target.refnr, target.employer, send):
            holder = run.claims.holder(target.employer)
            if holder and holder.state == DONE:
                run.withdraw(priority, target, "an application was just sent on their portal")


def send_offers(run: CandidateRun, reserved_emails: set[str], writer, jobs: JobSearchClient, to_send: int, left_today: int) -> None:
    candidate, wanted = run.candidate, to_send - run.done
    offers = pick_offers(run.history, candidate, run.settings, run.today, reserved_emails)[: wanted + run.settings["max_attempts_per_candidate"]]
    log(f"auto: {candidate.id}: {wanted} to send in this run ({left_today - run.done} left today), {len(offers)} offer(s) eligible")
    for entry in offers:
        if run.done >= to_send or run.refused:
            break
        employer = entry.get("employer", "")
        send = partial(apply_to, entry, candidate, run.history, writer, jobs, run.settings, run.env, run.dry_run)
        run.attempt(f"auto: {candidate.id} | {employer} | {entry['refnr']}", entry["refnr"], employer, send)
    if run.done < to_send and not run.refused:
        log(f"auto: {candidate.id}: only {run.done} of {to_send} done in this run, not enough eligible offers")


def not_ready(candidate: Candidate, writer, env: dict[str, str], dry_run: bool) -> str:
    if not (candidate.mailbox or {}).get("address") or (not dry_run and not env.get(password_key(candidate.id))):
        return f"missing mailbox address or {password_key(candidate.id)} in .env"
    if writer is None and not template_path(candidate).exists():
        return f"no letter template {template_path(candidate)}"
    return ""


def process_candidate(
    candidate: Candidate,
    history: History,
    writer,
    jobs: JobSearchClient,
    settings: dict,
    env: dict[str, str],
    dry_run: bool,
    today: date,
    just_used: set[str] | None = None,
) -> list[str]:
    """Everything one candidate sends in this run. Returns the problems met."""
    problem = not_ready(candidate, writer, env, dry_run)
    if problem:
        log(f"auto: {candidate.id}: {problem}, skipped")
        return [problem]
    group = mailbox_group(candidate)
    left_today, why_none = sends_left(candidate, group, settings, today)
    if why_none:
        log(f"auto: {candidate.id}: {why_none}")
        return []
    to_send = min(left_today, settings["max_per_run"])
    store = storage.current()
    priority = PriorityList.of(store)
    run = CandidateRun(candidate, history, settings, env, dry_run, today, PortalClaims.of(store), set() if just_used is None else just_used)
    if priority:
        send_priority_letters(run, priority, group, to_send)
    if run.done < to_send and not run.refused:
        send_offers(run, priority.reserved_emails() if priority else set(), writer, jobs, to_send, left_today)
    return run.problems


def update_sent_lists(candidates: list[Candidate]) -> None:
    for candidate in candidates:
        try:
            write_sent_list(candidate, sent_applications(candidate))
        except PermissionError:
            log(f"sent list: {candidate.id}: file is open in another program, updated on the next run")
