"""Excel, PDF aur screen report."""
import io
from collections import defaultdict
from datetime import date, time
from html import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from db import today

COLS = [("date", "DATE", 14), ("vehicle", "VEHICLE", 17), ("material", "MATERIAL", 20),
        ("net_wt", "NET WT. (MT)", 15), ("time", "TIME", 10), ("driver", "DRIVER", 18)]
EXTRA = [("challan", "CHALLAN NO.", 16), ("remark", "REMARK", 22)]
STATUS = {"EXPIRED": ("#C62828", "EXPIRED"), "RENEW": ("#B45309", "RENEW KAREIN"),
          "OK": ("#2E7D32", "OK")}


def dmy(s):
    return date.fromisoformat(s).strftime("%d-%m-%Y") if s else ""


def cols_for(extra):
    return COLS + [c for c in EXTRA if c[0] in extra]


def cell(r, k):
    return dmy(r[k]) if k == "date" else f"{r[k]:.3f}" if k == "net_wt" else str(r[k])


def total(rows):
    return round(sum(r["net_wt"] for r in rows), 3)


def summary(rows, key):
    d = defaultdict(lambda: [0, 0.0])
    for r in rows:
        d[r[key]][0] += 1
        d[r[key]][1] += r["net_wt"]
    return sorted(((k, n, round(w, 3)) for k, (n, w) in d.items()), key=lambda t: -t[1])


def html(rows, title, extra, hl):
    cols = cols_for(extra)
    h = ["""<style>.tr{border-collapse:collapse;width:100%;background:#000;color:#fff;
    font:600 14px Arial,sans-serif;text-align:center}.tr td,.tr th{border:1px solid #4a4a4a;
    padding:5px 8px;white-space:nowrap}.tr .hl{background:#1257B0;color:#00FF2A}
    .tr .t td{background:#00E600;color:#000;font-weight:700}</style>
    <div style="overflow-x:auto"><table class="tr">""",
         f'<tr><th colspan="{len(cols)}" style="font-size:16px">{escape(title)}</th></tr><tr>']
    h += [f"<th>{c[1]}</th>" for c in cols] + ["</tr>"]
    for r in rows:
        h.append("<tr>" + "".join(
            f'<td{" class=hl" if c[0] == "vehicle" and r["vehicle"] in hl else ""}>'
            f"{escape(cell(r, c[0]))}</td>" for c in cols) + "</tr>")
    h.append(f'<tr class="t"><td>TOTAL</td><td></td><td>{len(rows)} TRIPS</td>'
             f'<td>{total(rows):.3f}</td>' + "<td></td>" * (len(cols) - 4) + "</tr></table></div>")
    return "".join(h)


def excel(rows, title, extra, hl, company="", dark=True):
    cols = cols_for(extra)
    wb = Workbook()
    ws = wb.active
    ws.title = "Trip Report"
    bg, fg, ln = ("000000", "FFFFFF", "4A4A4A") if dark else ("FFFFFF", "000000", "999999")
    side = Side(style="thin", color=ln)
    box, mid = Border(side, side, side, side), Alignment("center", "center")

    def put(sh, r, c, v, fill=bg, color=fg, size=11, fmt=None):
        x = sh.cell(r, c, v)
        if isinstance(v, str):
            x.data_type = "s"
        x.fill, x.font = PatternFill("solid", fgColor=fill), Font("Arial", size, bold=True, color=color)
        x.border, x.alignment = box, mid
        if fmt:
            x.number_format = fmt

    n, r = len(cols), 0
    for text, size in ([(company, 14)] if company else []) + [(title, 12)]:
        r += 1
        for c in range(1, n + 1):
            put(ws, r, c, text if c == 1 else None, size=size)
        ws.merge_cells(start_row=r, end_row=r, start_column=1, end_column=n)
    r += 1
    for i, (_, label, w) in enumerate(cols, 1):
        put(ws, r, i, label)
        ws.column_dimensions[get_column_letter(i)].width = w
    head = r
    ws.freeze_panes = ws.cell(r + 1, 1)
    for t in rows:
        r += 1
        for i, (k, _, _) in enumerate(cols, 1):
            v, fmt = t[k], None
            if k == "date":
                v, fmt = date.fromisoformat(v), "DD-MM-YYYY"
            elif k == "net_wt":
                fmt = "0.000"
            elif k == "time":
                v, fmt = time.fromisoformat(v), "HH:MM"
            on = k == "vehicle" and v in hl
            put(ws, r, i, v, *(("1257B0", "00FF2A") if on else ()), fmt=fmt)
    if rows:
        ws.auto_filter.ref = f"A{head}:{get_column_letter(n)}{r}"
    r += 1
    for i in range(1, n + 1):
        put(ws, r, i, {1: "TOTAL", 3: f"{len(rows)} TRIPS", 4: total(rows)}.get(i),
            "00E600", "000000", fmt="0.000" if i == 4 else None)
    ws.print_title_rows = f"{head}:{head}"
    ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 9, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    s = wb.create_sheet("Summary")
    r = 1
    for key, label in (("vehicle", "VEHICLE"), ("material", "MATERIAL"), ("driver", "DRIVER")):
        for i, v in enumerate((label, "TRIPS", "NET WT. (MT)"), 1):
            put(s, r, i, v, "1257B0", "FFFFFF")
        for a, b, w in summary(rows, key):
            r += 1
            for i, v in enumerate((a, b, w), 1):
                put(s, r, i, v, "FFFFFF", "000000", fmt="0.000" if i == 3 else None)
        r += 2
    for col, w in zip("ABC", (24, 10, 16)):
        s.column_dimensions[col].width = w
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _p(size, color=colors.black, bold=True, align=1):
    return ParagraphStyle("x", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                          leading=size * 1.25, textColor=color, alignment=align)


