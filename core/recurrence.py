"""Date prediction rules for recurring competitions (pure functions).

nearest_weekday       same weekday as last year, nearest to last year's month/day (never a tie: offsets -3..+3)
nth_weekday_of_month  e.g. 2nd Saturday of December
same_as_series        follows another series (I. L round -> EXL round), optionally + n weeks
fixed_date            same month/day every year
manual                always asked
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from typing import Optional

RULES = ("nearest_weekday", "nth_weekday_of_month", "same_as_series", "fixed_date", "manual")
RULE_LABELS = {
    "nearest_weekday": "stejný den v týdnu, nejbližší datum",
    "nth_weekday_of_month": "n-tý den v týdnu v měsíci",
    "same_as_series": "navazuje na jinou sérii",
    "fixed_date": "pevné datum",
    "manual": "vždy zadat ručně",
}
# kinds whose dates are set by the federation: predictions are poor (measured: DL/I.L/EXL moved 4-8 weeks, MČR veterans +10)
MANUAL_KINDS = {"MCR", "CSJU", "DL", "EJU", "EJUCZ"}


def default_rule(kind: str, cats=()) -> str:
    if kind in MANUAL_KINDS or set(cats) == {"ost"}:
        return "manual"
    return "nearest_weekday"


def _same_day(year: int, month: int, day: int) -> dt.date:
    try:
        return dt.date(year, month, day)
    except ValueError:                                  # 29 Feb in a non-leap year
        return dt.date(year, month, calendar.monthrange(year, month)[1])


def nearest_weekday(src: dt.date, year: int) -> dt.date:
    t = _same_day(year, src.month, src.day)
    diff = (src.weekday() - t.weekday() + 3) % 7 - 3       # -3..+3
    return t + dt.timedelta(days=diff)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    d = first + dt.timedelta(days=(weekday - first.weekday()) % 7) + dt.timedelta(weeks=n - 1)
    while d.month != month:                              # 5th occurrence does not exist -> last one
        d -= dt.timedelta(weeks=1)
    return d


def ordinal_in_month(d: dt.date) -> int:
    return (d.day - 1) // 7 + 1


@dataclass
class Proposal:
    start: Optional[dt.date]
    end: Optional[dt.date] = None
    note: str = ""


def propose(rule: str, src_start: dt.date, src_end: Optional[dt.date], year: int, params: Optional[dict] = None,
            anchor_start: Optional[dt.date] = None, anchor_delta_days: int = 0) -> Proposal:
    params = params or {}
    note = ""
    if rule == "nearest_weekday":
        start = nearest_weekday(src_start, year)
    elif rule == "nth_weekday_of_month":
        start = nth_weekday(year, int(params.get("month") or src_start.month), src_start.weekday(),
                            int(params.get("n") or ordinal_in_month(src_start)))
    elif rule == "fixed_date":
        start = _same_day(year, int(params.get("month") or src_start.month), int(params.get("day") or src_start.day))
    elif rule == "same_as_series":
        if anchor_start is None:
            return Proposal(None, None, "navazující série zatím nemá termín")
        start = anchor_start + dt.timedelta(days=anchor_delta_days + 7 * int(params.get("extra_weeks") or 0))
    else:                                               # manual
        return Proposal(None, None, "")
    end = start + (src_end - src_start) if src_end and src_end != src_start else None
    return Proposal(start, end, note)
