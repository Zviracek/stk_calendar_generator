"""Glue between the database and core: build a calendar, render PDF/HTML bytes."""
from __future__ import annotations

import datetime as dt
import html
import io
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote

from core import pdf as P
from core.html import render_html
from core.layout import Grid, build_grid
from core.model import TENTATIVE, CalendarSpec
from db import repo

FONT_FACE = ("@font-face{font-family:'Roboto Condensed';font-weight:400;src:url('/static/fonts/RobotoCondensed-Regular.ttf')}"
             "@font-face{font-family:'Roboto Condensed';font-weight:700;src:url('/static/fonts/RobotoCondensed-Bold.ttf')}")


@dataclass
class Options:
    tentative: bool = True            # include tentative events
    corner: str = "auto"              # off | auto | always
    pending: bool = True              # footnote "Termín bude upřesněn: ..." for events without a date

    @classmethod
    def from_query(cls, q, spec: Optional[CalendarSpec] = None) -> "Options":
        """What the address says; the corner date falls back to the calendar's own setting."""
        c = q.get("corner")
        return cls(tentative=q.get("tentative", "1") != "0", corner=c if c in ("off", "auto", "always") else (spec.corner_date if spec else "auto"),
                   pending=q.get("pending", "1") != "0")

    def dict(self) -> dict:
        return {"tentative": self.tentative, "corner": self.corner, "pending": self.pending}

    def qs(self) -> str:
        return f"tentative={'1' if self.tentative else '0'}&corner={self.corner}&pending={'1' if self.pending else '0'}"


def build(session, cal_key: str, year: int, opts: Options, spec: Optional[CalendarSpec] = None):
    """spec: use these settings instead of the stored ones (preview)."""
    spec = spec or repo.load_specs(session).get(cal_key)
    if spec is None:
        return None, None, []
    events = repo.load_events(session, year)
    if not opts.tentative:
        events = [e for e in events if e.status != TENTATIVE]
    grid = build_grid(spec, events, year, measure=P.measure, corner_mode=opts.corner, pending_note=opts.pending)
    return spec, grid, events


def pdf_bytes(grid: Grid, version: str, date_str: str) -> bytes:
    buf = io.BytesIO()
    P.render_pdf(grid, buf, version=version, date_str=date_str)
    return buf.getvalue()


def html_page(grid: Grid, version: str, date_str: str) -> str:
    return render_html(grid, version, date_str, extra_css=FONT_FACE, noindex=True,
                       header_extra=' <!--SHARE_LINKS-->')


def changes_html(changes: Optional[dict]) -> str:
    """The change summary on the read-only page of a version."""
    if not changes or not changes.get("lines"):
        return ""
    items = "".join(f"<li>{html.escape(line)}</li>" for line in changes["lines"])
    return (f'<details class="calwrap" style="padding:0 12px 16px;font-size:13px"><summary style="cursor:pointer">Změny proti verzi '
            f'{html.escape(changes["against"])} ({len(changes["lines"])})</summary><ul>{items}</ul></details>')


def shown_event_count(grid: Grid) -> int:
    return len({c.event_id for r in grid.rows for chips in r.cells.values() for c in chips})


def ascii_filename(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)


def content_disposition(filename: str, inline: bool = False) -> str:
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_filename(filename)}\"; filename*=UTF-8''{quote(filename)}"


def today_cz() -> str:
    return dt.date.today().strftime("%d.%m.%Y")


def kind_counts(events: list, kinds: dict) -> dict:
    """{kind key: number of events}, in the order of the types."""
    n: dict = {}
    for e in events:
        n[e.kind] = n.get(e.kind, 0) + 1
    order = {k: i for i, k in enumerate(kinds)}
    return {k: n[k] for k in sorted(n, key=lambda k: (order.get(k, 999), k))}


def parse_aliases(text: str) -> dict:
    out = {}
    for line in (text or "").splitlines():
        m = re.split(r"\s*(?:=>|->|=)\s*", line.strip(), maxsplit=1)
        if len(m) == 2 and m[0] and m[1]:
            out[m[0].strip()] = m[1].strip()
    return out


def pending_names(events, spec) -> list:
    """Names of unscheduled events that would show up in this calendar (for the hint above the grid)."""
    from core.model import UNSCHEDULED, effective_parts
    out = []
    for e in events:
        if e.status == UNSCHEDULED and e.date is None and effective_parts(e, spec) and e.name not in out:
            out.append(e.name)
    return out
