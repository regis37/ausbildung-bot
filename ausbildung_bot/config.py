import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

CODE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = CODE_DIR / "config"
ROOT = Path(os.environ.get("AUSBILDUNG_BOT_ROOT") or CODE_DIR).resolve()
CANDIDATES_DIR = ROOT / "candidates"
SCORING_FILE = CONFIG_DIR / "scoring.yaml"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
DOCUMENTS_DIR = ROOT / "documents"
OCCUPATIONS_FILE = CONFIG_DIR / "occupations.yaml"


@dataclass
class SearchQuery:
    query: str
    location: str | None = None
    radius_km: int | None = None


@dataclass
class Domain:
    key: str
    label: str
    searches: list[str]
    occupation_patterns: list[str]


@dataclass
class Candidate:
    id: str
    name: str
    domain: str
    status: str
    german_level: str
    earliest_start: date | None
    searches: list[SearchQuery]
    preferred_regions: list[str] = field(default_factory=list)
    excluded_regions: list[str] = field(default_factory=list)
    excluded_keywords: list[str] = field(default_factory=list)
    occupation_patterns: list[str] = field(default_factory=list)
    mailbox: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.status == "active"


def load_domains(path: Path = OCCUPATIONS_FILE) -> dict[str, Domain]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    domains = {}
    for key, value in (data.get("domains") or {}).items():
        occupations = value.get("occupations") or []
        domains[key] = Domain(
            key=key,
            label=value.get("label", key),
            searches=[occupation["search"] for occupation in occupations],
            occupation_patterns=[occupation["match"] for occupation in occupations],
        )
    return domains


def _parse_candidate(path: Path, domains: dict[str, Domain]) -> Candidate:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    domain = domains.get(data["domain"])
    # extra_occupations: [{search, match}] in a profile adds occupations for this candidate only, on top of her domain's.
    extra = data.get("extra_occupations") or []
    raw_searches = (data.get("searches") or (domain.searches if domain else [])) + [occupation["search"] for occupation in extra]
    searches = [
        SearchQuery(query=search) if isinstance(search, str) else SearchQuery(**search)
        for search in raw_searches
    ]
    earliest = data.get("earliest_start")
    if isinstance(earliest, str):
        earliest = date.fromisoformat(earliest)
    return Candidate(
        id=data.get("id", path.stem),
        name=data["name"],
        domain=data["domain"],
        status=data.get("status", "active"),
        german_level=data.get("german_level", "B1"),
        earliest_start=earliest,
        searches=searches,
        preferred_regions=data.get("preferred_regions", []),
        excluded_regions=data.get("excluded_regions", []),
        excluded_keywords=data.get("excluded_keywords", []),
        occupation_patterns=(domain.occupation_patterns if domain else []) + [occupation["match"] for occupation in extra],
        mailbox=data.get("mailbox", {}),
        profile=data,
    )


def load_candidates(directory: Path = CANDIDATES_DIR, domains: dict[str, Domain] | None = None) -> list[Candidate]:
    domains = load_domains() if domains is None else domains
    return [
        _parse_candidate(path, domains)
        for path in sorted(directory.glob("*.yaml"))
        if not path.name.startswith("example")
    ]


def load_scoring(path: Path = SCORING_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))
