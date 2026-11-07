import base64
import time
from dataclasses import dataclass, field
from datetime import date, datetime

import requests

BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
API_KEY = "jobboerse-jobsuche"
JOB_PAGE_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
OFFER_TYPE_APPRENTICESHIP = 4
SEARCH_PATHS = ["/pc/v6/jobs", "/pc/v4/app/jobs", "/pc/v4/jobs"]
MAX_DETAIL_FAILURES = 5
DETAIL_PATHS = ["/pc/v4/jobdetails/{code}", "/pc/v3/jobdetails/{code}"]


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
    occupations: list[str] = field(default_factory=list)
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
    if "referenznummer" in item:
        locations = item.get("stellenlokationen") or [{}]
        address = locations[0].get("adresse") or {}
        start = (item.get("eintrittszeitraum") or {}).get("von")
        occupations = item.get("alleBerufe") or [item.get("hauptberuf", "")]
        return Job(
            refnr=item.get("referenznummer", ""),
            title=item.get("stellenangebotsTitel", ""),
            occupation=" / ".join(o for o in occupations if o),
            employer=" ".join((item.get("firma") or "").split()),
            postal_code=address.get("plz", ""),
            city=address.get("ort", ""),
            region=address.get("region", ""),
            published=_parse_date(item.get("datumErsteVeroeffentlichung")),
            start_date=_parse_date(start),
            occupations=[o for o in occupations if o],
            raw=item,
        )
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
        occupations=[item["beruf"]] if item.get("beruf") else [],
        raw=item,
    )


class JobSearchClient:
    def __init__(self, delay_seconds: float = 0.25, timeout_seconds: int = 30):
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": API_KEY, "User-Agent": "ausbildung-bot/1.0"})
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds
        self.search_path: str | None = None
        self.detail_path: str | None = None
        self.detail_disabled = False
        self.detail_failures = 0
        self.last_detail_status = ""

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
            data = self._search_page(params)
            items = _extract_items(data)
            jobs.extend(_job_from_search_item(item) for item in items)
            total = int(data.get("maxErgebnisse") or 0)
            if not items or page * page_size >= total:
                break
        return jobs

    def _search_page(self, params: dict) -> dict:
        if self.search_path:
            return self._get(self.search_path, params)
        last_error: Exception | None = None
        for path in SEARCH_PATHS:
            try:
                data = self._get(path, params)
            except requests.HTTPError as error:
                last_error = error
                continue
            self.search_path = path
            return data
        raise last_error or requests.HTTPError("no search endpoint available")

    def fetch_details(self, refnr: str) -> dict:
        if self.detail_disabled:
            self.last_detail_status = "error"
            return {}
        code = base64.b64encode(refnr.encode()).decode()
        paths = [self.detail_path] if self.detail_path else DETAIL_PATHS
        not_found = 0
        for path in paths:
            try:
                data = self._get(path.format(code=code))
            except requests.HTTPError as error:
                not_found += error.response is not None and error.response.status_code == 404
                continue
            except (requests.RequestException, ValueError):
                continue
            self.detail_path = path
            self.detail_failures = 0
            self.last_detail_status = "ok"
            return data
        if not_found == len(paths):
            self.last_detail_status = "not_found"
            return {}
        self.last_detail_status = "error"
        self.detail_failures += 1
        if self.detail_failures >= MAX_DETAIL_FAILURES:
            self.detail_disabled = True
        return {}

    def fetch_description(self, job: Job) -> str:
        data = self.fetch_details(job.refnr)
        if not data:
            return ""
        education = data.get("geforderterBildungsabschluss")
        description = _extract_description(data)
        return f"{description}\nGeforderter Bildungsabschluss: {education}" if education else description

    def probe(self, output_dir, query: str = "Metallbauer") -> list[str]:
        import json
        output_dir.mkdir(parents=True, exist_ok=True)
        params = {"was": query, "angebotsart": OFFER_TYPE_APPRENTICESHIP, "page": 1, "size": 3}
        response = self.session.get(f"{BASE_URL}{SEARCH_PATHS[0]}", params=params, timeout=self.timeout_seconds)
        lines = [f"{SEARCH_PATHS[0]}: HTTP {response.status_code}"]
        if not response.ok:
            return lines
        data = response.json()
        (output_dir / "probe_search.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        items = _extract_items(data)
        if not items:
            return lines
        item = items[0]
        candidates = [str(v) for k, v in item.items() if isinstance(v, (str, int)) and any(t in k.lower() for t in ("refnr", "referenz", "id", "hash", "nummer"))]
        lines.append(f"id-like fields: {candidates}")
        for value in candidates:
            code = base64.b64encode(value.encode()).decode()
            for path in DETAIL_PATHS:
                for identifier in (value, code):
                    url = f"{BASE_URL}{path.format(code=identifier)}"
                    detail = self.session.get(url, timeout=self.timeout_seconds)
                    lines.append(f"{path.format(code=identifier)}: HTTP {detail.status_code}")
                    if detail.ok:
                        (output_dir / "probe_detail.json").write_text(detail.text, encoding="utf-8")
                        return lines
        return lines

def _extract_items(data: dict) -> list[dict]:
    for key in ("stellenangebote", "ergebnisliste", "jobs", "results"):
        value = data.get(key)
        if isinstance(value, list):
            return value
    return []


def extract_description(data: dict) -> str:
    return _extract_description(data)


def _extract_description(data: dict) -> str:
    for key in ("stellenangebotsBeschreibung", "stellenbeschreibung", "stellenangebotsbeschreibung", "beschreibung"):
        value = data.get(key)
        if value:
            return value
    return ""
