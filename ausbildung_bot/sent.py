from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from . import storage
from .api import JOB_PAGE_URL
from .applications import parse_offer
from .config import OUTPUT_DIR, Candidate
from .services.reply_log import reply_kind

SENT_DIR = OUTPUT_DIR / "sent"
COLUMNS = [("No", 5), ("Sent", 17), ("Employer", 40), ("Position", 45), ("E-mail", 34), ("Reply", 17), ("Reply from", 30), ("Reply subject", 45), ("Reply type", 16), ("Outcome", 13), ("Reference", 22), ("Link", 12)]
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
REPLY_FILL = PatternFill("solid", fgColor="C6EFCE")


def _when(value: str | None) -> str:
    return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M") if value else ""


def sent_applications(candidate: Candidate) -> list[dict]:
    store = storage.current()
    rows = []
    for refnr, status in store.statuses(candidate.id).items():
        if status.get("state") != "sent":
            continue
        folder = store.application_folder(candidate.id, refnr)
        offer = parse_offer(folder / "offer.md") if (folder / "offer.md").exists() else {}
        rows.append({
            "sent": status.get("sent_at") or status.get("drafted_at") or "",
            "employer": offer.get("employer", ""),
            "position": offer.get("title", ""),
            "email": status.get("recipient", ""),
            "reply": status.get("reply_at", ""),
            "reply_from": status.get("reply_from", ""),
            "reply_subject": status.get("reply_subject", ""),
            "reply_kind": reply_kind(status) or "",
            "outcome": status.get("outcome", ""),
            "refnr": refnr,
            "link": offer.get("link") or JOB_PAGE_URL.format(refnr=refnr),
        })
    return sorted(rows, key=lambda row: row["sent"])


def write_sent_list(candidate: Candidate, rows: list[dict], output_dir: Path = SENT_DIR) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = candidate.name[:31]
    sheet.append([name for name, _ in COLUMNS])
    for index, (_, width) in enumerate(COLUMNS, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        sheet.column_dimensions[cell.column_letter].width = width
    for number, row in enumerate(rows, start=1):
        sheet.append([number, _when(row["sent"]), row["employer"], row["position"], row["email"], _when(row["reply"]), row["reply_from"], row["reply_subject"], row["reply_kind"], row["outcome"], row["refnr"], "open"])
        link = sheet.cell(row=number + 1, column=len(COLUMNS))
        link.hyperlink = row.get("link") or JOB_PAGE_URL.format(refnr=row["refnr"])
        link.font = Font(color="0563C1", underline="single")
        if row["reply"]:
            for cell in sheet[number + 1]:
                cell.fill = REPLY_FILL
    sheet.freeze_panes = "A2"
    path = output_dir / f"{candidate.id}.xlsx"
    workbook.save(path)
    return path
