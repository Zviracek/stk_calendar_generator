"""Which events of different seasons are the same recurring competition? (pure functions)

A series = name + categories (+ kind): 'MČR' exists four times a season for different categories,
'KL ML' twice a season for the same ones (spring and autumn) - those two stay ONE series with two occurrences.
"""
from __future__ import annotations

import difflib
import re
from typing import Optional

from .importer import norm
from .model import Event
from .recurrence import nearest_weekday


def jacc(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def same_series_in_season(a: Event, b: Event) -> bool:
    return norm(a.name) == norm(b.name) and a.kind == b.kind and jacc(a.cats, b.cats) >= 0.8


def match_score(prev: Event, cur: Event) -> float:
    """0..1; how likely `cur` is next year's occurrence of `prev`."""
    pn, cn = norm(prev.name), norm(cur.name)
    if re.findall(r"\d+", pn) != re.findall(r"\d+", cn):
        return 0.0                                       # '1. kolo' is never '2. kolo'
    name = 1.0 if pn == cn else difflib.SequenceMatcher(None, pn, cn).ratio()
    cats = jacc(prev.cats, cur.cats)
    kind = 1.0 if prev.kind == cur.kind else 0.0
    gap = abs((cur.date - nearest_weekday(prev.date, cur.date.year)).days)
    close = max(0.0, 1 - gap / 70)
    if name < 0.55 and not (cats >= 0.8 and kind and gap <= 14 and name >= 0.4):
        return 0.0
    if cats < 0.3:
        return 0.0
    if gap > 56 and not (name >= 0.85 and cats >= 0.8):  # moved a lot: only believe a (nearly) identical name
        return 0.0
    return 0.45 * name + 0.2 * cats + 0.15 * kind + 0.2 * close


THRESHOLD = 0.6


def assign_series(events_by_year: dict, known: dict) -> dict:
    """events_by_year: {year: [Event]}; known: {event_id: series_id}.
    Returns {event_id: series_id (int) | 'new:N' (a series that does not exist yet; shared by its members)}
    for every dated event that had no series."""
    out = dict(known)
    new_tokens = 0
    years = sorted(events_by_year)
    for i, y in enumerate(years):
        todo = [e for e in events_by_year[y] if e.date and e.id not in out]
        if not todo:
            continue
        prev = [p for p in (events_by_year[years[i - 1]] if i else []) if p.date and p.id in out]
        pairs = sorted(((match_score(p, c), p.id, c.id) for p in prev for c in todo), reverse=True)
        used_p, used_c = set(), set()
        for sc, pid, cid in pairs:
            if sc < THRESHOLD:
                break
            if pid in used_p or cid in used_c:
                continue
            out[cid] = out[pid]
            used_p.add(pid); used_c.add(cid)
        for c in sorted((c for c in todo if c.id not in out), key=lambda e: (e.date, e.id)):
            sibling = next((s for s in events_by_year[y] if s.id in out and s.id != c.id and same_series_in_season(s, c)), None)
            if sibling is not None:
                out[c.id] = out[sibling.id]
            else:
                new_tokens += 1
                out[c.id] = f"new:{new_tokens}"
    return {eid: v for eid, v in out.items() if eid not in known}
