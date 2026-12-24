"""Translate between database rows and core objects. All DB access of the app goes through here."""
from __future__ import annotations

import datetime as dt
import secrets
from typing import Optional

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from core.model import CalendarSpec, Event, Part
from core.presets import ACCENTS, ALL_CATS, CALENDAR_NAMES, CALENDAR_ORDER, KINDS, load_calendar
from core.spec_io import spec_from_dict, spec_to_dict
from .models import CalendarRow, EventRow, ImportDraft, KindRow, SeriesRow, User, VersionRow


# ------------------------------------------------------------------ calendars
def seed_calendars(s: Session, reset: bool = False) -> list:
    """Create the 3 calendars (from the legacy configs) and the competition types if missing (idempotent). reset=True overwrites."""
    created = []
    for pos, (key, (label, color)) in enumerate(KINDS.items()):
        if s.get(KindRow, key) is None:
            s.add(KindRow(key=key, label=label, color=color, position=pos, builtin=True))
    for pos, key in enumerate(CALENDAR_ORDER):
        row = s.get(CalendarRow, key)
        if row is not None and not reset:
            continue
        spec = load_calendar(key)
        if row is None:
            row = CalendarRow(key=key, builtin=True, accent=ACCENTS[key])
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


def load_kinds(s: Session) -> dict:
    """{key: KindRow} in display order."""
    return {r.key: r for r in s.execute(select(KindRow).order_by(KindRow.position, KindRow.label)).scalars()}


def known_cats(specs: dict) -> set:
    return set(ALL_CATS) | {c for sp in specs.values() for col in sp.columns for c in col.cats}


# ------------------------------------------------------------------ events
def _to_core(r: EventRow) -> Event:
    ev = Event(id=r.id, name=r.name, date=r.date, end=r.end_date, cats=tuple(r.cats), kind=r.kind,
               tags=tuple(r.tags or ()), status=r.status, order=r.sort_order, order_by_cal=dict(r.order_by_cal or {}),
               group=r.grp, legacy_name=r.legacy_name, show_date=r.show_date, note=r.note,
               series_id=r.series_id, carried_from_id=r.carried_from_id, season=r.season, skipped=tuple(r.skipped_seasons or ()))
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
               VersionRow.share_token, VersionRow.options, VersionRow.changes).order_by(VersionRow.created_at.desc())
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
def list_series(s: Session) -> list:
    """[{row, events:{year:[(date, name)]}}] ordered by kind then name."""
    from .models import SeriesRow
    ser = s.execute(select(SeriesRow).order_by(SeriesRow.kind, SeriesRow.name)).scalars().all()
    ev = s.execute(select(EventRow.series_id, EventRow.season, EventRow.date, EventRow.status, EventRow.id).where(EventRow.series_id.is_not(None)).order_by(EventRow.date)).all()
    by: dict = {}
    for sid, season, date, status, eid in ev:
        by.setdefault(sid, {}).setdefault(season, []).append({"date": date, "status": status, "id": eid})
    return [{"row": r, "events": by.get(r.id, {})} for r in ser]