def _build(story, wide=False):
    b = io.BytesIO()

    def foot(cv, d):
        cv.setFont("Helvetica", 8)
        cv.setFillColor(colors.grey)
        cv.drawString(12 * mm, 7 * mm, "Printed: " + today().strftime("%d-%m-%Y"))
        cv.drawRightString(d.pagesize[0] - 12 * mm, 7 * mm, f"Page {d.page}")

    SimpleDocTemplate(b, pagesize=landscape(A4) if wide else A4, leftMargin=12 * mm,
                      rightMargin=12 * mm, topMargin=11 * mm, bottomMargin=13 * mm
                      ).build(story, onFirstPage=foot, onLaterPages=foot)
    return b.getvalue()


def pdf(rows, title, extra, hl, company="", dark=False):
    cols = cols_for(extra)
    wide = len(cols) > 6
    avail = (landscape(A4) if wide else A4)[0] - 24 * mm
    tot = sum(c[2] for c in cols)
    widths = [avail * c[2] / tot for c in cols]
    bg, fg = (colors.black, colors.white) if dark else (colors.white, colors.black)
    body = lambda s, c=fg: Paragraph(escape(s), _p(9.5, c))
    data = [[c[1] for c in cols]]
    style = [("BACKGROUND", (0, 0), (-1, -1), bg), ("TEXTCOLOR", (0, 0), (-1, -1), fg),
             ("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 9.5), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("GRID", (0, 0), (-1, -1), .5, colors.HexColor("#777777")),
             ("TOPPADDING", (0, 0), (-1, -1), 2.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1257B0")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white)]
    for i, r in enumerate(rows, 1):
        on = r["vehicle"] in hl
        data.append([body(cell(r, c[0]), colors.HexColor("#00FF2A") if on and c[0] == "vehicle" else fg)
                     for c in cols])
        if on:
            style.append(("BACKGROUND", (1, i), (1, i), colors.HexColor("#1257B0")))
    data.append(["TOTAL", "", f"{len(rows)} TRIPS", f"{total(rows):.3f}"] + [""] * (len(cols) - 4))
    style += [("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#00E600")),
              ("TEXTCOLOR", (0, -1), (-1, -1), colors.black)]
    story = ([Paragraph(escape(company), _p(15))] if company else []) + [
        Paragraph(escape(title), _p(12)), Spacer(1, 3 * mm),
        Table(data, widths, repeatRows=1, style=TableStyle(style)), Spacer(1, 5 * mm)]
    for key, label in (("vehicle", "VEHICLE"), ("material", "MATERIAL"), ("driver", "DRIVER")):
        d = [[label, "TRIPS", "NET WT. (MT)"]] + [
            [Paragraph(escape(a), _p(9, align=0)), n, f"{w:.3f}"] for a, n, w in summary(rows, key)]
        t = Table(d, [70 * mm, 25 * mm, 35 * mm], hAlign="LEFT", repeatRows=1, style=TableStyle([
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E3ECF8")), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("GRID", (0, 0), (-1, -1), .4, colors.grey),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        story += [KeepTogether(t) if len(d) < 30 else t, Spacer(1, 4 * mm)]
    return _build(story, wide)


def papers_pdf(rows, days_text, company=""):
    d = [["TRUCK", "PAPER", "NUMBER", "EXPIRY", "HALAT", "STATUS"]]
    st = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 10), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1257B0")),
          ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), .5, colors.grey),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for r in rows:
        c, label = STATUS[r["status"]]
        d.append([Paragraph(escape(str(v)), _p(9.5, bold=False, align=0)) for v in
                  (r["truck"], r["type"], r["number"], dmy(r["expiry"]), days_text(r["days"]))]
                 + [Paragraph(label, _p(9.5, colors.HexColor(c)))])
    w = [40, 48, 62, 28, 55, 38]
    return _build(([Paragraph(escape(company), _p(15))] if company else []) + [
        Paragraph("Truck Papers - Expiry Report", _p(12)), Spacer(1, 4 * mm),
        Table(d, [i * mm for i in w], repeatRows=1, style=TableStyle(st))], True)
