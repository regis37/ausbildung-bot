import base64
import time
from dataclasses import dataclass, field
from datetime import date, datetime

import requests

BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
API_KEY = "jobboerse-jobsuche"
JOB_PAGE_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
OFFER_TYPE_APPRENTICESHIP = 4


@dataclass
class Job:
    refnr: str
    title: str
    occupation: str
    employer: str
    postal_code: str
    city: str
    region: str
    published: date | None
    start_date: date | None
    description: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def url(self) -> str:
        return JOB_PAGE_URL.format(refnr=self.refnr)


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        return None


def _job_from_search_item(item: dict) -> Job:
    location = item.get("arbeitsort") or {}
    return Job(
        refnr=item.get("refnr", ""),
        title=item.get("titel", ""),
        occupation=item.get("beruf", ""),
        employer=item.get("arbeitgeber", ""),
        postal_code=location.get("plz", ""),
        city=location.get("ort", ""),
        region=location.get("region", ""),
        published=_parse_date(item.get("aktuelleVeroeffentlichungsdatum")),
        start_date=_parse_date(item.get("eintrittsdatum")),
        raw=item,
    )


class JobSearchClient:
    def __init__(self, delay_seconds: float = 0.4, timeout_seconds: int = 30):
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": API_KEY, "User-Agent": "ausbildung-bot/1.0"})
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(3):
            response = self.session.get(f"{BASE_URL}{path}", params=params, timeout=self.timeout_seconds)
            time.sleep(self.delay_seconds)
            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** (attempt + 1))
                continue
            response.raise_for_status()
            return response.json()
        response.raise_for_status()
        return {}

    def search(
        self,
        query: str,
        location: str | None = None,
        radius_km: int | None = None,
        published_within_days: int = 30,
        page_size: int = 100,
        max_pages: int = 5,
    ) -> list[Job]:
        jobs: list[Job] = []
        for page in range(1, max_pages + 1):
            params = {
                "was": query,
                "angebotsart": OFFER_TYPE_APPRENTICESHIP,
                "veroeffentlichtseit": published_within_days,
                "zeitarbeit": "false",
                "pav": "false",
                "page": page,
                "size": page_size,
            }
            if location:
                params["wo"] = location
                if radius_km:
                    params["umkreis"] = radius_km
            data = self._get("/pc/v4/jobs", params)
            items = data.get("stellenangebote") or []
            jobs.extend(_job_from_search_item(item) for item in items)
            total = int(data.get("maxErgebnisse") or 0)
            if not items or page * page_size >= total:
                break
        return jobs

    def fetch_description(self, job: Job) -> str:
        encoded = base64.b64encode(job.refnr.encode()).decode()
        for version in ("v4", "v3"):
            try:
                data = self._get(f"/pc/{version}/jobdetails/{encoded}")
            except requests.RequestException:
                continue
            description = data.get("stellenangebotsBeschreibung") or data.get("stellenbeschreibung") or ""
            if description:
                return description
        return ""
