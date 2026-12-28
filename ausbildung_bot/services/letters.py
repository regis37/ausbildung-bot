from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from .. import storage
from ..config import OUTPUT_DIR, Candidate
from ..core.jobs import JOB_PAGE_URL
from ..integrations.jobboard import JobSearchClient, extract_description

APPLY_COLUMN = "Apply (x)"


@dataclass
class SelectedOffer:
    candidate: Candidate
    refnr: str
    title: str
    employer: str
    city: str
    start: str
    emails: str

    @property
    def folder(self) -> Path:
        return storage.current().application_folder(self.candidate.id, self.refnr)


def latest_report(output_dir: Path = OUTPUT_DIR) -> Path | None:
    reports = sorted(output_dir.glob("*_offers.xlsx"))
    return reports[-1] if reports else None


def read_selected_offers(report: Path, candidates: list[Candidate]) -> list[SelectedOffer]:
    by_name = {candidate.name: candidate for candidate in candidates}
    workbook = load_workbook(report, read_only=True)
    selected: list[SelectedOffer] = []
    for sheet in workbook.worksheets:
        candidate = by_name.get(sheet.title.removesuffix(" - more"))
        if candidate is None:
            continue
        rows = sheet.iter_rows(values_only=True)
        header = [str(value or "") for value in next(rows, [])]
        if APPLY_COLUMN not in header:
            continue
        column = {name: index for index, name in enumerate(header)}
        for row in rows:
            if not str(row[column[APPLY_COLUMN]] or "").strip():
                continue
            selected.append(SelectedOffer(
                candidate=candidate,
                refnr=str(row[column["Refnr"]]),
                title=str(row[column["Title"]] or ""),
                employer=str(row[column["Employer"]] or ""),
                city=str(row[column["City"]] or ""),
                start=str(row[column["Start"]] or ""),
                emails=str(row[column["Email"]] or ""),
            ))
    return selected


def _address(details: dict) -> str:
    locations = details.get("stellenlokationen") or [{}]
    address = locations[0].get("adresse") or {}
    street = " ".join(filter(None, [address.get("strasse"), address.get("hausnummer")]))
    city = " ".join(filter(None, [address.get("plz"), address.get("ort")]))
    return ", ".join(filter(None, [street, city]))


def render_offer(offer: SelectedOffer, details: dict) -> str:
    description = extract_description(details) or "(description not available)"
    lines = [
        f"# {offer.title}",
        "",
        f"- Candidate: {offer.candidate.name} ({offer.candidate.id})",
        f"- Employer: {offer.employer or ' '.join((details.get('firma') or '').split())}",
        f"- Occupation: {details.get('hauptberuf') or ''}",
        f"- Address: {_address(details) or offer.city}",
        f"- Start: {offer.start}",
        f"- Email: {offer.emails or '(none in ad)'}",
        f"- Required school degree: {details.get('geforderterBildungsabschluss') or 'not specified'}",
        f"- Reference: {offer.refnr}",
        f"- Link: {JOB_PAGE_URL.format(refnr=offer.refnr)}",
        "",
        "## Description",
        "",
        description.strip(),
        "",
    ]
    return "\n".join(lines)


def prepare_letters(offers: list[SelectedOffer], client: JobSearchClient) -> list[Path]:
    written: list[Path] = []
    for offer in offers:
        offer.folder.mkdir(parents=True, exist_ok=True)
        path = offer.folder / "offer.md"
        if not path.exists():
            path.write_text(render_offer(offer, client.fetch_details(offer.refnr)), encoding="utf-8")
        written.append(path)
    return written
