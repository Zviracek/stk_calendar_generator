"""Pure domain model. No DB, no web, no ReportLab.

Mental model:  Event = what happens and when (global).
               CalendarSpec = how a subset of events is shown (per calendar).
               Part = one way an event is shown in one calendar (default or override).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

DOMESTIC, EUROPEAN = "domestic", "european"
CONFIRMED, TENTATIVE, CANCELLED, UNSCHEDULED = "confirmed", "tentative", "cancelled", "unscheduled"
STATUSES = (CONFIRMED, TENTATIVE, UNSCHEDULED, CANCELLED)


# ----------------------------------------------------------------- calendar spec
@dataclass(frozen=True)
class Style:
    key: str
    bg: str
    label: str
    fg: str = "#000000"


@dataclass(frozen=True)
class TagStyle:
    """Tag -> text styling. scope_cats empty = applies to every column of the chip."""
    tag: str
    color: Optional[str] = None
    bold: bool = False
    scope_cats: tuple = ()


@dataclass(frozen=True)
class KindRule:
    visible: bool = True
    style: Optional[str] = None
    level: Optional[str] = None      # only used by calendars with domestic/european sub-columns


@dataclass
class Column:
    pos: int                          # absolute table column (0-2 are the date columns)
    cats: tuple
    header: str = ""                  # template, see render_header()
    subheader: str = ""
    level: Optional[str] = None       # None = no domestic/european split for this column
    tint: Optional[str] = None        # 'blue' | 'pink' | None
    sep_before: bool = False          # thick vertical line before the column
    colspan: int = 1                  # header colspan (first column of a group)
    covered: bool = False             # header cell is covered by the previous column's span
    rowspan: int = 1                  # header rowspan (only meaningful with a subheader row)


@dataclass
class CalendarSpec:
    key: str
    title: str
    columns: list
    month_names: dict
    styles: list                      # ordered = legend order
    tentative_key: str                # style key used for tentative events
    kind_rules: dict
    tag_styles: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    column_width: float = 54
    corner_date: str = "auto"         # 'off' | 'auto' | 'always'
    merge_adjacent: bool = False      # merge identical chips of adjacent columns
    legend_per_row: int = 6

    # -- helpers
    @property
    def ncols(self) -> int:
        return 3 + len(self.columns)

    @property
    def header_rows(self) -> int:
        return 2 if any(c.subheader for c in self.columns) else 1

    def style(self, key: Optional[str]) -> Optional[Style]:
        for s in self.styles:
            if s.key == key:
                return s
        return None

    def column_for(self, cat: str, level: Optional[str]) -> Optional[Column]:
        for c in self.columns:
            if cat in c.cats and (c.level is None or c.level == level):
                return c
        return None

    def has_levels(self) -> bool:
        return any(c.level for c in self.columns)

    def relevant_tags(self) -> set:
        return {t.tag for t in self.tag_styles}


_HDR = re.compile(r"\{Y([+-]\d+)?\}")


def render_header(template: str, year: int) -> str:
    """'Muži\\n{Y-21} a starší' -> 'Muži\\n2005 a starší'. Headers are data, not code."""
    return _HDR.sub(lambda m: str(year + int(m.group(1) or 0)), template)


# ----------------------------------------------------------------- events
@dataclass
class Part:
    """One appearance of an event in one calendar. None = inherit from the event / kind rule."""
    cats: Optional[tuple] = None
    style: Optional[str] = None
    level: Optional[str] = None
    tags: Optional[tuple] = None
    name: Optional[str] = None
    visible: bool = True


@dataclass
class Event:
    id: int
    name: str
    date: Optional[dt.date]            # None only while status == 'unscheduled'
    cats: tuple
    kind: str
    tags: tuple = ()
    status: str = CONFIRMED
    end: Optional[dt.date] = None
    order: int = 0
    order_by_cal: dict = field(default_factory=dict)   # calendar key -> position inside a stacked cell
    group: str = ""                              # legacy YAML section (organisation only)
    show_date: bool = False                        # always print the date in the corner (e.g. date used to be in the name)
    legacy_name: str = ""                         # name as written in the legacy file (fallback export only)
    series_id: Optional[int] = None
    carried_from_id: Optional[int] = None
    note: str = ""
    season: Optional[int] = None                 # the season an event without a date belongs to
    skipped: tuple = ()                          # seasons it was left out of on purpose ("letos se nekoná"), see core/rollover
    placements: dict = field(default_factory=dict)   # calendar key -> [Part]  (overrides)

    @property
    def last_day(self) -> Optional[dt.date]:
        return self.end or self.date


@dataclass
class ResolvedPart:
    cats: tuple
    style: Optional[str]
    level: Optional[str]
    tags: tuple
    name: str


def default_part(event: Event, spec: CalendarSpec) -> Optional[ResolvedPart]:
    rule = spec.kind_rules.get(event.kind)
    if rule is None or not rule.visible:
        return None
    return ResolvedPart(event.cats, rule.style, rule.level, event.tags, event.name)


def effective_parts(event: Event, spec: CalendarSpec) -> list:
    """Placement rows win; else the calendar's kind rule decides (zero rows = defaults)."""
    if spec.key in event.placements:
        rule = spec.kind_rules.get(event.kind) or KindRule(visible=False)
        out = []
        for p in event.placements[spec.key]:
            if not p.visible:
                continue
            out.append(ResolvedPart(
                cats=p.cats if p.cats is not None else event.cats,
                style=p.style if p.style is not None else rule.style,
                level=p.level if p.level is not None else rule.level,
                tags=p.tags if p.tags is not None else event.tags,
                name=p.name if p.name is not None else event.name))
        return out
    d = default_part(event, spec)
    return [d] if d else []
