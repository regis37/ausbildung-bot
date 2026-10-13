from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES_DIR = ROOT / "candidates"
SCORING_FILE = ROOT / "config" / "scoring.yaml"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"


@dataclass
class SearchQuery:
    query: str
    location: str | None = None
    radius_km: int | None = None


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
    title_filter: str | None = None
    mailbox: dict = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.status == "active"


def _parse_candidate(path: Path) -> Candidate:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    searches = [
        SearchQuery(query=s) if isinstance(s, str) else SearchQuery(**s)
        for s in data.get("searches", [])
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
        title_filter=data.get("title_filter"),
        mailbox=data.get("mailbox", {}),
    )


def load_candidates(directory: Path = CANDIDATES_DIR) -> list[Candidate]:
    return [
        _parse_candidate(path)
        for path in sorted(directory.glob("*.yaml"))
        if not path.name.startswith("example")
    ]


def load_scoring(path: Path = SCORING_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))
