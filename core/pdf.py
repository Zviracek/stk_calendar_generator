"""render_pdf(grid, ...) - ReportLab renderer.

Ported from the legacy CalendarGenerator so the output for the same data is identical
(verified pixel-for-pixel against the published KSJu PK v0.9.5 PDF, see tests).
No Tkinter, no popups: warnings live in Grid.warnings.
"""
from __future__ import annotations

import datetime
import os
from typing import Optional

import reportlab.rl_config
from reportlab.graphics.shapes import Drawing, Group, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table
from reportlab.platypus.flowables import Flowable

from .layout import Grid, ROW_H

reportlab.rl_config.warnOnMissingFontGlyphs = 0

FONT_NAME = "RobotoCondensed"
FONT_BOLD_NAME = "RobotoCondensedBold"
FONT_SIZE = 6
FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")

DEFAULT_STYLE = [
    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ("FONTSIZE", (0, 0), (-1, -1), FONT_SIZE),
    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
    ("LEADING", (0, 0), (-1, -1), 7),
    ("FONTNAME", (0, 0), (-1, -1), FONT_NAME),
]


def ensure_fonts(fonts_dir: str = FONTS_DIR) -> None:
    if FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT_NAME, os.path.join(fonts_dir, "RobotoCondensed-Regular.ttf")))
        pdfmetrics.registerFont(TTFont(FONT_BOLD_NAME, os.path.join(fonts_dir, "RobotoCondensed-Bold.ttf")))


def measure(text: str, size: float, bold: bool = False) -> float:
    ensure_fonts()
    return pdfmetrics.stringWidth(text, FONT_BOLD_NAME if bold else FONT_NAME, size)


def _par_style(size, color, bold):
    return ParagraphStyle("par_style", fontName=FONT_BOLD_NAME if bold else FONT_NAME, fontSize=size,
                          textColor=colors.HexColor(color), alignment=TA_CENTER, leading=6)


class RotatedText(Flowable):
    def __init__(self, text, angle=0):
        super().__init__()
        self.text, self.angle = text, angle

    def draw(self):
        c = self.canv
        c.saveState()
        c.rotate(self.angle)
        c.setFont(FONT_BOLD_NAME, FONT_SIZE)
        c.drawCentredString(0, -2, self.text)
        c.restoreState()


class ParagraphWithCorner(Flowable):
    """Name paragraph + a small date in a corner of the chip (position chosen by layout.place_corner)."""
    def __init__(self, para: Paragraph, chip, cell_w: float, cell_h: float, size: float):
        super().__init__()
        self.para, self.chip, self.cell_w, self.cell_h, self.size = para, chip, cell_w, cell_h, size

    def wrap(self, aw, ah):
        w, h = self.para.wrap(aw, ah)
        self.width, self.height, self._aw, self._h = w, h, aw, h
        return w, h

    def draw(self):
        c, ch = self.canv, self.chip
        self.para.drawOn(c, 0, ch.shift if ch.corner_pos == 'bottom' else -ch.shift)
        pad_x = (self.cell_w - self._aw) / 2             # cell edge relative to the flowable origin
        below = (self.cell_h - self._h) / 2              # free space under / over the name block
        c.saveState()
        c.setFont(FONT_NAME, self.size)
        c.setFillColor(colors.HexColor(ch.fg))
        c.setFillAlpha(0.8)
        x = self._aw + pad_x - 1.6
        y = (-below + 0.9) if ch.corner_pos == "bottom" else (self._h + below - self.size * 0.85 - 0.3)
        c.drawRightString(x, y, ch.corner)
        c.restoreState()


def _chip_table(chips, width):
    from .layout import CORNER_PT
    n = len(chips)
    datas, style = [], list(DEFAULT_STYLE)
    for i, ch in enumerate(chips):
        style.append(("BACKGROUND", (0, i), (0, i), colors.HexColor(ch.bg)))
        par = Paragraph(ch.text.encode("UTF-8"), _par_style(ch.size, ch.fg, ch.bold))
        datas.append([ParagraphWithCorner(par, ch, width, ROW_H / n, CORNER_PT if n == 1 else 3.8) if ch.corner else par])
    return Table(datas, style=style, rowHeights=[ROW_H / n] * n, colWidths=[width])


def _legend(spec, uses_tentative):
    entries = []
    for s in spec.styles:
        if s.key == spec.tentative_key and not uses_tentative:
            continue
        entries.append((s.bg, s.label, s.fg))
    d = Drawing(0, 0)
    x0 = x = -50
    y = 0
    for idx, (color, label, text_color) in enumerate(entries):
        sq, fs = 8, 8
        item = Drawing(sq * 4, sq)
        item.add(Rect(0, 0, sq, sq, fillColor=color, strokeColor=colors.black, strokeWidth=0.25))
        item.add(String(sq + 5, (sq - fs) / 2 + 1, label, fontName=FONT_NAME, fontSize=fs, fillColor=text_color))
        g = Group(item)
        g.translate(x, y)
        d.add(g)
        x += 10 + 20 + pdfmetrics.stringWidth(label, FONT_NAME, 8)
        if (idx + 1) % spec.legend_per_row == 0:
            x, y = x0, y - 16
    return d


