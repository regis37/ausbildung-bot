from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle

ACCENT = colors.HexColor("#1F4E78")
base = getSampleStyleSheet()["Normal"]
BODY = ParagraphStyle("b", parent=base, fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6, alignment=TA_LEFT)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.5, leading=11, textColor=colors.HexColor("#555555"))
TITLE = ParagraphStyle("t", parent=BODY, fontName="Helvetica-Bold", fontSize=22, leading=27, textColor=ACCENT, spaceAfter=4)
SUB = ParagraphStyle("st", parent=BODY, fontSize=12, leading=16, textColor=colors.HexColor("#444444"), spaceAfter=14)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=ACCENT, spaceBefore=14, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=colors.HexColor("#222222"), spaceBefore=10, spaceAfter=4)
LABEL = ParagraphStyle("l", parent=BODY, fontName="Helvetica-Bold", fontSize=9.5, textColor=ACCENT, spaceAfter=1, spaceBefore=3)
CODE = ParagraphStyle("c", parent=base, fontName="Courier", fontSize=8.2, leading=10.4, textColor=colors.HexColor("#E2E8F0"))
BOX = ParagraphStyle("x", parent=BODY, fontSize=9.5, leading=13, spaceAfter=0)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9, leading=12, spaceAfter=0)

story = []


def p(text, style=BODY):
    story.append(Paragraph(text, style))


def h1(text):
    story.append(Paragraph(text, H1))


def h2(text):
    story.append(Paragraph(text, H2))


def bullets(items):
    for item in items:
        story.append(Paragraph(item, BODY, bulletText="-"))


def code(text):
    block = Preformatted(text.strip("\n"), CODE)
    table = Table([[block]], colWidths=[16.4 * cm])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F172A")), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story.append(table)
    story.append(Spacer(1, 6))


def box(title, text, color="#EAF2FB"):
    content = [Paragraph(f"<b>{title}</b>", BOX), Paragraph(text, BOX)]
    table = Table([[content]], colWidths=[16.4 * cm])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(color)), ("LINEBEFORE", (0, 0), (0, -1), 3, ACCENT), ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story.append(KeepTogether([table, Spacer(1, 8)]))


def step(number, title, goal, commands, why, interview=None, learned=None):
    h2(f"{number}. {title}")
    story.append(Paragraph("Goal", LABEL))
    p(goal)
    if commands:
        story.append(Paragraph("How", LABEL))
        code(commands)
    story.append(Paragraph("Why this way", LABEL))
    if isinstance(why, list):
        bullets(why)
    else:
        p(why)
    if learned:
        box("What it taught me", learned, "#FFF7E6")
    if interview:
        box("In an interview, I say", interview)


def table(rows, widths):
    data = [[Paragraph(cell, CELL) for cell in row] for row in rows]
    grid = Table(data, colWidths=[width * cm for width in widths], repeatRows=1)
    grid.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D0D7E2")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    for index in range(1, len(rows)):
        if index % 2 == 0:
            grid.setStyle(TableStyle([("BACKGROUND", (0, index), (-1, index), colors.HexColor("#F5F8FC"))]))
    story.append(grid)
    story.append(Spacer(1, 8))


def header_row(rows):
    rows[0] = [f"<font color='white'><b>{cell}</b></font>" for cell in rows[0]]
    return rows


def build(out: str, title: str, footer_text: str) -> None:
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawString(2 * cm, 1.2 * cm, footer_text)
        canvas.drawRightString(19 * cm, 1.2 * cm, f"page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(out, pagesize=A4, leftMargin=2.3 * cm, rightMargin=2.3 * cm, topMargin=2 * cm, bottomMargin=2 * cm, title=title, author="Regis Tsafack").build(story, onFirstPage=footer, onLaterPages=footer)
    print(out)
