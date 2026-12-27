"""Applications on employer portals, made by hand with Claude in the browser: offers without an e-mail address.

portal-queue lists them, portal-prepare writes the letter and the documents to upload, portal-done records the
application so the bot never writes to that employer again. The state "portal" is kept apart from "sent", so these
applications do not use up the daily e-mail limits.

portal-next does the first two steps for one offer and reserves its employer, so several sessions can work side by side.
"""
import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from .. import storage
from ..config import Candidate
from ..core.jobs import JOB_PAGE_URL
from ..core.letter_checks import SKIP_PREFIX, letter_problems
from ..core.scoring import contact_email, score_job
from ..core.templates import build_letter, load_template, template_path
from ..integrations.jobboard import JobSearchClient, _job_from_search_item, extract_description
from ..storage.history import History, employer_key
from .applications import Application, build_pdf, candidate_documents, parse_offer
from .letters import SelectedOffer, prepare_letters
from .portal_claims import BOT, DONE, PortalClaims

PORTAL = "portal"
SKIPPED = "portal_skip"  # history status: a session read the ad and ruled the offer out
MAX_CHECKS = 40  # ads read in one portal-next call, shared by the candidates, so it answers within a couple of minutes
MIN_CHECKS = 5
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
        (entry for entry in history.entries.values() if entry["candidate"] == candidate.id),
        key=lambda entry: (entry.get("score", 0), entry.get("published") or ""),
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


# Reasons already settled by the history itself (status, score or e-mail), or worth another try later.
NOT_DOWNLOADED, OFFLINE, HAS_EMAIL, LOW_SCORE = "details not downloaded", "no longer online", "the ad shows an e-mail", "score too low"


def check_offer(entry: dict, history: History, candidate: Candidate, scoring: dict, minimum: int, today: date, jobs: JobSearchClient) -> str:
    """Read the ad again and score it with today's rules (stored scores can be older than the rules). Returns why the
    offer is out, or an empty text when it is good. An offer gone offline is marked unavailable; one whose ad now
    shows an e-mail is left to the bot."""
    refnr = entry["refnr"]
    details = jobs.fetch_details(refnr)
    history.refresh(candidate.id, refnr)
    if not details:
        if jobs.last_detail_status != "not_found":
            return NOT_DOWNLOADED
        history.set_status(candidate.id, refnr, "unavailable")
        history.save()
        return OFFLINE
    job = _job_from_search_item(details)
    education = details.get("geforderterBildungsabschluss")
    job.description = extract_description(details) + (f"\nGeforderter Bildungsabschluss: {education}" if education else "")
    scored = score_job(job, candidate, scoring, today)
    email = contact_email(scored.emails)
    history.record(candidate.id, refnr, entry.get("employer", ""), scored.score, **({"email": email} if email else {}))
    history.save()
    if email:
        return HAS_EMAIL
    if scored.excluded:
        return "excluded by the scoring rules"
    if scored.score < minimum:
        return LOW_SCORE
    return "; ".join(blocking_reasons(scored.reasons))


def checked_queue(history: History, candidate: Candidate, settings: dict, scoring: dict, today: date, jobs: JobSearchClient, limit: int) -> list[dict]:
    """The best offers of the queue that nobody is working on, each read again with check_offer."""
    minimum = settings["min_score"] - email_allowance(scoring)
    claims = PortalClaims.of(storage.current())
    claimed = claims.employers() if claims else set()
    kept = []
    for entry in queue(history, candidate, settings, scoring, today):
        if len(kept) >= limit:
            break
        if employer_key(entry.get("employer", "")) in claimed:
            continue
        if not check_offer(entry, history, candidate, scoring, minimum, today, jobs):
            kept.append(history.entries[History.key(candidate.id, entry["refnr"])])
    return kept


AD_LINK = re.compile(re.escape(JOB_PAGE_URL.format(refnr="")) + r"([^/?#\s]+)")
GENERIC_WORDS ={"ggmbh", "gmbh", "mbh", "e.v.", "ev", "ag", "kg", "co.", "&", "und", "der", "die", "das", "für", "fuer", "-", "–", "gemeinnützige", "gesellschaft"}


