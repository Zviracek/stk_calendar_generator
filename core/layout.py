"""build_grid(spec, events, year) -> Grid.   Pure Python: no DB, no web, no ReportLab.

Both renderers (HTML preview and PDF) draw THIS structure, so what is seen is what is printed.
The rules below are ported 1:1 from the legacy generator (see docs/DOMAIN_RULES in the plan):
  * rows = weekends, from the first Saturday on/after 1 Jan, up to the later of
    (Saturday of the week of the last event, second Saturday of December)
  * an event belongs to the weekend of its Monday-to-Sunday week
  * several chips in one cell share the 18.5 pt row height and lose 2 pt of font size
  * category 'ost' = white background, 2 pt smaller
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Callable, Optional

from .model import (CalendarSpec, Event, CANCELLED, TENTATIVE, UNSCHEDULED, effective_parts)

BASE_FONT = 6
ROW_H = 18.5
CELL_PAD_X = 12            # inner chip table: 6 pt left + 6 pt right (ReportLab default)
CZ_WD = ["po", "út", "st", "čt", "pá", "so", "ne"]


@dataclass
class Chip:
    event_id: int
    text: str
    bg: str
    fg: str
    bold: bool
    size: float
    tentative: bool = False
    corner: Optional[str] = None
    corner_pos: str = 'bottom'          # 'bottom' | 'top' (chosen so it never collides with the name)
    shift: float = 0.0                  # pt the name block is nudged away from the corner (+ up / - down)
    colspan: int = 1
    key: tuple = ()                   # (event_id, part index): identity for merging


@dataclass
class Row:
    sat: dt.date
    sun: dt.date
    month: Optional[int]              # month number on the first weekend of a month
    cells: dict = field(default_factory=dict)       # column pos -> [Chip]
    covered: set = field(default_factory=set)       # column pos covered by a merged chip


@dataclass
class Warn:
    code: str
    message: str
    severity: str = "warn"            # 'warn' | 'info'
    event_id: Optional[int] = None
    date: Optional[dt.date] = None


@dataclass
class Grid:
    spec: CalendarSpec
    year: int
    header: list                      # header rows, each a list of strings (len = spec.ncols)
    rows: list
    warnings: list
    uses_tentative: bool = False
    pending: list = field(default_factory=list)      # names of events without a date yet (printed as a note)

    def month_blocks(self):
        """[(first_row_idx, last_row_idx, month)] over self.rows."""
        out, start, month = [], 0, None
        for i, r in enumerate(self.rows):
            if r.month is not None:
                if month is not None:
                    out.append((start, i - 1, month))
                start, month = i, r.month
        if month is not None:
            out.append((start, len(self.rows) - 1, month))
        return out


# ------------------------------------------------------------------ helpers
def weekend_of(d: dt.date) -> dt.date:
    """Saturday of the Monday-to-Sunday week containing d (Monday event -> NEXT Saturday)."""
    return d - dt.timedelta(days=d.weekday()) + dt.timedelta(days=5)


def second_december_saturday(year: int) -> dt.date:
    d = dt.date(year, 12, 1)
    first = d + dt.timedelta(days=(5 - d.weekday()) % 7)
    return first + dt.timedelta(weeks=1)


def corner_text(ev: Event, mode: str) -> Optional[str]:
    """Small date printed in a corner of the cell (replaces '(25. 7. -)' in names)."""
    if mode == "off":
        return None
    d, e = ev.date, ev.end
    if e and e != d:
        if d.month == e.month:
            return f"{d.day}. – {e.day}. {e.month}."
        return f"{d.day}. {d.month}. – {e.day}. {e.month}."
    if mode == "always" or ev.show_date or d.weekday() != 5:
        return f"{CZ_WD[d.weekday()]} {d.day}. {d.month}."
    return None


def estimate_width(text: str, size: float, bold: bool = False) -> float:
    return len(text) * size * (0.43 if not bold else 0.45)


def _line_widths(text: str, size: float, bold: bool, width: float, measure) -> list:
    """Widths of the wrapped lines of a chip name (explicit <br/> and word wrap)."""
    out = []
    for part in text.replace("<br/>", "\n").split("\n"):
        cur = ""
        for w in part.split():
            trial = (cur + " " + w).strip()
            if cur and measure(trial, size, bold) > width:
                out.append(measure(cur, size, bold)); cur = w
            else:
                cur = trial
        out.append(measure(cur, size, bold))
    return out


def _wrap_lines(text, size, bold, width, measure) -> int:
    return len(_line_widths(text, size, bold, width, measure))


CORNER_PT = 4.6          # font size of the corner date (3.8 in stacked cells)
LEADING = 6              # legacy fixed paragraph leading


def place_corner(chip: Chip, n: int, colwidth: float, measure):
    """Where can the corner date go without touching the name?
    -> ('bottom'|'top', shift)  shift = pt the name block must move away from the corner (0 = none)
    -> None when it cannot fit at all."""
    cs = CORNER_PT if n == 1 else 3.8
    cw = measure(chip.corner, cs, False)
    W, H = colwidth * chip.colspan, ROW_H / n
    widths = _line_widths(chip.text, chip.size, chip.bold, W - CELL_PAD_X, measure)
    free = (H - len(widths) * LEADING) / 2
    need = cs * 1.05 + 0.4
    for pos in ("bottom", "top"):
        if free >= need:
            return pos, 0.0                                        # clear vertical band
        edge = widths[-1] if pos == "bottom" else widths[0]       # nearest text line
        if W / 2 + edge / 2 + 1.5 <= W - 1.5 - cw:
            return pos, 0.0                                        # clear horizontal gap
    if need - free <= free - 0.6:                                  # nudge the name block away
        return "bottom", round(need - free, 2)
    return None


# ------------------------------------------------------------------ main
def build_grid(spec: CalendarSpec, events: list, year: int,
               measure: Optional[Callable] = None, corner_mode: Optional[str] = None,
               pending_note: bool = True) -> Grid:
    from .model import render_header
    measure = measure or estimate_width
    corner_mode = spec.corner_date if corner_mode is None else corner_mode
    warnings: list = []

    # 1. events that appear in this calendar this season ------------------------------
    shown = []   # (event, [ResolvedPart])
    pending: list = []
    for ev in sorted(events, key=lambda e: (e.order_by_cal.get(spec.key, 10**6 + e.order), e.id)):
        if ev.status == CANCELLED:
            continue
        if ev.date is None:                      # not scheduled yet: no row, but mention it when it would appear here
            if pending_note and ev.status == UNSCHEDULED and effective_parts(ev, spec) and ev.name not in pending:
                pending.append(ev.name)
            continue
        if not (ev.date.year == year or ev.last_day.year == year):
            continue
        parts = effective_parts(ev, spec)
        if not parts:
            continue
        shown.append((ev, parts))

    # 2. rows --------------------------------------------------------------------------
    jan1 = dt.date(year, 1, 1)
    first_sat = jan1 + dt.timedelta(days=(5 - jan1.weekday()) % 7)
    dec2 = second_december_saturday(year)
    last = max((ev.last_day for ev, _ in shown if ev.date.year == year), default=None)
    end = dec2 if last is None else max(weekend_of(last), dec2)
    rows, d, last_month = [], first_sat, 0
    while d <= end:
        rows.append(Row(sat=d, sun=d + dt.timedelta(days=1), month=d.month if d.month != last_month else None))
        last_month = d.month
        d += dt.timedelta(weeks=1)
    index = {r.sat: i for i, r in enumerate(rows)}

    # 3. place events -------------------------------------------------------------------
    placed: dict = {}     # (row idx, col pos) -> [(event, part, part_idx)]
    uses_tentative = False
    seen_nocol = set()
    for ev, parts in shown:
        w0, w1 = weekend_of(ev.date), weekend_of(ev.last_day)
        sats, s = [], w0
        while s <= w1:
            sats.append(s); s += dt.timedelta(weeks=1)
        ridx = [index[s] for s in sats if s in index]
        if not ridx:
            warnings.append(Warn("outside_grid", f"„{ev.name}“ ({ev.date}) nemá řádek v tabulce roku {year}.",
                                 event_id=ev.id, date=ev.date))
            continue
        for pi, part in enumerate(parts):
            if not part.cats:
                warnings.append(Warn("no_categories", f"„{ev.name}“ ({ev.date}) nemá žádnou kategorii.",
                                     event_id=ev.id, date=ev.date))
            for cat in part.cats:
                col = spec.column_for(cat, part.level)
                if col is None:
                    if (ev.id, cat) not in seen_nocol:
                        seen_nocol.add((ev.id, cat))
                        warnings.append(Warn("no_column", f"„{ev.name}“ ({ev.date}): kategorie {cat} nemá v kalendáři {spec.title} sloupec, není zobrazena.",
                                             severity="info", event_id=ev.id, date=ev.date))
                    continue
                for ri in ridx:
                    placed.setdefault((ri, col.pos), []).append((ev, part, pi))

    # 4. chips ---------------------------------------------------------------------------
    by_pos = {c.pos: c for c in spec.columns}
    for (ri, pos), items in placed.items():
        n = len(items)
        if n > 2:
            warnings.append(Warn("many_in_cell", f"{n} akcí v jedné buňce ({rows[ri].sat}, sloupec {pos}): {', '.join(i[0].name for i in items)}",
                                 date=rows[ri].sat))
        col = by_pos[pos]
        chips = []
        for ev, part, pi in items:
            tentative = ev.status == TENTATIVE
            uses_tentative |= tentative
            style = spec.style(spec.tentative_key if tentative else part.style)
            bg, fg = (style.bg, style.fg) if style else ("#ffffff", "#000000")
            size = BASE_FONT - (2 if n > 1 else 0)
            if "ost" in part.cats:
                bg, size = "#ffffff", size - 2
            bold = False
            for ts in spec.tag_styles:
                if ts.tag not in part.tags:
                    continue
                if ts.scope_cats and not (set(ts.scope_cats) & set(part.cats) and set(ts.scope_cats) & set(col.cats)):
                    continue
                if ts.color:
                    fg = ts.color
                if ts.bold:
                    bold = True
            chips.append(Chip(event_id=ev.id, text=part.name, bg=bg, fg=fg, bold=bold, size=size,
                              tentative=tentative, corner=corner_text(ev, corner_mode), key=(ev.id, pi)))
        rows[ri].cells[pos] = chips

    # 5. optional horizontal merge: adjacent columns with an IDENTICAL cell (one chip or a whole stack) ---
    if spec.merge_adjacent:
        for row in rows:
            sig = {pos: tuple((c.key, _look(c)) for c in chips) for pos, chips in row.cells.items()}
            poss, run = sorted(row.cells), []
            for p in poss + [None]:
                if run and p is not None and p == run[-1] + 1 and sig[p] == sig[run[0]]:
                    run.append(p); continue
                if len(run) > 1:
                    for c in row.cells[run[0]]:
                        c.colspan = len(run)
                    for q in run[1:]:
                        del row.cells[q]; row.covered.add(q)
                run = [p] if p is not None else []

    # 5b. per-chip checks that need the final width: overflow, corner placement -----------------------
    for ri, row in enumerate(rows):
        for pos, chips in row.cells.items():
            n = len(chips)
            for chip in chips:
                W = spec.column_width * chip.colspan
                need = _wrap_lines(chip.text, chip.size, chip.bold, W - CELL_PAD_X, measure) * chip.size * 1.15
                if need > ROW_H / n - 2 and n <= 2:
                    warnings.append(Warn("overflow", f"„{chip.text}“ se nevejde do buňky ({row.sat}, {by_pos[pos].header.splitlines()[0] if by_pos[pos].header else pos}).",
                                         event_id=chip.event_id, date=row.sat))
                if chip.corner:
                    where = place_corner(chip, n, spec.column_width, measure)
                    if where is None:
                        warnings.append(Warn("corner_hidden", f"Datum „{chip.corner}“ u „{chip.text}“ se nevejde do rohu buňky ({row.sat}); doplňte ho do názvu nebo zvětšete buňku.",
                                             event_id=chip.event_id, date=row.sat))
                        chip.corner = None
                    else:
                        chip.corner_pos, chip.shift = where

    # 6. further warnings ---------------------------------------------------------------
    names: dict = {}
    for ev, _ in shown:
        names.setdefault((ev.name.lower().strip(), ev.date), []).append(ev)
    for (nm, d_), evs in names.items():
        if len(evs) > 1:
            warnings.append(Warn("duplicate", f"Možný duplikát: „{evs[0].name}“ dvakrát dne {d_}.", event_id=evs[0].id, date=d_))
    for ev, _ in shown:
        if ev.status == TENTATIVE:
            warnings.append(Warn("tentative", f"Nepotvrzeno: „{ev.name}“ ({ev.date}).", severity="info", event_id=ev.id, date=ev.date))

    # 7. header rows ---------------------------------------------------------------------
    h0 = ["Datum", "", ""] + ["" if c.covered else render_header(c.header, year) for c in spec.columns]
    header = [h0]
    if spec.header_rows == 2:
        header.append(["", "", ""] + [c.subheader for c in spec.columns])
    return Grid(spec=spec, year=year, header=header, rows=rows, warnings=warnings, uses_tentative=uses_tentative, pending=pending)


def _look(c: Chip) -> tuple:
    return (c.text, c.bg, c.fg, c.bold, c.size, c.corner)
