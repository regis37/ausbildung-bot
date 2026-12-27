from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..core.scoring import ScoredJob

COLUMNS = [
    ("Apply (x)", 10),
    ("Score", 8),
    ("Title", 45),
    ("Employer", 35),
    ("City", 20),
    ("Region", 20),
    ("Start", 12),
    ("Published", 12),
    ("Email", 32),
    ("Link", 12),
    ("Notes", 30),
    ("Reasons", 70),
    ("Refnr", 22),
]

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HIGH_FILL = PatternFill("solid", fgColor="C6EFCE")
MEDIUM_FILL = PatternFill("solid", fgColor="FFEB9C")


def _format_date(value: date | None) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def write_report(results: dict[str, list[tuple[ScoredJob, str]]], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    workbook.remove(workbook.active)
    for candidate_name, rows in results.items():
        sheet = workbook.create_sheet(candidate_name[:31])
        for index, (title, width) in enumerate(COLUMNS, start=1):
            cell = sheet.cell(row=1, column=index, value=title)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = HEADER_FILL
            sheet.column_dimensions[get_column_letter(index)].width = width
        sheet.freeze_panes = "C2"
        for row_index, (scored, note) in enumerate(rows, start=2):
            job = scored.job
            values = [
                "",
                scored.score,
                job.title,
                job.employer,
                job.city,
                job.region,
                _format_date(job.start_date),
                _format_date(job.published),
                ", ".join(scored.emails),
                "open",
                note,
                "; ".join(scored.reasons),
                job.refnr,
            ]
            for col_index, value in enumerate(values, start=1):
                cell = sheet.cell(row=row_index, column=col_index, value=value)
                cell.alignment = Alignment(vertical="top", wrap_text=col_index in (3, 12))
            link = sheet.cell(row=row_index, column=10)
            link.hyperlink = job.url
            link.font = Font(color="0563C1", underline="single")
            fill = HIGH_FILL if scored.score >= 70 else MEDIUM_FILL if scored.score >= 55 else None
            if fill:
                sheet.cell(row=row_index, column=2).fill = fill
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(1, len(rows) + 1)}"
    if not workbook.sheetnames:
        workbook.create_sheet("No results")
    path = output_dir / f"{date.today():%Y-%m-%d}_offers.xlsx"
    workbook.save(path)
    return path
