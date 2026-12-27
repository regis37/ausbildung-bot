import re
from dataclasses import dataclass, field
from datetime import date

from ..config import Candidate
from .jobs import Job

IGNORED_EMAIL_DOMAINS = ("arbeitsagentur.de", "jobcenter-ge.de", "example.com")
IGNORED_EMAIL_LOCAL_PARTS = r"(no-?reply|do-?not-?reply|datenschutz|privacy|dsb|webmaster|newsletter)"
# The domain ending is all lower case, all upper case, or one capital and one letter (".De"), so a word glued to it
# is left out: "info@pflegedienst-hassel.deExterner" gives "info@pflegedienst-hassel.de".
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:[a-z]{2,}|[A-Z]{2,}(?![a-z])|[A-Z][a-z](?![a-z]))")
LANGUAGE_LEVELS = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}


@dataclass
class ScoredJob:
    job: Job
    score: int
    reasons: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    excluded: bool = False


def extract_emails(text: str) -> list[str]:
    found = []
    for email in EMAIL_PATTERN.findall(text or ""):
        email = email.strip(".").lower()
        if email.endswith(IGNORED_EMAIL_DOMAINS):
            continue
        if email not in found:
            found.append(email)
    return found


def contact_email(emails: list[str]) -> str | None:
    return next((email for email in emails if not re.match(IGNORED_EMAIL_LOCAL_PARTS, email.split("@")[0])), None)


def normalize_region(value: str) -> str:
    value = (value or "").lower()
    for source, target in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(source, target)
    return re.sub(r"[^a-z]", "", value)


def _region_in(region: str, regions) -> bool:
    key = normalize_region(region)
    return bool(key) and any(normalize_region(region) == key for region in regions)


def _months_between(start: date, end: date) -> float:
    return (end - start).days / 30.44


def _match(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _apply_keywords(rules: dict, text: str, reasons: list[str]) -> int:
    total = 0
    for pattern, weight in (rules or {}).items():
        if _match(pattern, text):
            total += weight
            reasons.append(f"{'+' if weight >= 0 else ''}{weight} '{pattern}'")
    return total


def score_job(job: Job, candidate: Candidate, rules: dict, today: date | None = None) -> ScoredJob:  # noqa: C901 - one branch per scoring rule
    today = today or date.today()
    text = " ".join([job.title, job.occupation, job.employer, job.description])
    reasons: list[str] = []
    score = rules.get("base_score", 50)

    if candidate.occupation_patterns:
        labels = job.occupations or [job.title]
        if not any(_match(pattern, label) for pattern in candidate.occupation_patterns for label in labels):
            return ScoredJob(job, 0, ["occupation outside the candidate's domain"], excluded=True)
    for keyword in candidate.excluded_keywords:
        if _match(keyword, text):
            return ScoredJob(job, 0, [f"excluded keyword '{keyword}'"], excluded=True)
    if _region_in(job.region, candidate.excluded_regions):
        return ScoredJob(job, 0, [f"excluded region {job.region}"], excluded=True)

    start_rules = rules.get("start_date", {})
    earliest = candidate.earliest_start
    lead_months = start_rules.get("visa_lead_months", 5)
    if job.start_date:
        months = _months_between(today, job.start_date)
        if months < lead_months or (earliest and job.start_date < earliest):
            score += start_rules.get("too_soon", -30)
            reasons.append(f"start {job.start_date:%d.%m.%Y} too soon for visa")
        else:
            score += start_rules.get("ok", 10)
            reasons.append(f"start {job.start_date:%d.%m.%Y} leaves time for visa")

    if job.published:
        age_days = (today - job.published).days
        for threshold, bonus in sorted(rules.get("posting_age_bonus", {}).items(), key=lambda item: int(item[0]), reverse=True):
            if age_days >= int(threshold):
                score += bonus
                reasons.append(f"+{bonus} posted {age_days} days ago (hard to fill)")
                break

    emails = extract_emails(job.description)
    contact = rules.get("contact", {})
    if emails:
        score += contact.get("email_found", 15)
        reasons.append("email contact found")
    else:
        score += contact.get("no_email", -5)
        reasons.append("no email in ad")

    region_rules = rules.get("regions", {})
    if _region_in(job.region, candidate.preferred_regions):
        bonus = region_rules.get("preferred_bonus", 10)
        score += bonus
        reasons.append(f"+{bonus} preferred region {job.region}")
    region_bonus = next(
        (value for name, value in region_rules.get("bonus", {}).items() if normalize_region(name) == normalize_region(job.region)),
        None,
    )
    if region_bonus:
        score += region_bonus
        reasons.append(f"+{region_bonus} region {job.region}")
    penalty = region_rules.get("big_city_penalty", -5)
    if penalty and job.city and any(job.city.lower().startswith(big_city.lower()) for big_city in region_rules.get("big_cities", [])):
        score += penalty
        reasons.append(f"{penalty} big city {job.city}")

    candidate_level = LANGUAGE_LEVELS.get(candidate.german_level.upper(), 3)
    for level, value in LANGUAGE_LEVELS.items():
        if value > candidate_level and _match(rf"\b{level}\b", job.description):
            penalty = rules.get("language_too_high", -25)
            score += penalty
            reasons.append(f"{penalty} asks for German {level}")
            break
    if _match(r"muttersprach|verhandlungssicher", job.description):
        penalty = rules.get("language_too_high", -25)
        score += penalty
        reasons.append(f"{penalty} native-level German required")

    score += _apply_keywords(rules.get("keywords", {}).get("positive"), text, reasons)
    score += _apply_keywords(rules.get("keywords", {}).get("negative"), text, reasons)
    domain_rules = rules.get("domains", {}).get(candidate.domain, {})
    score += _apply_keywords(domain_rules.get("positive"), text, reasons)
    score += _apply_keywords(domain_rules.get("negative"), text, reasons)

    return ScoredJob(job, max(0, min(100, score)), reasons, emails)
