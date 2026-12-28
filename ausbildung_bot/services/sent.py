from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .. import storage
from ..config import OUTPUT_DIR, Candidate
from ..core.jobs import JOB_PAGE_URL
from .applications import parse_offer
from .priority import is_priority_folder
from .reply_log import reply_kind

SENT_DIR = OUTPUT_DIR / "sent"
ANSWER_AFTER = timedelta(minutes=15)  # a send takes a few minutes at most: before that, it may still be going on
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


def answer_wait(status: dict, now: datetime | None = None) -> datetime | None:
    """From when a person may say whether this mail left. None when it is already possible."""
    try:
        answer_from = datetime.fromisoformat(status.get("sent_at") or "") + ANSWER_AFTER
    except ValueError:
        return None
    return answer_from if answer_from > (now or datetime.now()) else None


def unfinished_sends(candidate: Candidate) -> list[dict]:
    """Job board applications in state "sending": going on while "wait" is set, then interrupted, and a person has to
    look in the Sent folder. Priority letters have their own page."""
    store = storage.current()
    rows = []
    for refnr, status in store.statuses(candidate.id).items():
        if status.get("state") != "sending" or is_priority_folder(refnr):
            continue
        offer_file = store.application_folder(candidate.id, refnr) / "offer.md"
        offer = parse_offer(offer_file) if offer_file.exists() else {}
        rows.append({
            "refnr": refnr, "started": status.get("sent_at") or "", "wait": answer_wait(status),
            "employer": offer.get("employer") or refnr, "email": status.get("recipient", ""),
        })
    return sorted(rows, key=lambda row: row["started"])


def settle_interrupted(candidate: Candidate, refnr: str, mail_left: bool, user_name: str) -> None:
    """Records what a person saw in the Sent folder. When the mail did not leave, the offer is free again for the next run."""
    store = storage.current()
    if mail_left:
        store.update_status(candidate.id, refnr, state="sent", error=None)
    else:
        (store.application_folder(candidate.id, refnr) / "sent.eml").unlink(missing_ok=True)
        store.update_status(candidate.id, refnr, state="error", error=f"not in the Sent folder, checked by {user_name}", sent_at=None)
    history = store.history()
    history.set_status(candidate.id, refnr, "applied" if mail_left else "new")
    history.save()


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
