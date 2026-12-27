import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from ..config import CANDIDATES_DIR, DOCUMENTS_DIR

LANGUAGE_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
MAIL_PROVIDERS = ("gmail", "yahoo", "outlook", "gmx", "web.de", "other")
FEDERAL_STATES = (
    "Baden-Württemberg",
    "Bayern",
    "Berlin",
    "Brandenburg",
    "Bremen",
    "Hamburg",
    "Hessen",
    "Mecklenburg-Vorpommern",
    "Niedersachsen",
    "Nordrhein-Westfalen",
    "Rheinland-Pfalz",
    "Saarland",
    "Sachsen",
    "Sachsen-Anhalt",
    "Schleswig-Holstein",
    "Thüringen",
)


@dataclass
class NewCandidate:
    first_name: str
    last_name: str
    domain: str
    german_level: str
    earliest_start: date | None = None
    mailbox_provider: str | None = None
    mailbox_address: str | None = None
    preferred_regions: list[str] = field(default_factory=list)
    excluded_regions: list[str] = field(default_factory=list)
    excluded_keywords: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return make_candidate_id(self.first_name, self.last_name)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")


def make_candidate_id(first_name: str, last_name: str) -> str:
    return slugify(f"{last_name} {first_name}")


def validate(candidate: NewCandidate, known_domains: list[str]) -> list[str]:
    errors = []
    if not candidate.first_name.strip() or not candidate.last_name.strip():
        errors.append("first and last name are required")
    if candidate.domain not in known_domains:
        errors.append(f"unknown domain '{candidate.domain}', expected one of: {', '.join(known_domains)}")
    if candidate.german_level.upper() not in LANGUAGE_LEVELS:
        errors.append(f"german level must be one of: {', '.join(LANGUAGE_LEVELS)}")
    if candidate.mailbox_address and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", candidate.mailbox_address, re.IGNORECASE):
        errors.append(f"invalid email address '{candidate.mailbox_address}'")
    return errors


def to_yaml_data(candidate: NewCandidate) -> dict:
    data = {
        "id": candidate.id,
        "name": candidate.full_name,
        "status": "active",
        "domain": candidate.domain,
        "german_level": candidate.german_level.upper(),
        "earliest_start": candidate.earliest_start.isoformat() if candidate.earliest_start else None,
        "mailbox": {
            "provider": candidate.mailbox_provider,
            "address": candidate.mailbox_address,
        },
        "preferred_regions": candidate.preferred_regions,
        "excluded_regions": candidate.excluded_regions,
        "excluded_keywords": candidate.excluded_keywords,
    }
    return data


def create_candidate(
    candidate: NewCandidate,
    candidates_dir: Path = CANDIDATES_DIR,
    documents_dir: Path = DOCUMENTS_DIR,
    overwrite: bool = False,
) -> tuple[Path, Path]:
    candidates_dir.mkdir(parents=True, exist_ok=True)
    profile_path = candidates_dir / f"{candidate.id}.yaml"
    if profile_path.exists() and not overwrite:
        raise FileExistsError(f"{profile_path} already exists")
    profile_path.write_text(
        yaml.safe_dump(to_yaml_data(candidate), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    documents_path = documents_dir / candidate.id
    documents_path.mkdir(parents=True, exist_ok=True)
    return profile_path, documents_path
