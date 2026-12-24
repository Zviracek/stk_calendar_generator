"""Translate between database rows and core objects. All DB access of the app goes through here."""
from __future__ import annotations

import datetime as dt
import secrets
from typing import Optional

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from core.importer import ImportResult
from core.model import CalendarSpec, Event, Part
from core.presets import CALENDAR_NAMES, CALENDAR_ORDER, load_calendar
from core.spec_io import spec_from_dict, spec_to_dict
from .models import (CalendarRow, EventRow, ImportDraft, ImportRow, PlacementRow, User, VersionRow)


# ------------------------------------------------------------------ calendars
def seed_calendars(s: Session, reset: bool = False) -> list:
    """Create the 3 calendars from the legacy configs if missing (idempotent). reset=True overwrites."""
    created = []
    for pos, key in enumerate(CALENDAR_ORDER):
        row = s.get(CalendarRow, key)
        if row is not None and not reset:
            continue
        spec = load_calendar(key)
        if row is None:
            row = CalendarRow(key=key)
            s.add(row)
            created.append(key)
        row.title, row.short_name, row.position, row.config = spec.title, CALENDAR_NAMES[key], pos, spec_to_dict(spec)
    s.flush()
    return created


def load_specs(s: Session) -> dict:
    rows = s.execute(select(CalendarRow).order_by(CalendarRow.position)).scalars().all()
    return {r.key: spec_from_dict(r.key, r.title, r.config) for r in rows}


def calendar_names(s: Session) -> dict:
    return {r.key: r.short_name for r in s.execute(select(CalendarRow).order_by(CalendarRow.position)).scalars()}


# ------------------------------------------------------------------ events
def _to_core(r: EventRow) -> Event:
    ev = Event(id=r.id, name=r.name, date=r.date, end=r.end_date, cats=tuple(r.cats), kind=r.kind,
               tags=tuple(r.tags or ()), status=r.status, order=r.sort_order, order_by_cal=dict(r.order_by_cal or {}),
               group=r.grp, legacy_name=r.legacy_name, show_date=r.show_date, note=r.note,
               series_id=r.series_id, carried_from_id=r.carried_from_id)
    for p in r.placements:
        ev.placements.setdefault(p.calendar_key, []).append(Part(
            cats=None if p.cats is None else tuple(p.cats), style=p.style, level=p.level,
            tags=None if p.tags is None else tuple(p.tags), name=p.name, visible=p.visible))
    return ev


def load_events(s: Session, year: Optional[int] = None) -> list:
    q = select(EventRow).options(selectinload(EventRow.placements)).order_by(EventRow.date.nulls_last(), EventRow.sort_order, EventRow.id)
    if year is not None:
        a, b = dt.date(year, 1, 1), dt.date(year, 12, 31)
        q = q.where(or_(EventRow.season == year, EventRow.date.between(a, b), EventRow.end_date.between(a, b)))
    return [_to_core(r) for r in s.execute(q).scalars().all()]


def get_event(s: Session, event_id: int) -> Optional[Event]:
    r = s.execute(select(EventRow).options(selectinload(EventRow.placements)).where(EventRow.id == event_id)).scalar_one_or_none()
    return _to_core(r) if r else None


def season_overview(s: Session) -> list:
    """[{year, events, tentative, unscheduled}] newest first."""
    rows = s.execute(select(EventRow.season, func.count(EventRow.id),
                            func.sum(case((EventRow.status == "tentative", 1), else_=0)),
                            func.sum(case((EventRow.status == "unscheduled", 1), else_=0)))
                     .group_by(EventRow.season).order_by(EventRow.season.desc())).all()
    return [{"year": int(y), "events": int(n), "tentative": int(t or 0), "unscheduled": int(u or 0)} for y, n, t, u in rows]


def count_events(s: Session, year: int) -> int:
    return s.execute(select(func.count(EventRow.id)).where(EventRow.season == year)).scalar_one()


