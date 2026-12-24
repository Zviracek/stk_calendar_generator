"""Pure logic behind the in-browser grid editor: what a drag / click / chip button does to an event.

Principle (plan 7.2): changing date, name, status = global. Changing categories / level = global by default,
or "only in this calendar" which creates a per-calendar override (a Placement). An override that ends up equal to
the calendar's default is removed again, so overrides never pile up.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from .layout import weekend_of
from .model import CalendarSpec, Event, KindRule, Part, ResolvedPart, default_part, effective_parts


def _relevant(spec: CalendarSpec, tags) -> tuple:
    rel = spec.relevant_tags()
    return tuple(sorted(t for t in tags if t in rel))


def _cmp(p: ResolvedPart, spec: CalendarSpec) -> tuple:
    return (tuple(sorted(p.cats)), p.style, p.level, _relevant(spec, p.tags), p.name)


def to_placement(ev: Event, spec: CalendarSpec, parts: list) -> Optional[list]:
    """Minimal override that makes `ev` show exactly `parts` in `spec`.
    None = no override needed (parts equal the calendar default). May return [Part(visible=False)]."""
    dflt = default_part(ev, spec)
    if not parts:
        return None if dflt is None else [Part(visible=False)]
    if dflt is not None and len(parts) == 1 and _cmp(parts[0], spec) == _cmp(dflt, spec):
        return None
    rule = spec.kind_rules.get(ev.kind) or KindRule(visible=False)
    out = []
    for p in parts:
        pt = Part()
        if tuple(p.cats) != tuple(ev.cats):
            pt.cats = tuple(p.cats)
        if p.style != rule.style:
            pt.style = p.style
        if p.level != rule.level:
            pt.level = p.level
        if _relevant(spec, p.tags) != _relevant(spec, ev.tags):
            pt.tags = tuple(p.tags)
        if p.name != ev.name:
            pt.name = p.name
        out.append(pt)
    return out


def _level_of(spec: CalendarSpec, p: ResolvedPart) -> Optional[str]:
    return p.level if spec.has_levels() else None


def cats_in_calendar(ev: Event, spec: CalendarSpec, add: list, remove: list) -> Optional[list]:
    """Edit categories for ONE calendar only. add: [(cat, level|None)], remove: [cat].
    Returns the new placement list (or None = reset to default)."""
    parts = [ResolvedPart(tuple(p.cats), p.style, p.level, tuple(p.tags), p.name) for p in effective_parts(ev, spec)]
    rule = spec.kind_rules.get(ev.kind) or KindRule(visible=False)
    removed = set(remove)
    parts = [ResolvedPart(tuple(c for c in p.cats if c not in removed), p.style, p.level, p.tags, p.name) for p in parts]
    parts = [p for p in parts if p.cats]
    for cat, level in add:
        if any(cat in p.cats for p in parts if _level_of(spec, p) == (level if spec.has_levels() else None)):
            continue
        same = next((p for p in parts if _level_of(spec, p) == (level if spec.has_levels() else None)), None) if spec.has_levels() else (parts[0] if parts else None)
        if same is not None:
            i = parts.index(same)
            parts[i] = ResolvedPart(same.cats + (cat,), same.style, same.level, same.tags, same.name)
        else:
            base = parts[0] if parts else None
            parts.append(ResolvedPart((cat,), (base.style if base else rule.style), level if spec.has_levels() else None,
                                      tuple(ev.tags), ev.name))
    return to_placement(ev, spec, parts)


def set_level(ev: Event, spec: CalendarSpec, cats: list, level: str) -> Optional[list]:
    """Move the given categories of an event to the other sub-column level (ČSJU domestic / IJF-EJU european)."""
    if not spec.has_levels():
        return to_placement(ev, spec, [ResolvedPart(tuple(p.cats), p.style, p.level, tuple(p.tags), p.name) for p in effective_parts(ev, spec)])
    move = set(cats)
    out: list = []
    moved_style = None
    for p in effective_parts(ev, spec):
        keep = tuple(c for c in p.cats if c not in move)
        go = tuple(c for c in p.cats if c in move)
        if go and p.level == level:
            go = ()                                          # already there
            keep = p.cats
        if keep:
            out.append(ResolvedPart(keep, p.style, p.level, tuple(p.tags), p.name))
        if go:
            moved_style = moved_style or p.style
            out.append(ResolvedPart(go, p.style, level, tuple(p.tags), p.name))
    merged: list = []                                        # merge parts that now share style+level
    for p in out:
        m = next((q for q in merged if (q.style, q.level, q.tags, q.name) == (p.style, p.level, p.tags, p.name)), None)
        if m is None:
            merged.append(p)
        else:
            merged[merged.index(m)] = ResolvedPart(tuple(dict.fromkeys(m.cats + p.cats)), m.style, m.level, m.tags, m.name)
    return to_placement(ev, spec, merged)


def cats_global(ev: Event, add: list, remove: list) -> tuple:
    """Edit categories for ALL calendars: -> (new event cats, {calendar_key: new placement list or None for calendars whose explicit parts changed})."""
    removed = set(remove)
    cats = [c for c in ev.cats if c not in removed]
    for c in add:
        if c not in cats:
            cats.append(c)
    touched: dict = {}
    for cal, parts in ev.placements.items():
        if not any(p.cats is not None and set(p.cats) & removed for p in parts):
            continue
        new = []
        for p in parts:
            if p.cats is not None:
                kept = tuple(c for c in p.cats if c not in removed)
                if not kept:
                    continue
                new.append(Part(kept, p.style, p.level, p.tags, p.name, p.visible))
            else:
                new.append(p)
        touched[cal] = new or None
    return tuple(cats), touched


def moved_dates(ev: Event, new_saturday: dt.date) -> tuple:
    """Drop an event on another weekend row: the same weekday in that week (a Sunday stays a Sunday)."""
    delta = new_saturday - weekend_of(ev.date)
    start = ev.date + delta
    end = ev.end + delta if ev.end else None
    return start, end


def default_kind(spec: CalendarSpec, level: Optional[str] = None) -> str:
    """Kind preselected when you add an event by clicking an empty cell of this calendar."""
    usual = {"csju": "EJU" if level == "european" else "CSJU", "ksju": "PK", "jcpl": "JCPL"}.get(spec.key)
    shown = [k for k, r in spec.kind_rules.items() if r.visible and (level is None or r.level in (None, level))]
    return usual if usual in shown or not shown else shown[0]
