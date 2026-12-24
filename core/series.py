"""Which events of different seasons are the same recurring competition? (pure functions)

A series = name + categories (+ kind): 'MČR' exists four times a season for different categories,
'KL ML' twice a season for the same ones (spring and autumn) - those two stay ONE series with two occurrences.

Nothing here decides on its own: `plan_groups` says which events clearly belong to a series (`sure`), which probably do,
which ungrouped events look like a series that does not exist yet, and which stand alone. The caller applies it.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Optional

from .importer import norm
from .model import Event
from .recurrence import nearest_weekday

THRESHOLD = 0.6            # below: not the same competition
SURE_NAME, SURE_CATS, SURE_GAP = 0.9, 0.5, 56
MARGIN = 0.05              # a clear match must beat the runner-up series by this much

_YEAR = re.compile(r"\b(?:20\d\d|\d+\.\s*rocnik)\b")


def series_name(name: str) -> str:
    """Name without what changes every season: 'MČR 2027' and 'MČR 2026' are the same competition."""
    s = re.sub(r"\s+", " ", _YEAR.sub(" ", norm(name))).strip(" -,")
    return s or norm(name)


def jacc(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def name_similarity(a: str, b: str) -> float:
    a, b = series_name(a), series_name(b)
    if a == b:
        return 1.0
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return 0.0                                       # '1. kolo' is never '2. kolo'
    return difflib.SequenceMatcher(None, a, b).ratio()


def date_gap(prev: Event, cur: Event) -> Optional[int]:
    """Days between where `prev` would fall in the season of `cur` and where `cur` is. None = one has no date."""
    if prev.date is None or cur.date is None:
        return None
    return abs((cur.date - nearest_weekday(prev.date, cur.date.year)).days)


def same_series_in_season(a: Event, b: Event) -> bool:
    return series_name(a.name) == series_name(b.name) and a.kind == b.kind and jacc(a.cats, b.cats) >= 0.8


def match_score(prev: Event, cur: Event) -> float:
    """0..1; how likely `cur` is another season's occurrence of `prev`."""
    cats = jacc(prev.cats, cur.cats)
    if cats < 0.3:
        return 0.0
    name = name_similarity(prev.name, cur.name)
    if name == 0.0:
        return 0.0
    kind = 1.0 if prev.kind == cur.kind else 0.0
    gap = date_gap(prev, cur)
    close = 0.5 if gap is None else max(0.0, 1 - gap / 70)
    if name < 0.55 and not (cats >= 0.8 and kind and gap is not None and gap <= 14 and name >= 0.4):
        return 0.0
    if gap is not None and gap > 56 and not (name >= 0.85 and cats >= 0.8):  # moved a lot: only believe a (nearly) identical name
        return 0.0
    return 0.45 * name + 0.2 * cats + 0.15 * kind + 0.2 * close


def is_clear(prev: Event, cur: Event) -> bool:
    """Same name, kind and mostly the same categories: safe to link without asking."""
    gap = date_gap(prev, cur)
    return (name_similarity(prev.name, cur.name) >= SURE_NAME and prev.kind == cur.kind and jacc(prev.cats, cur.cats) >= SURE_CATS
            and (gap is None or gap <= SURE_GAP or jacc(prev.cats, cur.cats) >= 0.8))


# ------------------------------------------------------------------ planning
@dataclass
class Join:
    """`event` belongs to the existing series `series_id`."""
    event: Event
    series_id: int
    score: float
    sure: bool


@dataclass
class Group:
    """Ungrouped events that together look like a series that does not exist yet."""
    events: list
    sure: bool


@dataclass
class GroupPlan:
    joins: list = field(default_factory=list)
    groups: list = field(default_factory=list)
    alone: list = field(default_factory=list)


def season_of(e: Event) -> int:
    return e.date.year if e.date else (e.season or 0)


def _reference(members: dict, season: int) -> list:
    """Occurrences to compare with: those of the nearest season (the earlier one when equally far)."""
    if not members:
        return []
    return members[min(members, key=lambda y: (abs(y - season), y))]


