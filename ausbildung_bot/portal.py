"""Applications on employer portals, made by hand with Claude in the browser: offers without an e-mail address.

portal-queue lists them, portal-prepare writes the letter and the documents to upload, portal-done records the
application so the bot never writes to that employer again. The state "portal" is kept apart from "sent", so these
applications do not use up the daily e-mail limits.
"""
import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from . import storage
from .api import JOB_PAGE_URL, JobSearchClient, _job_from_search_item, extract_description
from .applications import Application, build_pdf, candidate_documents, parse_offer
from .config import Candidate
from .history import History, employer_key
from .letters import SelectedOffer, prepare_letters
from .scoring import contact_email, score_job
from .templates import build_letter, load_template
from .writer import SKIP_PREFIX, letter_problems

PORTAL = "portal"
# Application systems shared by many employers: a reply from them says nothing about which employer wrote.
SHARED_PORTAL_DOMAINS = (
    "softgarden.io", "softgarden.de", "personio.de", "personio.com", "onapply.de", "umantis.com", "successfactors.com",
    "successfactors.eu", "myworkdayjobs.com", "dvinci-hr.com", "dvinci.de", "rexx-systems.com", "concludis.de",
    "jobbase.io", "recruitee.com", "smartrecruiters.com", "join.com", "arbeitsagentur.de", "gute-jobs.de", "indeed.com",
    "stepstone.de", "heyjobs.co", "talention.de", "pmo-online.de", "kosa.de", "bewerbung.dvinci.de",
)


@dataclass
class PortalOffer:
    entry: dict
    link: str = ""

    @property
    def refnr(self) -> str:
        return self.entry["refnr"]


def email_allowance(scoring: dict) -> int:
    """Points an offer loses only because its ad gives no e-mail address: a portal does not need one."""
    contact = scoring.get("contact", {})
    return contact.get("email_found", 15) - contact.get("no_email", -10)


def queue(history: History, candidate: Candidate, settings: dict, scoring: dict, today: date) -> list[dict]:
    """Offers without e-mail the candidate could apply to on a portal, best first, one per employer."""
    earliest = today + timedelta(days=round(settings["visa_lead_months"] * 30.44))
    if candidate.earliest_start and candidate.earliest_start > earliest:
        earliest = candidate.earliest_start
    oldest = today - timedelta(days=settings["max_offer_age_days"])
    minimum = settings["min_score"] - email_allowance(scoring)
    taken = history.taken_employers()
    entries = sorted(
        (e for e in history.entries.values() if e["candidate"] == candidate.id),
        key=lambda e: (e.get("score", 0), e.get("published") or ""),
        reverse=True,
    )
    picked, employers = [], set()
    for entry in entries:
        employer = employer_key(entry.get("employer", ""))
        if entry.get("status") != "new" or entry.get("email") or entry.get("score", 0) < minimum or not employer:
            continue
        if not entry.get("title"):  # recorded without details: no start date or age to check, and an unreliable score
            continue
        if entry.get("start") and date.fromisoformat(entry["start"]) < earliest:
            continue
        if entry.get("published") and date.fromisoformat(entry["published"]) < oldest:
            continue
        if employer in taken or employer in employers:
            continue
        picked.append(entry)
        employers.add(employer)
    return picked


BLOCKING_PENALTY = -45


def blocking_reasons(reasons: list[str]) -> list[str]:
    """Penalties that rule the offer out on their own (residence permit, no visa support), whatever the bonuses:
    with the e-mail allowance a portal offer would otherwise stay listed despite them."""
    blocking = []
    for reason in reasons:
        head = reason.split(" ", 1)[0]
        if head.startswith("-") and head[1:].isdigit() and -int(head[1:]) <= BLOCKING_PENALTY:
            blocking.append(reason)
    return blocking


