import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import ROOT

CATALOG_FILE = ROOT / "config" / "occupations.yaml"

FEDERAL_STATES = [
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
]


@dataclass
class Occupation:
    name: str
    search: str


@dataclass
class Domain:
    key: str
    label: str
    occupations: list[Occupation] = field(default_factory=list)

    def occupation_names(self) -> list[str]:
        return [occupation.name for occupation in self.occupations]

    def search_terms(self, names: list[str]) -> list[str]:
        terms: list[str] = []
        for occupation in self.occupations:
            if occupation.name in names and occupation.search not in terms:
                terms.append(occupation.search)
        return terms


def load_catalog(path: Path = CATALOG_FILE) -> dict[str, Domain]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        key: Domain(
            key=key,
            label=value.get("label", key),
            occupations=[Occupation(**item) for item in value.get("occupations", [])],
        )
        for key, value in (data.get("domains") or {}).items()
    }


def save_catalog(domains: dict[str, Domain], path: Path = CATALOG_FILE) -> None:
    data = {
        "domains": {
            domain.key: {
                "label": domain.label,
                "occupations": [{"name": o.name, "search": o.search} for o in domain.occupations],
            }
            for domain in domains.values()
        }
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def default_search_term(official_name: str) -> str:
    base = re.sub(r"\s*\(.*?\)", "", official_name).split(" - ")[0]
    for suffix in ("/-frau", "/-mann", "/in", "/-in", "*in"):
        base = base.replace(suffix, "")
    return base.strip()