def save_import(s: Session, result: ImportResult, *, created_by: str, options: dict, replace: bool) -> ImportRow:
    """Write an ImportResult. If replace: first delete all events dated in that year (placements cascade)."""
    year = result.year
    replaced = 0
    if replace:
        replaced = count_events(s, year)
        s.execute(delete(EventRow).where(EventRow.season == year))
    imp = ImportRow(year=year, created_by=created_by, options=options, report=result.report,
                    events_created=len(result.events), replaced_events=replaced)
    s.add(imp)
    s.flush()
    for ev in result.events:
        row = EventRow(name=ev.name, date=ev.date, end_date=ev.end, season=ev.date.year, status=ev.status, kind=ev.kind, cats=list(ev.cats),
                       tags=list(ev.tags), sort_order=ev.order, order_by_cal=ev.order_by_cal, grp=ev.group,
                       legacy_name=ev.legacy_name, show_date=ev.show_date, note=ev.note, import_id=imp.id)
        for cal, parts in ev.placements.items():
            for i, p in enumerate(parts):
                row.placements.append(PlacementRow(
                    calendar_key=cal, seq=i, visible=p.visible, cats=None if p.cats is None else list(p.cats),
                    style=p.style, level=p.level, tags=None if p.tags is None else list(p.tags), name=p.name))
        s.add(row)
    s.flush()
    ensure_series(s)
    return imp


# ------------------------------------------------------------------ import drafts
def create_draft(s: Session, payload: dict, created_by: str) -> str:
    import uuid
    did = str(uuid.uuid4())
    s.add(ImportDraft(id=did, payload=payload, created_by=created_by))
    s.flush()
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)
    s.execute(delete(ImportDraft).where(ImportDraft.created_at < cutoff))
    return did


def get_draft(s: Session, did: str) -> Optional[ImportDraft]:
    return s.get(ImportDraft, did)


# ------------------------------------------------------------------ versions
def list_versions(s: Session, calendar_key: str = None, year: int = None) -> list:
    q = select(VersionRow.id, VersionRow.calendar_key, VersionRow.year, VersionRow.label, VersionRow.date_str,
               VersionRow.created_at, VersionRow.created_by, VersionRow.event_count, VersionRow.warning_count,
               VersionRow.share_token, VersionRow.options).order_by(VersionRow.created_at.desc())
    if calendar_key:
        q = q.where(VersionRow.calendar_key == calendar_key)
    if year:
        q = q.where(VersionRow.year == year)
    return [r._asdict() for r in s.execute(q)]


def set_share(s: Session, version_id: int, on: bool) -> Optional[str]:
    v = s.get(VersionRow, version_id)
    if v is None:
        return None
    v.share_token = secrets.token_urlsafe(24) if on else None
    s.flush()
    return v.share_token


# ------------------------------------------------------------------ users
def get_user(s: Session, username: str) -> Optional[User]:
    return s.execute(select(User).where(func.lower(User.username) == username.lower())).scalar_one_or_none()


# ------------------------------------------------------------------ series
def _default_rule(kind, cats):
    from core.recurrence import default_rule
    return default_rule(kind, cats)


def ensure_series(s: Session) -> int:
    """Give every dated event without a series one (matching it to last season's occurrence). Idempotent."""
    from core.series import assign_series
    from .models import SeriesRow
    rows = s.execute(select(EventRow).where(EventRow.date.is_not(None)).options(selectinload(EventRow.placements))).scalars().all()
    if not any(r.series_id is None for r in rows):
        return 0
    by_year: dict = {}
    for r in rows:
        by_year.setdefault(r.date.year, []).append(_to_core(r))
    known = {r.id: r.series_id for r in rows if r.series_id is not None}
    assign = assign_series(by_year, known)
    tokens: dict = {}
    for eid, ref in assign.items():
        if isinstance(ref, str):
            tokens.setdefault(ref, []).append(eid)
    by_id = {r.id: r for r in rows}
    made = {}
    for tok, ids in tokens.items():
        latest = max((by_id[i] for i in ids), key=lambda r: (r.date, r.id))
        sr = SeriesRow(name=latest.name, kind=latest.kind, cats=list(latest.cats), rule=_default_rule(latest.kind, latest.cats), params={}, active=True)
        s.add(sr)
        made[tok] = sr
    s.flush()
    for eid, ref in assign.items():
        by_id[eid].series_id = made[ref].id if isinstance(ref, str) else ref
    s.flush()
    return len(made)


def list_series(s: Session) -> list:
    """[{row, events:{year:[(date, name)]}}] ordered by kind then name."""
    from .models import SeriesRow
    ser = s.execute(select(SeriesRow).order_by(SeriesRow.kind, SeriesRow.name)).scalars().all()
    ev = s.execute(select(EventRow.series_id, EventRow.season, EventRow.date, EventRow.status, EventRow.id).where(EventRow.series_id.is_not(None)).order_by(EventRow.date)).all()
    by: dict = {}
    for sid, season, date, status, eid in ev:
        by.setdefault(sid, {}).setdefault(season, []).append({"date": date, "status": status, "id": eid})
    return [{"row": r, "events": by.get(r.id, {})} for r in ser]