def _signature(employer: str) -> tuple[str, ...]:
    words = [word.strip(".,()") for word in employer_key(employer).split()]
    return tuple(word for word in words if word and word not in GENERIC_WORDS)[:3]


def similar_contacted(employer: str, contacted: list[str]) -> list[str]:
    """Employers already contacted whose name starts like this one (same organisation, another home): to check by eye,
    since "CAB Caritas Augsburg … Peißenberg" and "CAB Caritas Augsburg Betriebsträger" may or may not be the same place."""
    signature = _signature(employer)

    def same_start(other: tuple[str, ...]) -> bool:
        length = min(len(signature), len(other))
        return length >= 2 and signature[:length] == other[:length]

    return sorted({name for name in contacted if same_start(_signature(name))})


def ad_refnr(link: str) -> str:
    """The reference number in a link to an ad on the job board, empty for any other link."""
    found = AD_LINK.match(link or "")
    return found.group(1) if found else ""


def contacted_employers(history: History, store) -> list[str]:
    """Names of every employer already applied to (by e-mail or on a portal) or planned on a priority list. A priority
    list often spells the employer differently from its ad ("KLIMOS GmbH", "Fa. KLIMOS GmbH"), so the name in the ad
    it links to counts too."""
    from .priority import PriorityList
    names = {entry.get("employer", "") for entry in history.entries.values() if entry.get("status") in ("selected", "applied")}
    priority = PriorityList.of(store)
    if priority:
        targets = [target for candidate in store.candidates() for target in priority.for_candidate(candidate.id)]
        ads = {ad_refnr(target.link) for target in targets} - {""}
        names |= {target.employer for target in targets}
        names |= {entry.get("employer", "") for entry in history.entries.values() if entry["refnr"] in ads}
    return sorted(name for name in names if name)


def apply_link(details: dict, refnr: str) -> str:
    """Where to apply: the employer's own link when the ad has one, otherwise the ad on the job board."""
    url = (details.get("externeURL") or "").strip()
    return url if url.startswith("http") else JOB_PAGE_URL.format(refnr=refnr)


def prepare(candidate: Candidate, entry: dict, jobs: JobSearchClient, upload_dir: Path | None = None, new_letter: bool = False) -> tuple[Path, str]:
    """Write offer.md, the letter and the PDFs for one offer. Returns the folder of files to upload and the apply link.

    The folder holds the full application (letter + documents), the letter alone and each document alone, because
    many portals ask for one file per field. An existing letter is kept, unless new_letter is set: then it is moved
    aside, and both the ad and the letter are written again."""
    start = date.fromisoformat(entry["start"]).strftime("%d.%m.%Y") if entry.get("start") else ""
    offer = SelectedOffer(candidate, entry["refnr"], entry.get("title", ""), entry.get("employer", ""), entry.get("city", ""), start, "")
    details = jobs.fetch_details(entry["refnr"])
    if new_letter and details:
        (offer.folder / "offer.md").unlink(missing_ok=True)
    prepare_letters([offer], jobs)
    offer_text = (offer.folder / "offer.md").read_text(encoding="utf-8")
    if "(description not available)" in offer_text:
        (offer.folder / "offer.md").unlink()
        raise RuntimeError("the offer is no longer online or its details could not be downloaded")
    application = Application(candidate, offer.folder)
    if new_letter and application.letter_path.exists():
        application.letter_path.replace(offer.folder / f"letter.txt.old-{datetime.now():%Y%m%d-%H%M%S}")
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


@dataclass
class NextOffer:
    candidate: Candidate
    entry: dict
    folder: Path
    link: str
    similar: list[str]


class QueueNotFinished(Exception):
    """This call read as many ads as it may, and more are waiting: ask again."""


def employer_taken(employer: str, history: History, store) -> bool:
    """Whether somebody applied to this employer, or planned to, up to this moment."""
    history.refresh_taken()
    return employer_key(employer) in {employer_key(name) for name in contacted_employers(history, store)}


