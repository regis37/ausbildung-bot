from dataclasses import dataclass, field
from datetime import date

JOB_PAGE_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"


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
