from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

STYLES = getSampleStyleSheet()
BODY = ParagraphStyle("Body", parent=STYLES["Normal"], fontName="Helvetica", fontSize=10.5, leading=14.5, spaceAfter=7)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=9.5, leading=12.5, spaceAfter=0)
RIGHT = ParagraphStyle("Right", parent=SMALL, alignment=TA_RIGHT)
BOLD = ParagraphStyle("Bold", parent=BODY, fontName="Helvetica-Bold")
TITLE = ParagraphStyle("Title", parent=BODY, fontName="Helvetica-Bold", fontSize=20, leading=24, spaceAfter=4)
SECTION = ParagraphStyle("Section", parent=BODY, fontName="Helvetica-Bold", fontSize=12, textColor=colors.HexColor("#1F4E78"), spaceBefore=10, spaceAfter=4)
ACCENT = colors.HexColor("#1F4E78")


def _p(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def _document(path: Path) -> SimpleDocTemplate:
    path.parent.mkdir(parents=True, exist_ok=True)
    return SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2.3 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm)


def display_name(profile: dict) -> str:
    return profile.get("full_name") or profile["name"]


def contact_lines(profile: dict) -> list[str]:
    contact = profile.get("contact") or {}
    mailbox = profile.get("mailbox") or {}
    lines = [display_name(profile)]
    lines += [line for line in (contact.get("address") or "").split("\n") if line]
    if contact.get("phone"):
        lines.append(f"Tel.: {contact['phone']}")
    email = contact.get("email") or mailbox.get("address")
    if email:
        lines.append(f"E-Mail: {email}")
    return lines


def render_letter(profile: dict, recipient: list[str], subject: str, body: str, path: Path, today: date | None = None) -> Path:
    today = today or date.today()
    place = (profile.get("contact") or {}).get("city")
    date_line = f"{place}, {today:%d.%m.%Y}" if place else today.strftime("%d.%m.%Y")
    story = [
        _p("\n".join(contact_lines(profile)), RIGHT),
        Spacer(1, 0.8 * cm),
        _p("\n".join(recipient), SMALL),
        Spacer(1, 0.8 * cm),
        _p(date_line, RIGHT),
        Spacer(1, 0.6 * cm),
        _p(subject, BOLD),
        Spacer(1, 0.2 * cm),
    ]
    story += [_p(paragraph.strip()) for paragraph in body.split("\n\n") if paragraph.strip()]
    _document(path).build(story)
    return path


def _row(left: str, right: str, details: list[str] | str | None = None) -> list:
    content = [_p(right, BOLD)]
    if isinstance(details, str) and details:
        content.append(_p(details, SMALL))
    elif details:
        content += [_p(f"• {item}", SMALL) for item in details]
    return [_p(left, SMALL), content]


def _table(rows: list[list]) -> Table:
    table = Table(rows, colWidths=[3.4 * cm, 13.3 * cm])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def render_cv(profile: dict, path: Path, photo: Path | None = None) -> Path:
    cv = profile.get("cv") or {}
    personal = cv.get("personal") or {}
    header = [_p("Lebenslauf", TITLE), _p(display_name(profile), BOLD)]
    header += [_p(line, SMALL) for line in contact_lines(profile)[1:]]
    if photo and photo.exists():
        top = Table([[header, Image(str(photo), width=3.5 * cm, height=4.5 * cm)]], colWidths=[12.7 * cm, 4 * cm])
        top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story = [top]
    else:
        story = header
    if cv.get("profile"):
        story += [_p("Profil", SECTION), _p(cv["profile"])]
    if personal:
        story += [_p("Persönliche Daten", SECTION), _table([[_p(label, SMALL), _p(value, SMALL)] for label, value in personal.items()])]
    for title, key in (("Praktische Erfahrung", "experience"), ("Schulische und berufliche Ausbildung", "education"), ("Sprachausbildung", "language_training")):
        entries = cv.get(key) or []
        if entries:
            story += [_p(title, SECTION), _table([_row(entry["period"], entry["title"], entry.get("details")) for entry in entries])]
    if cv.get("languages"):
        story += [_p("Sprachkenntnisse", SECTION), _table([[_p(language, SMALL), _p(level, SMALL)] for language, level in cv["languages"].items()])]
    if cv.get("skills"):
        story += [_p("Kenntnisse und Fähigkeiten", SECTION)] + [_p(f"• {item}", SMALL) for item in cv["skills"]]
    if cv.get("interests"):
        story += [_p("Interessen", SECTION), _p(", ".join(cv["interests"]), SMALL)]
    city = (profile.get("contact") or {}).get("city")
    signature = f"{city}, {date.today():%d.%m.%Y}" if city else date.today().strftime("%d.%m.%Y")
    story += [Spacer(1, 0.8 * cm), KeepTogether([_p(signature, SMALL), _p(display_name(profile), SMALL)])]
    _document(path).build(story)
    return path


def merge_pdfs(parts: list[Path], path: Path) -> Path:
    writer = PdfWriter()
    for part in parts:
        for page in PdfReader(str(part)).pages:
            writer.add_page(page)
    writer.compress_identical_objects()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        writer.write(handle)
    return path