def checked_queue(history: History, candidate: Candidate, settings: dict, scoring: dict, today: date, jobs: JobSearchClient, limit: int) -> list[dict]:
    """The best offers of the queue, each read again and scored with today's rules (stored scores can be older than
    the rules). An offer gone offline is marked unavailable; one whose ad now shows an e-mail is left to the bot."""
    minimum = settings["min_score"] - email_allowance(scoring)
    kept = []
    for entry in queue(history, candidate, settings, scoring, today):
        if len(kept) >= limit:
            break
        details = jobs.fetch_details(entry["refnr"])
        if not details:
            if jobs.last_detail_status == "not_found":
                history.set_status(candidate.id, entry["refnr"], "unavailable")
            continue
        job = _job_from_search_item(details)
        education = details.get("geforderterBildungsabschluss")
        job.description = extract_description(details) + (f"\nGeforderter Bildungsabschluss: {education}" if education else "")
        scored = score_job(job, candidate, scoring, today)
        email = contact_email(scored.emails)
        history.record(candidate.id, entry["refnr"], entry.get("employer", ""), scored.score, **({"email": email} if email else {}))
        if email:
            continue
        if scored.excluded or scored.score < minimum or blocking_reasons(scored.reasons):
            continue
        kept.append(entry)
    history.save()
    return kept


GENERIC_WORDS ={"ggmbh", "gmbh", "mbh", "e.v.", "ev", "ag", "kg", "co.", "&", "und", "der", "die", "das", "für", "fuer", "-", "–", "gemeinnützige", "gesellschaft"}


def _signature(employer: str) -> tuple[str, ...]:
    words = [w.strip(".,()") for w in employer_key(employer).split()]
    return tuple(w for w in words if w and w not in GENERIC_WORDS)[:3]


def similar_contacted(employer: str, contacted: list[str]) -> list[str]:
    """Employers already contacted whose name starts like this one (same organisation, another home): to check by eye,
    since "CAB Caritas Augsburg … Peißenberg" and "CAB Caritas Augsburg Betriebsträger" may or may not be the same place."""
    signature = _signature(employer)

    def same_start(other: tuple[str, ...]) -> bool:
        n = min(len(signature), len(other))
        return n >= 2 and signature[:n] == other[:n]

    return sorted({name for name in contacted if same_start(_signature(name))})


def contacted_employers(history: History, store) -> list[str]:
    """Names of every employer already applied to (by e-mail or on a portal) or planned on a priority list."""
    from .services.priority import REMOVED, PriorityList
    names = {e.get("employer", "") for e in history.entries.values() if e.get("status") in ("selected", "applied")}
    priority = PriorityList.of(store)
    if priority:
        for candidate in store.candidates():
            names |= {t.employer for t in priority.for_candidate(candidate.id) if t.employer and t.state != REMOVED}
    return sorted(n for n in names if n)


def apply_link(details: dict, refnr: str) -> str:
    """Where to apply: the employer's own link when the ad has one, otherwise the ad on the job board."""
    url = (details.get("externeURL") or "").strip()
    return url if url.startswith("http") else JOB_PAGE_URL.format(refnr=refnr)