def next_offer(worker: str, candidates: list[Candidate], history: History, settings: dict, scoring: dict, today: date, jobs: JobSearchClient) -> NextOffer | None:
    """Reserve and prepare the next good offer for one session. The candidate with the fewest portal applications of
    the last day comes first, so the sessions spread over everybody. None when no candidate has an offer left."""
    store = storage.current()
    claims = PortalClaims.of(store)
    live = [claim for claim in claims.live() if claim.worker != BOT]
    load = {candidate.id: sum(claim.candidate == candidate.id for claim in live) for candidate in candidates}
    closed = {employer_key(name) for name in contacted_employers(history, store)} | {claim.employer for claim in live}
    minimum = settings["min_score"] - email_allowance(scoring)
    ready = []
    for candidate in candidates:
        if template_path(candidate).exists():
            ready.append(candidate)
        else:
            print(f"{candidate.id}: left out, no letter template")
    # Each candidate has a share of the checks, so one with many bad ads does not keep the others from being served.
    share = max(MIN_CHECKS, MAX_CHECKS // max(1, len(ready)))
    unfinished = False
    for candidate in sorted(ready, key=lambda candidate: load[candidate.id]):
        checks = 0
        for entry in queue(history, candidate, settings, scoring, today):
            refnr, employer = entry["refnr"], entry["employer"]
            if employer_key(employer) in closed or entry.get("portal_failed") == today.isoformat():
                continue
            if checks >= share or jobs.detail_disabled:
                unfinished = True
                break
            if not claims.claim(worker, candidate.id, refnr, employer):
                continue
            checks += 1
            keep = False
            try:
                # Now that nobody else can start here, look again: the bot or a session may have applied meanwhile.
                if employer_taken(employer, history, store):
                    continue
                reason = check_offer(entry, history, candidate, scoring, minimum, today, jobs)
                if not reason:
                    try:
                        folder, link = prepare(candidate, entry, jobs, new_letter=True)
                    except Exception as error:  # a problem of this offer: note it, try it again another day
                        print(f"{candidate.id} | {refnr}: not prepared: {type(error).__name__}: {error}")
                        current = history.entries[History.key(candidate.id, refnr)]
                        history.record(candidate.id, refnr, employer, current.get("score", 0), portal_failed=today.isoformat())
                        history.save()
                        continue
                    keep = True
                    names = contacted_employers(history, store) + [claim.employer for claim in live]
                    return NextOffer(candidate, entry, folder, link, similar_contacted(employer, names))
                if reason not in (NOT_DOWNLOADED, OFFLINE, HAS_EMAIL, LOW_SCORE):  # ruled out by the text of the ad: do not read it again at every call
                    skip(candidate, refnr, history, reason)
            finally:
                if not keep:
                    claims.release(candidate.id, refnr)
    if unfinished:
        raise QueueNotFinished
    return None


def hold(worker: str, candidate: Candidate, refnr: str, history: History) -> bool:
    """Right before sending a form: is the offer still this session's, and has nobody applied there meanwhile? An
    expired reservation is taken again when the employer is still free."""
    store = storage.current()
    claims = PortalClaims.of(store)
    entry = history.entries.get(History.key(candidate.id, refnr))
    if entry is None:
        return False
    if not claims.renew(worker, candidate.id, refnr) and not claims.claim(worker, candidate.id, refnr, entry.get("employer", "")):
        return False
    history.refresh(candidate.id, refnr)
    if history.entries[History.key(candidate.id, refnr)].get("status") != "new" or employer_taken(entry.get("employer", ""), history, store):
        claims.release(candidate.id, refnr)
        return False
    return True


def skip(candidate: Candidate, refnr: str, history: History, reason: str, everyone: bool = False) -> int:
    """Never offer this ad again, to this candidate or to everyone (post only, recognition wanted first…), and free the
    employer. Returns the number of candidates concerned."""
    entries = [
        entry for entry in history.entries.values()
        if entry["refnr"] == refnr and entry.get("status") == "new" and (everyone or entry["candidate"] == candidate.id)
    ]
    for entry in entries:
        history.record(entry["candidate"], refnr, entry.get("employer", ""), entry.get("score", 0), portal_skip=reason)
        history.set_status(entry["candidate"], refnr, SKIPPED)
    history.save()
    claims = PortalClaims.of(storage.current())
    if claims:
        claims.release(candidate.id, refnr)
    return len(entries)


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
        index = next((index for index, line in enumerate(lines) if line.startswith("Sehr geehrte")), None)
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
    claims = PortalClaims.of(store)
    if claims:
        claims.set_state(candidate.id, refnr, DONE)
    return status