def plan_groups(todo: list, grouped: list, replaced: Optional[list] = None) -> GroupPlan:
    """todo: events without a series; grouped: events that have one (series_id set);
    replaced: events about to be replaced by `todo` (a repeated import): the best evidence there is, they carry the series over."""
    known: dict = {}                       # group ref (series id | 'new:N') -> {season: [Event]}
    old: dict = {}                         # same, only the replaced events
    for e in grouped:
        known.setdefault(e.series_id, {}).setdefault(season_of(e), []).append(e)
    for e in replaced or []:
        if e.series_id is not None:
            old.setdefault(e.series_id, {}).setdefault(season_of(e), []).append(e)

    links: dict = {}                       # event id -> (ref, score, sure)
    tokens = 0
    for season in sorted({season_of(e) for e in todo}):
        cur = sorted((e for e in todo if season_of(e) == season), key=lambda e: (e.date is None, str(e.date), e.id))
        pairs, used = [], set()
        for ref in {**known, **old}:
            own = known.get(ref, {})
            others = _reference(old.get(ref) or {y: v for y, v in own.items() if y != season}, season)
            for m in own.get(season, []):                # an occurrence that is already linked uses up its counterpart
                free = [p for p in others if p.id not in used]
                if free:
                    used.add(max(free, key=lambda p: match_score(p, m)).id)
            pairs += [(match_score(p, c), str(ref), p, c, ref) for p in others for c in cur]
        pairs = sorted((t for t in pairs if t[0] >= THRESHOLD), key=lambda t: (-t[0], t[1], t[2].id, t[3].id))
        best: dict = {}                                  # event id -> {ref: best score} for the runner-up check
        for sc, _, _, c, ref in pairs:
            best.setdefault(c.id, {}).setdefault(ref, sc)
        for sc, _, p, c, ref in pairs:
            if p.id in used or c.id in links:
                continue
            rival = max((v for r, v in best[c.id].items() if r != ref), default=0.0)
            links[c.id] = (ref, sc, is_clear(p, c) and sc - rival >= MARGIN)
            used.add(p.id)
            known.setdefault(ref, {}).setdefault(season, []).append(c)
        for c in cur:
            if c.id in links:
                continue
            sibling = next((r for r, ys in known.items() for s in ys.get(season, []) if same_series_in_season(s, c)), None)
            if sibling is None:
                tokens += 1
                sibling = f"new:{tokens}"
            links[c.id] = (sibling, 1.0, True)
            known.setdefault(sibling, {}).setdefault(season, []).append(c)

    plan, fresh = GroupPlan(), {}
    for e in sorted(todo, key=lambda e: (season_of(e), str(e.date), e.id)):
        ref, sc, sure = links[e.id]
        if isinstance(ref, str):
            fresh.setdefault(ref, []).append((e, sure))
        else:
            plan.joins.append(Join(e, ref, round(sc, 2), sure))
    for members in fresh.values():
        if len(members) == 1:
            plan.alone.append(members[0][0])
        else:
            plan.groups.append(Group([e for e, _ in members], all(ok for _, ok in members)))
    return plan


def plan_merges(grouped: list) -> list:
    """Existing series that look like one competition split in two: [(series id, series id, score, sure)].
    Two series with events in the same season are different competitions, so they are never proposed."""
    by: dict = {}
    for e in grouped:
        by.setdefault(e.series_id, {}).setdefault(season_of(e), []).append(e)
    ids, found = sorted(by), []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if set(by[a]) & set(by[b]):
                continue
            ya, yb = min(((x, y) for x in by[a] for y in by[b]), key=lambda t: abs(t[0] - t[1]))
            sc, p, c = max(((match_score(p, c), p, c) for p in by[a][ya] for c in by[b][yb]), key=lambda t: t[0])
            if sc >= THRESHOLD:
                found.append((round(sc, 2), a, b, is_clear(p, c)))
    out, used = [], set()
    for sc, a, b, sure in sorted(found, key=lambda t: (-t[0], t[1], t[2])):
        if a in used or b in used:
            continue
        used |= {a, b}
        out.append((a, b, sc, sure))
    return out
