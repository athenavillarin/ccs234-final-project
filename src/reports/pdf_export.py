# pdf report export (reportlab)
from pathlib import Path
from xml.sax.saxutils import escape

from .report import TABLE_COLUMNS, device_row, sorted_devices, summary_rows, timestamp

# reportlab is only needed when a pdf is exported, so a missing install must not stop the app starting
try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    REPORTLAB_MISSING = False
except ImportError:
    REPORTLAB_MISSING = True

# column widths in millimetres, in TABLE_COLUMNS order; they add up to the usable page width
COLUMN_WIDTHS_MM = (28, 42, 36, 55, 16, 17, 17, 17, 45)
MARGIN_MM = 12

# colours used in the report
HEADER_COLOR = "#2b5797"
STRIPE_COLOR = "#f3f6fa"
UP_COLOR = "#1e8e3e"
DOWN_COLOR = "#c5221f"


# paragraph text that is safe for reportlab: markup characters escaped, and characters the
# built-in fonts cannot draw (they would show as black boxes) replaced with "?"
def clean(text):
    return escape(str(text).encode("cp1252", "replace").decode("cp1252"))


# draws the footer with the page number on every page
def draw_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(MARGIN_MM * mm, 8 * mm, "Network Monitoring and Performance Analysis System")
    canvas.drawRightString(doc.pagesize[0] - MARGIN_MM * mm, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


# the summary as a two-column table, or a note when there is none
def summary_table(summary, styles):
    rows = summary_rows(summary)
    if not rows:
        return Paragraph("No summary available.", styles["Normal"])
    data = [[Paragraph(f"<b>{clean(label)}</b>", styles["cell"]), Paragraph(clean(text), styles["cell"])]
            for label, text in rows]
    table = Table(data, colWidths=[60 * mm, 40 * mm], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor(STRIPE_COLOR)]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return table


# the device and ping results table, with the header row repeated on every page
def device_table(devices, styles):
    rows = [device_row(device) for device in sorted_devices(devices)]
    if not rows:
        return Paragraph("No devices found.", styles["Normal"])
    data = [[Paragraph(f"<b>{clean(heading)}</b>", styles["header"]) for _, heading in TABLE_COLUMNS]]
    for row in rows:
        cells = []
        for key, _ in TABLE_COLUMNS:
            text = clean(row[key])
            if key == "status":
                color = UP_COLOR if row[key] == "UP" else DOWN_COLOR
                text = f'<font color="{color}"><b>{text}</b></font>'
            cells.append(Paragraph(text, styles["center"] if key in ("status", "avg", "max", "loss") else styles["cell"]))
        data.append(cells)
    table = Table(data, colWidths=[w * mm for w in COLUMN_WIDTHS_MM], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(HEADER_COLOR)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(STRIPE_COLOR)]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


# writes a pdf report with devices, ping results and summary, returns its path
def export_pdf(devices, summary, path):
    if REPORTLAB_MISSING:
        raise RuntimeError("reportlab is not installed. Run: pip install reportlab")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    base = getSampleStyleSheet()
    styles = {
        "Normal": base["Normal"],
        "title": base["Title"],
        "heading": ParagraphStyle("heading", parent=base["Heading2"], spaceBefore=10, spaceAfter=6),
        "muted": ParagraphStyle("muted", parent=base["Normal"], textColor=colors.grey),
        "cell": ParagraphStyle("cell", parent=base["Normal"], fontSize=8, leading=10),
        "center": ParagraphStyle("center", parent=base["Normal"], fontSize=8, leading=10, alignment=TA_CENTER),
        "header": ParagraphStyle("header", parent=base["Normal"], fontSize=8, leading=10, textColor=colors.white),
    }

    doc = SimpleDocTemplate(
        str(path), pagesize=landscape(A4),
        leftMargin=MARGIN_MM * mm, rightMargin=MARGIN_MM * mm, topMargin=14 * mm, bottomMargin=16 * mm,
        title="Network Monitoring Report", author="Network Monitoring and Performance Analysis System",
    )
    story = [
        Paragraph("Network Monitoring Report", styles["title"]),
        Paragraph(f"Generated {timestamp()}", styles["muted"]),
        Spacer(1, 4 * mm),
        Paragraph("Summary", styles["heading"]),
        summary_table(summary, styles),
        Paragraph("Devices and ping results", styles["heading"]),
        device_table(devices, styles),
    ]
    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return path
