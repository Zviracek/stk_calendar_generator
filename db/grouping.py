"""Putting competitions into series: what to propose, and applying what the user approved (one undoable batch)."""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.recurrence import default_rule
from core.series import plan_groups, plan_merges, season_of
from . import ops, repo
from .models import EventRow, SeriesRow


def proposals(s: Session) -> dict:
    """{'plan': GroupPlan for the ungrouped events, 'merges': [(keep id, drop id, score, sure)], 'members': {series id: [Event]}}"""
    events = repo.load_events(s)
    grouped = [e for e in events if e.series_id is not None]
    members: dict = {}
    for e in grouped:
        members.setdefault(e.series_id, []).append(e)
    merges = [(*_keep_first(members, a, b), sc, sure) for a, b, sc, sure in plan_merges(grouped)]
    return {"plan": plan_groups([e for e in events if e.series_id is None], grouped), "merges": merges, "members": members}


def _keep_first(members: dict, a: int, b: int) -> tuple:
    """The series with more occurrences survives; when equal, the one that is up to date (latest season)."""
    rank = lambda i: (len(members.get(i, [])), max((season_of(e) for e in members.get(i, [])), default=0), -i)
    return (a, b) if rank(a) >= rank(b) else (b, a)


def ungrouped_count(s: Session) -> int:
    return s.query(EventRow).filter(EventRow.series_id.is_(None)).count()


def regroup(s: Session, user: str, *, assign: Optional[dict] = None, new_groups: Optional[list] = None, merges: Optional[list] = None) -> int:
    """assign: {event id: series id | None (take out)}; new_groups: [[event ids]] -> one new series each;
    merges: [(keep id, drop id)]. Each object is logged once, so the whole batch can be undone. Returns the number of changes."""
    into = dict((d, k) for k, d in merges or [])
    if len(into) != len(merges or []) or any(k == d for k, d in merges or []):
        raise ops.Conflict("Každou sérii lze sloučit jen do jedné jiné.")

    def final(sid: int) -> int:
        seen = set()
        while sid in into:
            if sid in seen:
                raise ops.Conflict("Série nelze sloučit do kruhu.")
            seen.add(sid)
            sid = into[sid]
        return sid

    rows = {r.id: r for r in s.execute(select(SeriesRow)).scalars()}
    for sid in {x for pair in merges or [] for x in pair} | {v for v in (assign or {}).values() if v is not None}:
        if sid not in rows:
            raise ops.Conflict("Série už neexistuje. Obnovte stránku.")
    batch, target = str(uuid.uuid4()), {}
    if into:
        for eid, sid in s.execute(select(EventRow.id, EventRow.series_id).where(EventRow.series_id.in_(list(into)))):
            target[eid] = final(sid)
    target |= {eid: None if sid is None else final(sid) for eid, sid in (assign or {}).items()}
    n = 0
    for ids in new_groups or []:
        evs = [e for e in (s.get(EventRow, i) for i in ids) if e is not None]
        if not evs:
            continue
        latest = max(evs, key=lambda e: (e.season, str(e.date), e.id))
        sid = ops.new_series(s, user, name=latest.name, kind=latest.kind, cats=list(latest.cats), batch_id=batch).id
        target |= {e.id: sid for e in evs}
        n += 1
    for eid, sid in target.items():
        ops._edit(s, user, eid, lambda r: setattr(r, "series_id", sid), "series", batch)
        n += 1
    for r in rows.values():                                  # followers of a merged series follow the one that stays
        anchor = (r.params or {}).get("series_id")
        if r.id in into or anchor is None or int(anchor) not in into:
            continue
        before, keep = ops.series_state(r), final(int(anchor))
        if keep == r.id:
            r.rule, r.params = default_rule(r.kind, r.cats), {}
        else:
            r.params = {**r.params, "series_id": keep}
        s.flush()
        ops.log(s, user, "series", "series", r.id, before, ops.series_state(r), f"Série „{r.name}“: navazuje na sloučenou sérii", batch)
    for sid in into:
        r, keep = rows[sid], rows[final(sid)]
        before = ops.series_state(r)
        s.delete(r)
        s.flush()
        ops.log(s, user, "series", "series", sid, before, None, f"Série „{before['name']}“ sloučena do „{keep.name}“", batch)
        n += 1
    return n


def delete_empty(s: Session, user: str, series_id: int) -> None:
    r = s.get(SeriesRow, series_id)
    if r is None:
        raise ops.Conflict("Série neexistuje.")
    if s.query(EventRow.id).filter_by(series_id=series_id).first():
        raise ops.Conflict("Série má soutěže. Nejdřív je přesuňte, nebo sérii slučte s jinou.")
    if any((x.params or {}).get("series_id") == series_id for x in s.execute(select(SeriesRow)).scalars()):
        raise ops.Conflict("Na tuto sérii navazuje jiná. Nejdřív změňte její pravidlo.")
    before = ops.series_state(r)
    s.delete(r)
    s.flush()
    ops.log(s, user, "series", "series", series_id, before, None, f"Smazána prázdná série „{before['name']}“")