def _header_style(spec):
    hr = spec.header_rows
    st = []
    for c in spec.columns:
        if c.tint:
            col = colors.aliceblue if c.tint == "blue" else colors.mistyrose
            st.append(("BACKGROUND", (c.pos, 0), (c.pos, c.rowspan - 1), col))
    st += [
        ("FONTNAME", (3, 0), (-1, 0), FONT_BOLD_NAME),
        ("FONTNAME", (0, 0), (-1, -1), FONT_NAME),
        ("BACKGROUND", (2, hr), (2, -1), colors.whitesmoke),
        ("SPAN", (0, 0), (2, hr - 1)),
        ("NOSPLIT", (0, 0), (2, hr - 1)),
        ("BOX", (0, 0), (-1, -1), 2, colors.gray),
    ]
    for c in spec.columns:
        if c.sep_before:
            st.append(("LINEBEFORE", (c.pos, 0), (c.pos, -1), 1.5, colors.gray))
    st.append(("LINEBEFORE", (-1, 0), (-1, -1), 1.5, colors.gray))
    st.append(("LINEBELOW", (0, hr - 1), (-1, hr - 1), 1.5, colors.gray))
    st.append(("FONTNAME", (0, 0), (-1, 0), FONT_BOLD_NAME))
    for c in spec.columns:
        if c.colspan > 1 or c.rowspan > 1:
            st.append(("SPAN", (c.pos, 0), (c.pos + c.colspan - 1, c.rowspan - 1)))
    if hr == 2:   # sub-header row is regular weight
        st.append(("FONTNAME", (3, 1), (-1, 1), FONT_NAME))
    return st


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_flowables(grid: Grid):
    ensure_fonts()
    spec = grid.spec
    hr = spec.header_rows
    data = [list(r) for r in grid.header]
    for row in grid.rows:
        r = [RotatedText(spec.month_names[row.month].encode("UTF-8"), 90) if row.month else "",
             row.sat.day, row.sun.day] + [None] * (spec.ncols - 3)
        for pos, chips in row.cells.items():
            span_w = spec.column_width * chips[0].colspan
            r[pos] = _chip_table(chips, span_w)
        data.append(r)

    style = [("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
             ("LEADING", (0, 0), (-1, -1), 7)]
    style += DEFAULT_STYLE
    style += _header_style(spec)

    blocks = grid.month_blocks()
    for n, (a, b, _m) in enumerate(blocks):
        a, b = a + hr, b + hr                      # table row indices
        style.append(("NOSPLIT", (0, a), (-1, b)))
        style.append(("SPAN", (0, a), (0, b)))
        if n < len(blocks) - 1:
            style.append(("LINEBELOW", (0, b), (-1, b), 1.5, colors.gray))
    for ri, row in enumerate(grid.rows):           # merged chips
        for pos, chips in row.cells.items():
            if chips[0].colspan > 1:
                style.append(("SPAN", (pos, ri + hr), (pos + chips[0].colspan - 1, ri + hr)))

    col_w = [15, 15, 15] + [spec.column_width] * (spec.ncols - 3)
    row_h = [20] + [ROW_H] * (len(data) - 1)
    table = Table(data, style=style, colWidths=col_w, rowHeights=row_h, repeatRows=hr)
    out = [table]
    if grid.pending:                                   # only when something is unscheduled: baseline output unchanged otherwise
        note_style = ParagraphStyle("pending", fontName=FONT_NAME, fontSize=7.5, leading=9, textColor=colors.HexColor("#333333"))
        out += [Spacer(1, 5), Paragraph("Termín bude upřesněn: " + ", ".join(_esc(n) for n in grid.pending) + ".", note_style), Spacer(1, 9)]
    else:
        out += [Spacer(1, 15)]
    return out + [_legend(spec, grid.uses_tentative)]


def render_pdf(grid: Grid, output_file: str, version: str = "v1", date_str: Optional[str] = None) -> None:
    ensure_fonts()
    spec = grid.spec
    date_str = date_str or datetime.datetime.now().strftime("%d.%m.%Y")

    def header(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT_NAME, 9)
        canvas.drawString(30, doc.pagesize[1] - 18, f"{spec.title} {version}")
        canvas.drawRightString(doc.pagesize[0] - 30, doc.pagesize[1] - 18, date_str)
        canvas.restoreState()

    def footer(canvas, doc):
        canvas.saveState()
        y = 14
        for note in spec.notes:
            canvas.setFillColor(colors.HexColor(note.get("color", "#000000")))
            canvas.setFont(FONT_NAME, 7)
            canvas.drawString(20, y, note.get("text", ""))
            y += 10
        canvas.restoreState()

    def on_later(canvas, doc):          # legacy behaviour kept: notes on pages 2+ only (Appendix A item 10)
        header(canvas, doc)
        footer(canvas, doc)

    doc = SimpleDocTemplate(output_file, title=f"Kalendář {grid.year}", pagesize=landscape(A4),
                            topMargin=26, bottomMargin=16)
    doc.build(build_flowables(grid), onFirstPage=header, onLaterPages=on_later)
