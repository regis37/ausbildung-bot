"""Which offers a candidate may apply to today: what was already sent, who shares the mailbox, which offers are left."""
import math
from datetime import date, timedelta

from .. import storage
from ..config import Candidate
from ..storage.history import History, employer_key


def sent_today(candidate: Candidate, today: date) -> int:
    count = 0
    for status in storage.current().statuses(candidate.id).values():
        if status.get("state") in ("sent", "sending") and str(status.get("sent_at", "")).startswith(today.isoformat()):
            count += 1
    return count


def priority_sent_today(candidate: Candidate, today: date) -> int:
    """Priority applications sent (or being sent) today: they live in folders named prio-<id>."""
    return sum(
        1 for refnr, status in storage.current().statuses(candidate.id).items()
        if refnr.startswith("prio-") and status.get("state") in ("sent", "sending") and str(status.get("sent_at", "")).startswith(today.isoformat())
    )


def mailbox_group(candidate: Candidate) -> list[Candidate]:
    """The candidates (this one included) who send from the same mailbox address."""
    address = ((candidate.mailbox or {}).get("address") or "").strip().lower()
    if not address:
        return [candidate]
    group = [other for other in storage.current().candidates() if ((other.mailbox or {}).get("address") or "").strip().lower() == address]
    return group if any(other.id == candidate.id for other in group) else [candidate, *group]


def sends_left(candidate: Candidate, group: list[Candidate], settings: dict, today: date) -> tuple[int, str]:
    """How many applications this candidate may still send today, and why when it is none."""
    left = settings["daily_limit"] - sent_today(candidate, today)
    if left <= 0:
        return 0, "daily limit reached"
    if len(group) == 1:
        return left, ""
    mailbox_left = settings["max_per_mailbox_per_day"] - sum(sent_today(member, today) for member in group)
    if mailbox_left <= 0:
        return 0, "daily limit of the shared mailbox reached"
    # Each candidate of the mailbox who sends automatically gets an equal share, or the first ones in the list
    # would take the whole day. One without automatic sending (auto_apply off, paused) takes no share.
    senders = [member for member in group if member.id == candidate.id or (member.active and member.profile.get("auto_apply"))]
    share_left = math.ceil(settings["max_per_mailbox_per_day"] / len(senders)) - sent_today(candidate, today)
    if share_left <= 0:
        return 0, "own share of the shared mailbox reached"
    return min(left, mailbox_left, share_left), ""


def taken_by_group(history: History, group: list[Candidate]) -> tuple[set[str], set[str]]:
    """Employers and e-mail addresses that another candidate of the same mailbox already applied to."""
    ids = {member.id for member in group}
    entries = [entry for entry in history.entries.values() if entry["candidate"] in ids and entry.get("status") in ("selected", "applied")]
    return {employer_key(entry.get("employer", "")) for entry in entries}, {(entry.get("email") or "").lower() for entry in entries if entry.get("email")}


def pick_offers(history: History, candidate: Candidate, settings: dict, today: date, reserved_emails: set[str] = frozenset()) -> list[dict]:
    earliest = today + timedelta(days=round(settings["visa_lead_months"] * 30.44))
    if candidate.earliest_start and candidate.earliest_start > earliest:
        earliest = candidate.earliest_start
    oldest = today - timedelta(days=settings["max_offer_age_days"])
    taken_employers, taken_emails = history.taken_employers(), history.taken_emails()
    picked, employers, emails = [], set(), set()
    entries = sorted(
        (entry for entry in history.entries.values() if entry["candidate"] == candidate.id),
        key=lambda entry: (entry.get("score", 0), entry.get("published") or ""),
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
