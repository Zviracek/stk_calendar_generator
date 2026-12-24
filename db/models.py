"""SQLAlchemy models. One migration (migrations/versions/0001_initial.py) creates all of this from an empty database."""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import (JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint, false, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONT = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CalendarRow(Base):
    """Calendar definition. Scalars as columns, structure (columns, styles, kind rules, ...) as JSON."""
    __tablename__ = "calendars"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    short_name: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict] = mapped_column(JSONT)
    accent: Mapped[str] = mapped_column(String(9), default="#1b2540", server_default="#1b2540")     # band colour of its page
    builtin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())            # shipped with the app: can be reset, not deleted


class KindRow(Base):
    """Competition type (MČR, Český pohár, ...): the global classification of an event and its colour in the app's lists."""
    __tablename__ = "event_kinds"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    label: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(9))
    position: Mapped[int] = mapped_column(Integer, default=0)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)


class ImportRow(Base):
    __tablename__ = "imports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[Optional[str]] = mapped_column(String(80))
    options: Mapped[dict] = mapped_column(JSONT)
    report: Mapped[dict] = mapped_column(JSONT)
    events_created: Mapped[int] = mapped_column(Integer, default=0)
    replaced_events: Mapped[int] = mapped_column(Integer, default=0)


class ImportDraft(Base):
    """Uploaded files waiting for 'check -> confirm'. Cleaned up after 7 days."""
    __tablename__ = "import_drafts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONT)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[Optional[str]] = mapped_column(String(80))


class SeriesRow(Base):
    """A recurring competition (name + categories), and how its next date is predicted."""
    __tablename__ = "series"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))
    cats: Mapped[list] = mapped_column(JSONT)
    rule: Mapped[str] = mapped_column(String(24), default="nearest_weekday")
    params: Mapped[dict] = mapped_column(JSONT, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChangeLog(Base):
    """Every edit with before/after snapshots -> undo. batch_id groups e.g. one rollover."""
    __tablename__ = "change_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    username: Mapped[Optional[str]] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(24))
    object_type: Mapped[str] = mapped_column(String(12))
    object_id: Mapped[int] = mapped_column(Integer)                       # 0 for objects with a text key
    object_key: Mapped[Optional[str]] = mapped_column(String(40))         # calendar / kind key
    before: Mapped[Optional[dict]] = mapped_column(JSONT)
    after: Mapped[Optional[dict]] = mapped_column(JSONT)
    batch_id: Mapped[Optional[str]] = mapped_column(String(36), index=True)
    summary: Mapped[str] = mapped_column(String(400), default="")
    undone: Mapped[bool] = mapped_column(Boolean, default=False)
    reverts_id: Mapped[Optional[int]] = mapped_column(Integer)


class EventRow(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    date: Mapped[Optional[dt.date]] = mapped_column(Date, index=True)      # NULL = not scheduled yet (status 'unscheduled')
    end_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    season: Mapped[int] = mapped_column(Integer, index=True)            # calendar year this event belongs to
    status: Mapped[str] = mapped_column(String(12), default="confirmed")
    kind: Mapped[str] = mapped_column(String(20), index=True)
    cats: Mapped[list] = mapped_column(JSONT)
    tags: Mapped[list] = mapped_column(JSONT, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    order_by_cal: Mapped[dict] = mapped_column(JSONT, default=dict)
    grp: Mapped[str] = mapped_column(String(60), default="")
    legacy_name: Mapped[str] = mapped_column(String(300), default="")
    show_date: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    import_id: Mapped[Optional[int]] = mapped_column(ForeignKey("imports.id", ondelete="SET NULL"))
    series_id: Mapped[Optional[int]] = mapped_column(ForeignKey("series.id", ondelete="SET NULL"), index=True)
    carried_from_id: Mapped[Optional[int]] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"), index=True)
    skipped_seasons: Mapped[list] = mapped_column(JSONT, default=list, server_default="[]")   # "letos se nekoná": not offered for these
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    placements: Mapped[list["PlacementRow"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="PlacementRow.seq")


class PlacementRow(Base):
    """Per-calendar override of how an event is shown. No rows = the calendar's kind rule decides."""
    __tablename__ = "placements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    calendar_key: Mapped[str] = mapped_column(ForeignKey("calendars.key", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer, default=0)
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    cats: Mapped[Optional[list]] = mapped_column(JSONT)
    style: Mapped[Optional[str]] = mapped_column(String(20))
    level: Mapped[Optional[str]] = mapped_column(String(12))
    tags: Mapped[Optional[list]] = mapped_column(JSONT)
    name: Mapped[Optional[str]] = mapped_column(String(300))
    event: Mapped[EventRow] = relationship(back_populates="placements")


class VersionRow(Base):
    """A published calendar: the exact PDF + HTML that were generated, optionally shared by a secret link."""
    __tablename__ = "calendar_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    calendar_key: Mapped[str] = mapped_column(ForeignKey("calendars.key", ondelete="CASCADE"))
    year: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(60))
    date_str: Mapped[str] = mapped_column(String(20))
    options: Mapped[dict] = mapped_column(JSONT, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[Optional[str]] = mapped_column(String(80))
    pdf: Mapped[bytes] = mapped_column(LargeBinary)
    html: Mapped[str] = mapped_column(Text)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, default=0)
    snapshot: Mapped[Optional[dict]] = mapped_column(JSONT)          # what was shown (core/versions.py); NULL before 1.3.0
    changes: Mapped[Optional[dict]] = mapped_column(JSONT)           # summary against the previous version
    share_token: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    __table_args__ = (Index("ix_versions_cal_year", "calendar_key", "year"),)