def prepare(candidate: Candidate, entry: dict, jobs: JobSearchClient, upload_dir: Path | None = None) -> tuple[Path, str]:
    """Write offer.md, the letter and the PDFs for one offer. Returns the folder of files to upload and the apply link.

    The folder holds the full application (letter + documents), the letter alone and each document alone, because
    many portals ask for one file per field."""
    start = date.fromisoformat(entry["start"]).strftime("%d.%m.%Y") if entry.get("start") else ""
    offer = SelectedOffer(candidate, entry["refnr"], entry.get("title", ""), entry.get("employer", ""), entry.get("city", ""), start, "")
    details = jobs.fetch_details(entry["refnr"])
    prepare_letters([offer], jobs)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    if "(description not available)" in offer_text:
        (offer.folder / "offer.md").unlink()
        raise RuntimeError("the offer is no longer online or its details could not be downloaded")
    application = Application(candidate, offer.folder)
    if not application.letter_path.exists():
        values = parse_offer(offer.folder / "offer.md") | ({"start": start} if start else {})
        letter = build_letter(load_template(candidate), candidate, values, offer_text)
        if letter.startswith(SKIP_PREFIX):
            raise RuntimeError(letter[len(SKIP_PREFIX):].strip())
        problems = letter_problems(letter, candidate)
        if problems:
            raise RuntimeError("the letter failed its checks: " + "; ".join(problems))
        application.letter_path.write_text(letter + "\n", encoding="utf-8")
    full = build_pdf(application)
    target = upload_dir or offer.folder / "upload"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    shutil.copy2(full, target / full.name)
    shutil.copy2(offer.folder / "Anschreiben.pdf", target / "Anschreiben.pdf")
    for document in candidate_documents(candidate):
        shutil.copy2(document, target / document.name)
    (target / "letter.txt").write_text(application.letter_path.read_text(encoding="utf-8"), encoding="utf-8")
    return target, apply_link(details, entry["refnr"])


SALUTATION = re.compile(r"^Sehr geehrte(?:r)? \S.*,$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def email_found(candidate: Candidate, entry: dict, history: History, email: str, salutation: str, jobs: JobSearchClient) -> str:
    """The job board shows the employer's e-mail behind its CAPTCHA: give it to the offer so it goes by e-mail, with
    the contact person's salutation. Returns the letter to read before sending."""
    email = email.strip().lower()
    if not EMAIL.match(email):
        raise ValueError(f"not an e-mail address: {email}")
    if salutation and not SALUTATION.match(salutation.strip()):
        raise ValueError("the salutation must look like « Sehr geehrter Herr Köhn, » or « Sehr geehrte Frau Weber, »")
    store = storage.current()
    if store.status(candidate.id, entry["refnr"]).get("state") in ("sent", "sending", PORTAL):
        raise ValueError("this application was already sent")
    folder = store.application_folder(candidate.id, entry["refnr"])
    if not (folder / "letter.txt").exists():
        prepare(candidate, entry, jobs)
    letter_path = folder / "letter.txt"
    lines = letter_path.read_text(encoding="utf-8").splitlines()
    if salutation:
        index = next((i for i, line in enumerate(lines) if line.startswith("Sehr geehrte")), None)
        if index is None:
            raise ValueError("no salutation line in the letter")
        lines[index] = salutation.strip()
    letter = "\n".join(lines).strip()
    problems = letter_problems(letter, candidate)
    if problems:
        raise ValueError("the letter failed its checks: " + "; ".join(problems))
    letter_path.write_text(letter + "\n", encoding="utf-8")
    history.record(candidate.id, entry["refnr"], entry.get("employer", ""), entry.get("score", 0), email=email)
    history.save()
    return letter


def portal_domain(url: str) -> str:
    """The employer's own domain from the portal address, empty for an application system shared by many employers."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    base = ".".join(host.split(".")[-2:])
    return "" if not host or base in SHARED_PORTAL_DOMAINS or host in SHARED_PORTAL_DOMAINS else host


def mark_done(candidate: Candidate, refnr: str, history: History, url: str = "", contact: str = "", now: datetime | None = None) -> dict:
    """Record an application made on a portal: the employer counts as contacted, and its replies can be matched
    through the contact address shown on the portal, or the portal's own domain."""
    store = storage.current()
    if not store.application_folder(candidate.id, refnr).exists():
        raise FileNotFoundError(f"no prepared application letters/{candidate.id}/{refnr}: run portal-prepare first")
    domain = portal_domain(url)
    values = {
        "state": PORTAL,
        "sent_at": (now or datetime.now()).isoformat(timespec="seconds"),
        "portal_url": url or None,
        "recipient": contact.strip().lower() or (f"@{domain}" if domain else None),
    }
    status = store.update_status(candidate.id, refnr, **values)
    history.set_status(candidate.id, refnr, "applied")
    history.save()
    return status
