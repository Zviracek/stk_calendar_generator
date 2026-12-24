"""Saving a checked import: events, their series, and (when a season is replaced) everything that hung on the old events.
The whole import is one batch in the change log, so it can be undone, including the season it replaced."""
from __future__ import annotations

import uuid
from copy import copy
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from core.importer import ImportResult
from core.series import THRESHOLD, GroupPlan, match_score, plan_groups
from . import ops, repo
from .models import EventRow, ImportRow, KindRow, PlacementRow


@dataclass
class Choices:
    """What the user decided on the check page. `joins`: {event number in the import: series id | None}; `groups`: approved Group keys.
    auto=True (bundled data, command line: nobody to ask) accepts every clear new series."""
    joins: dict = field(default_factory=dict)
    groups: set = field(default_factory=set)
    auto: bool = False


def group_key(g) -> str:
    return "g" + str(min(-e.id for e in g.events if e.id < 0))


def plan_series(s: Session, result: ImportResult) -> GroupPlan:
    """Only the parts of the plan that concern the imported events. Those have NEGATIVE ids: -(number in the import)."""
    existing = repo.load_events(s)
    others = [e for e in existing if e.season != result.year]
    new = []
    for ev in result.events:
        c = copy(ev)
        c.id, c.season = -ev.id, result.year
        new.append(c)
    p = plan_groups(new + [e for e in others if e.series_id is None], [e for e in others if e.series_id is not None],
                    [e for e in existing if e.season == result.year])
    return GroupPlan([j for j in p.joins if j.event.id < 0], [g for g in p.groups if any(e.id < 0 for e in g.events)], [e for e in p.alone if e.id < 0])


def _counterparts(old: list, new: dict) -> dict:
    """{old event id: new row id} for the same competition in the replaced and the imported version of a season."""
    pairs = sorted(((match_score(o, n), o.id, rid) for o in old for rid, n in new.items()), key=lambda t: (-t[0], t[1], t[2]))
    out, used = {}, set()
    for sc, oid, rid in pairs:
        if sc < THRESHOLD:
            break
        if oid not in out and rid not in used:
            out[oid] = rid
            used.add(rid)
    return out


def save_import(s: Session, result: ImportResult, *, created_by: str, options: dict, replace: bool, choices: Optional[Choices] = None) -> ImportRow:
    """Write an ImportResult. If replace: the season's existing events are deleted (after their links moved to the new ones)."""
    choices = choices or Choices(auto=True)
    batch, user = str(uuid.uuid4()), created_by
    plan = plan_series(s, result)
    old_rows = s.execute(select(EventRow).where(EventRow.season == result.year).options(selectinload(EventRow.placements))).scalars().all() if replace else []
    old = [repo._to_core(r) for r in old_rows]

    known = repo.load_kinds(s)
    for i, u in enumerate(result.report.get("unknown_kinds") or []):
        if u["key"] not in known:
            k = KindRow(key=u["key"], label=u["label"], color=u["color"], position=100 + len(known) + i, builtin=False)
            s.add(k)
            s.flush()
            ops.log(s, user, "import", "kind", 0, None, ops.kind_state(k), f"Import: nový druh soutěže „{k.label}“", batch, object_key=k.key)

    imp = ImportRow(year=result.year, created_by=created_by, options=options, report=result.report,
                    events_created=len(result.events), replaced_events=len(old))
    s.add(imp)
    s.flush()
    s.refresh(imp, ["created_at"])

    series_of: dict = {}                                       # event id in the plan (negative = imported) -> series id
    for j in plan.joins:
        series_of[j.event.id] = j.series_id if j.sure else choices.joins.get(-j.event.id)
    for g in plan.groups:
        if group_key(g) in choices.groups or (choices.auto and g.sure):
            latest = max(g.events, key=lambda e: (e.season, str(e.date)))
            sid = ops.new_series(s, user, name=latest.name, kind=latest.kind, cats=list(latest.cats), batch_id=batch).id
            series_of |= {e.id: sid for e in g.events}

    rows: dict = {}
    for ev in result.events:
        row = EventRow(name=ev.name, date=ev.date, end_date=ev.end, season=ev.date.year, status=ev.status, kind=ev.kind, cats=list(ev.cats),
                       tags=list(ev.tags), sort_order=ev.order, order_by_cal=ev.order_by_cal, grp=ev.group, legacy_name=ev.legacy_name,
                       show_date=ev.show_date, note=ev.note, import_id=imp.id, series_id=series_of.get(-ev.id), skipped_seasons=[])
        for cal, parts in ev.placements.items():
            for i, p in enumerate(parts):
                row.placements.append(PlacementRow(
                    calendar_key=cal, seq=i, visible=p.visible, cats=None if p.cats is None else list(p.cats),
                    style=p.style, level=p.level, tags=None if p.tags is None else list(p.tags), name=p.name))
        s.add(row)
        rows[ev.id] = row
    s.flush()

    by_row = {rows[ev.id].id: ev for ev in result.events}
    moved = _counterparts(old, by_row) if old else {}
    for o in old:
        if o.id in moved:
            r = s.get(EventRow, moved[o.id])
            r.carried_from_id, r.skipped_seasons = o.carried_from_id, list(o.skipped)
    s.flush()
    for r in rows.values():
        ops.log(s, user, "import", "event", r.id, None, ops.event_state(r), f"Import: „{r.name}“ ({ops._fmt(ops._iso(r.date))})", batch)
    for eid, sid in series_of.items():                          # ungrouped events of other seasons that got a series together with an imported one
        if eid > 0 and sid is not None:
            ops._edit(s, user, eid, lambda r: setattr(r, "series_id", sid), "import", batch)
    if old:
        for dep in s.execute(select(EventRow.id, EventRow.carried_from_id).where(EventRow.carried_from_id.in_([o.id for o in old]))).all():
            ops._edit(s, user, dep.id, lambda r: setattr(r, "carried_from_id", moved.get(dep.carried_from_id)), "import", batch)
        for r in old_rows:
            before = ops.event_state(r)
            s.delete(r)
            s.flush()
            ops.log(s, user, "import", "event", before["id"], before, None, f"Import: nahrazena „{before['name']}“ ({ops._fmt(before['date'])})", batch)
    ops.log(s, user, "import", "import", imp.id, None, ops.import_state(imp),
            f"Import roku {imp.year}: {imp.events_created} soutěží" + (f", nahrazeno {imp.replaced_events}" if old else ""), batch)
    return imp
