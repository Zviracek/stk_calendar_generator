"""Season rollover planning (pure): which events of season S are offered for S+1, with which proposed date.

Repeatable by design: an event of the source season is offered until a copy exists (carried_from_id), so you can carry
the regional competitions now and the federation ones whenever their dates are published.
"""
from __future__ import annotations

import copy
import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

from .model import (CANCELLED, CONFIRMED, TENTATIVE, UNSCHEDULED, Event)
from .recurrence import default_rule, nearest_weekday, propose


@dataclass
class SeriesInfo:
    id: int
    name: str
    kind: str
    rule: str
    params: dict
    active: bool = True


@dataclass
class Row:
    source: Event
    series: Optional[SeriesInfo]
    rule: str
    params: dict
    proposed: Optional[dt.date]
    proposed_end: Optional[dt.date]
    note: str = ""
    moved_last_year: bool = False
    anchor_id: Optional[int] = None         # follower: the source event whose new date decides
    anchor_shift: int = 0                   # ... and how many days after it this one is

    @property
    def manual(self) -> bool:
        return self.rule == "manual"


def moved_last_year(history: list, src_year: int) -> bool:
    """history: [(year, date)] of one series. True if last season's date missed the prediction by more than a week."""
    by = {}
    for y, d in sorted(history, key=lambda t: t[1]):
        by.setdefault(y, []).append(d)
    a, b = by.get(src_year - 1, []), by.get(src_year, [])
    return any(abs((nearest_weekday(x, src_year) - y).days) > 7 for x, y in zip(a, b))


def candidates(source_events: list, series: dict, carried_ids: set, target_year: int, target_events: list,
               history: Optional[dict] = None) -> list:
    """Offered rows (source events not yet carried, whose series is active)."""
    by_series: dict = {}
    for e in source_events:
        if e.series_id is not None and e.date:
            by_series.setdefault(e.series_id, []).append(e)
    carried_target = {t.carried_from_id: t for t in target_events if t.carried_from_id}
    rows: list = []
    for e in sorted(source_events, key=lambda e: (e.date or dt.date.max, e.id)):
        if e.date is None or e.status == CANCELLED or e.id in carried_ids or target_year in e.skipped:
            continue
        s = series.get(e.series_id)
        if s is not None and not s.active:
            continue
        rule = s.rule if s else default_rule(e.kind, e.cats)
        params = s.params if s else {}
        rows.append(Row(e, s, rule, params, None, None))
    resolved: dict = {}
    for r in rows:                                       # first the ones that need no anchor
        if r.rule != "same_as_series":
            p = propose(r.rule, r.source.date, r.source.end, target_year, r.params)
            r.proposed, r.proposed_end, r.note = p.start, p.end, p.note
            resolved[r.source.id] = r.proposed
    for r in rows:                                       # then followers (I. L round -> EXL round)
        if r.rule != "same_as_series":
            continue
        anchor_series = (r.params or {}).get("series_id")
        pool = by_series.get(anchor_series, [])
        if not pool:
            r.note = "navazující série nemá v původní sezóně žádný termín"
            continue
        a = min(pool, key=lambda x: abs((x.date - r.source.date).days))
        r.anchor_id = a.id
        r.anchor_shift = (r.source.date - a.date).days + 7 * int((r.params or {}).get("extra_weeks") or 0)
        a_target = carried_target[a.id].date if a.id in carried_target else resolved.get(a.id)
        p = propose("same_as_series", r.source.date, r.source.end, target_year, r.params,
                    anchor_start=a_target, anchor_delta_days=(r.source.date - a.date).days)
        r.proposed, r.proposed_end, r.note = p.start, p.end, p.note
    if history:
        for r in rows:
            if r.series is not None:
                r.moved_last_year = moved_last_year(history.get(r.series.id, []), r.source.date.year)
    return rows


@dataclass
class Pick:
    source_id: int
    date: Optional[dt.date] = None          # None = carry as 'unscheduled' placeholder
    retire: bool = False                    # series no longer takes place: do not carry, deactivate the series
    skip: bool = False                      # not this season only: do not carry, offer it again next year


@dataclass
class NewEvent:
    source_id: int
    series_id: Optional[int]
    name: str
    date: Optional[dt.date]
    end: Optional[dt.date]
    status: str
    season: int
    kind: str
    cats: tuple
    tags: tuple
    show_date: bool
    group: str
    note: str
    order: int
    order_by_cal: dict
    placements: dict = field(default_factory=dict)


@dataclass
class Outcome:
    """What a set of picks will do. Never touches anything."""
    new: list = field(default_factory=list)          # [NewEvent]
    retire: list = field(default_factory=list)       # source event ids whose series ends for good
    skip: list = field(default_factory=list)         # source event ids left out of the target season only
    errors: list = field(default_factory=list)


def build_new_events(rows: dict, picks: list, target_year: int, dated_status: str = TENTATIVE) -> Outcome:
    """`rows`: {source_id: Row}."""
    out, seen = Outcome(), set()
    for pk in picks:
        r = rows.get(pk.source_id)
        if pk.source_id in seen:
            out.errors.append(f"Soutěž {pk.source_id} je ve výběru dvakrát.")
            continue
        seen.add(pk.source_id)
        if r is None:
            out.errors.append(f"Soutěž {pk.source_id} už není k převzetí.")
            continue
        if pk.retire or pk.skip:
            (out.retire if pk.retire else out.skip).append(pk.source_id)
            continue
        ev = r.source
        if pk.date is not None and pk.date.year != target_year:
            out.errors.append(f"„{ev.name}“: termín {pk.date.strftime('%d.%m.%Y')} není v roce {target_year}.")
            continue
        end = None
        if pk.date is not None and ev.end and ev.end != ev.date:
            end = pk.date + (ev.end - ev.date)
        out.new.append(NewEvent(
            source_id=ev.id, series_id=ev.series_id, name=ev.name, date=pk.date, end=end,
            status=dated_status if pk.date is not None else UNSCHEDULED, season=target_year, kind=ev.kind,
            cats=tuple(ev.cats), tags=tuple(ev.tags), show_date=ev.show_date, group=ev.group, note=ev.note,
            order=ev.order, order_by_cal=dict(ev.order_by_cal), placements=copy.deepcopy(ev.placements)))
    return out
