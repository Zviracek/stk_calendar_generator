"""All data-changing operations of the app. Each one writes a ChangeLog row with before/after snapshots,
so every change can be undone (and an undo can be undone = redo). Callers commit the transaction."""
from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from core.model import CANCELLED, CONFIRMED, STATUSES, TENTATIVE, UNSCHEDULED, Part
from core.recurrence import RULES, default_rule
from core.rollover import Pick, SeriesInfo, build_new_events, candidates
from . import repo
from .models import CalendarRow, ChangeLog, EventRow, ImportRow, KindRow, PlacementRow, SeriesRow, VersionRow

CZ_MONTH = lambda d: f"{d.day}. {d.month}. {d.year}"


class Conflict(Exception):
    """An operation cannot be done (message is shown to the user, Czech)."""


# ------------------------------------------------------------------ snapshots
def _iso(d):
    return d.isoformat() if d else None


def event_state(r: EventRow) -> dict:
    skipped = {"skipped_seasons": list(r.skipped_seasons)} if r.skipped_seasons else {}      # only when used: older log entries stay comparable
    return skipped | {
        "id": r.id, "name": r.name, "date": _iso(r.date), "end_date": _iso(r.end_date), "season": r.season, "status": r.status,
        "kind": r.kind, "cats": list(r.cats), "tags": list(r.tags or []), "sort_order": r.sort_order,
        "order_by_cal": dict(r.order_by_cal or {}), "grp": r.grp, "legacy_name": r.legacy_name, "show_date": r.show_date,
        "note": r.note, "series_id": r.series_id, "carried_from_id": r.carried_from_id,
        "placements": [{"calendar_key": p.calendar_key, "seq": p.seq, "visible": p.visible, "cats": p.cats, "style": p.style,
                        "level": p.level, "tags": p.tags, "name": p.name}
                       for p in sorted(r.placements, key=lambda p: (p.calendar_key, p.seq))],
    }


def series_state(r: SeriesRow) -> dict:
    return {"id": r.id, "name": r.name, "kind": r.kind, "cats": list(r.cats), "rule": r.rule, "params": dict(r.params or {}),
            "active": r.active, "note": r.note}


def calendar_state(r: CalendarRow) -> dict:
    return {"key": r.key, "title": r.title, "short_name": r.short_name, "position": r.position, "config": r.config, "accent": r.accent, "builtin": r.builtin}


def kind_state(r: KindRow) -> dict:
    return {"key": r.key, "label": r.label, "color": r.color, "position": r.position, "builtin": r.builtin}


def import_state(r: ImportRow) -> dict:
    return {"id": r.id, "year": r.year, "created_at": r.created_at.isoformat(), "created_by": r.created_by, "options": r.options, "report": r.report,
            "events_created": r.events_created, "replaced_events": r.replaced_events}


def canon(state: Optional[dict]) -> str:
    return json.dumps(state, sort_keys=True, ensure_ascii=False, default=str)


def _load_event(s: Session, eid: int) -> Optional[EventRow]:
    return s.execute(select(EventRow).where(EventRow.id == eid).options(selectinload(EventRow.placements))).scalar_one_or_none()


def current_state(s: Session, object_type: str, object_id: int, object_key: Optional[str] = None) -> Optional[dict]:
    if object_type == "event":
        r = _load_event(s, object_id)
        return event_state(r) if r else None
    model, state = {"series": (SeriesRow, series_state), "calendar": (CalendarRow, calendar_state), "kind": (KindRow, kind_state),
                    "import": (ImportRow, import_state)}[object_type]
    r = s.get(model, object_key or object_id)
    return state(r) if r else None


def _guard_removal(s: Session, object_type: str, key: str) -> None:
    """Undoing 'created a calendar / type' deletes it: refuse while something depends on it."""
    used = (s.query(VersionRow.id).filter_by(calendar_key=key).first() or s.query(PlacementRow.id).filter_by(calendar_key=key).first()
            if object_type == "calendar" else s.query(EventRow.id).filter_by(kind=key).first())
    if used:
        raise Conflict("Kalendář už má uložené verze nebo vlastní nastavení soutěží. Smažte ho v Nastavení." if object_type == "calendar"
                       else "Tento druh už má nějaká soutěž, nejdřív jí ho změňte.")


def apply_state(s: Session, object_type: str, object_id: int, state: Optional[dict], object_key: Optional[str] = None) -> None:
    if object_type in ("calendar", "kind", "import"):
        model = {"calendar": CalendarRow, "kind": KindRow, "import": ImportRow}[object_type]
        r = s.get(model, object_key or object_id)
        if state is None:
            if object_type != "import":
                _guard_removal(s, object_type, object_key)
            if r:
                s.delete(r)
        else:
            if r is None:
                r = model(); s.add(r)
            for k, v in state.items():
                setattr(r, k, dt.datetime.fromisoformat(v) if k == "created_at" else v)
        s.flush()
        return
    if object_type == "series":
        r = s.get(SeriesRow, object_id)
        if state is None:
            if r:
                s.delete(r)
        else:
            if r is None:
                r = SeriesRow(id=object_id); s.add(r)
            r.name, r.kind, r.cats, r.rule, r.params, r.active, r.note = (state["name"], state["kind"], state["cats"], state["rule"],
                                                                         state["params"], state["active"], state["note"])
        s.flush()
        return
    r = _load_event(s, object_id)
    if state is None:
        if r:
            s.delete(r)
        s.flush()
        return
    if r is None:
        r = EventRow(id=object_id); s.add(r)
    d = lambda v: dt.date.fromisoformat(v) if v else None
    r.name, r.date, r.end_date, r.season, r.status, r.kind = state["name"], d(state["date"]), d(state["end_date"]), state["season"], state["status"], state["kind"]
    r.cats, r.tags, r.sort_order, r.order_by_cal, r.grp = state["cats"], state["tags"], state["sort_order"], state["order_by_cal"], state["grp"]
    r.skipped_seasons = state.get("skipped_seasons", [])
    r.legacy_name, r.show_date, r.note, r.series_id, r.carried_from_id = state["legacy_name"], state["show_date"], state["note"], state["series_id"], state["carried_from_id"]
    r.placements.clear()
    s.flush()
    for p in state["placements"]:
        r.placements.append(PlacementRow(**p))
    s.flush()


def log(s: Session, user: str, action: str, object_type: str, object_id: int, before, after, summary: str,
        batch_id: Optional[str] = None, reverts_id: Optional[int] = None, object_key: Optional[str] = None) -> ChangeLog:
    row = ChangeLog(username=user, action=action, object_type=object_type, object_id=object_id, object_key=object_key, before=before, after=after,
                    summary=summary[:400], batch_id=batch_id, reverts_id=reverts_id)
    s.add(row)
    s.flush()
    return row


# ------------------------------------------------------------------ validation
def clean_event_fields(f: dict, known_cats: set, kinds: set) -> dict:
    """Validate/normalise form input. Raises Conflict with a Czech message."""
    name = (f.get("name") or "").strip()
    if not name:
        raise Conflict("Název je povinný.")
    if len(name) > 300:
        raise Conflict("Název je příliš dlouhý (max. 300 znaků).")
    status = f.get("status") or CONFIRMED
    if status not in STATUSES:
        raise Conflict("Neznámý stav.")
    date, end = f.get("date"), f.get("end_date")
    if status == UNSCHEDULED:
        date, end = None, None
    elif date is None:
        raise Conflict("Doplňte datum, nebo zvolte stav „bez termínu“.")
    if end is not None and (date is None or end < date):
        raise Conflict("Konec akce nesmí být před jejím začátkem.")
    if end is not None and (end - date).days > 31:
        raise Conflict("Akce trvá déle než 31 dní, zkontrolujte datum konce.")
    cats = [c for c in dict.fromkeys(f.get("cats") or []) if c]
    bad = [c for c in cats if c not in known_cats]
    if bad:
        raise Conflict(f"Neznámá kategorie: {', '.join(bad)}.")
    if not cats:
        raise Conflict("Vyberte alespoň jednu kategorii.")
    kind = f.get("kind")
    if kind not in kinds:
        raise Conflict("Neznámý druh soutěže.")
    season = date.year if date else int(f.get("season") or 0)
    if not season:
        raise Conflict("U soutěže bez termínu zvolte sezónu.")
    tags = [t.strip() for t in (f.get("tags") or []) if t and t.strip()]
    return {"name": name, "date": date, "end_date": end, "status": status, "cats": cats, "kind": kind, "season": season,
            "tags": tags, "show_date": bool(f.get("show_date")), "note": (f.get("note") or "").strip(),
            "series_id": f.get("series_id")}           # None = leave as it is, 0 = no series, "new" = a new series named after the event


STATUS_CZ = {"confirmed": "potvrzeno", "tentative": "nepotvrzeno", "unscheduled": "bez termínu", "cancelled": "zrušeno"}


def _summary_update(before: dict, after: dict) -> str:
    bits = []
    if before["date"] != after["date"]:
        bits.append(f"termín {_fmt(before['date'])} → {_fmt(after['date'])}")
    if before["status"] != after["status"]:
        bits.append(f"stav {STATUS_CZ.get(before['status'], before['status'])} → {STATUS_CZ.get(after['status'], after['status'])}")
    if before["name"] != after["name"]:
        bits.append(f"název „{before['name']}“")
    if before["cats"] != after["cats"]:
        bits.append("kategorie")
    if before["kind"] != after["kind"]:
        bits.append("druh")
    if before["series_id"] != after["series_id"]:
        bits.append("zařazení do série" if after["series_id"] else "vyřazení ze série")
    skipped = [y for y in after.get("skipped_seasons", []) if y not in before.get("skipped_seasons", [])]
    if skipped:
        bits.append(f"v sezóně {', '.join(map(str, skipped))} se nekoná")
    if before["placements"] != after["placements"]:
        bits.append("zobrazení v kalendářích")
    return f"„{after['name']}“: " + (", ".join(bits) or "drobná úprava")


def _fmt(iso):
    return CZ_MONTH(dt.date.fromisoformat(iso)) if iso else "bez termínu"


# ------------------------------------------------------------------ event CRUD
def _set_placements(s: Session, r: EventRow, placements: Optional[dict]) -> None:
    """placements: {calendar_key: None (reset to default) | [Part]}; calendars not mentioned are untouched."""
    for cal, parts in (placements or {}).items():
        for p in [p for p in r.placements if p.calendar_key == cal]:
            r.placements.remove(p)
        s.flush()
        for i, pt in enumerate(parts or []):
            r.placements.append(PlacementRow(calendar_key=cal, seq=i, visible=pt.visible, cats=None if pt.cats is None else list(pt.cats),
                                             style=pt.style, level=pt.level, tags=None if pt.tags is None else list(pt.tags), name=pt.name))


def new_series(s: Session, user: str, *, name: str, kind: str, cats: list, active: bool = True, batch_id: Optional[str] = None) -> SeriesRow:
    r = SeriesRow(name=name, kind=kind, cats=list(cats), rule=default_rule(kind, cats), params={}, active=active, note="")
    s.add(r)
    s.flush()
    log(s, user, "series", "series", r.id, None, series_state(r), f"Vytvořena série „{r.name}“" + ("" if active else " (ukončená)"), batch_id)
    return r


def _resolve_series(s: Session, user: str, ref, fields: dict, batch_id: Optional[str]) -> Optional[int]:
    if ref == "new":
        return new_series(s, user, name=fields["name"], kind=fields["kind"], cats=fields["cats"], batch_id=batch_id).id
    if ref and s.get(SeriesRow, int(ref)) is None:
        raise Conflict("Zvolená série už neexistuje.")
    return int(ref) if ref else None


def create_event(s: Session, user: str, fields: dict, placements: Optional[dict] = None, action: str = "create",
                 batch_id: Optional[str] = None, summary: Optional[str] = None, extra: Optional[dict] = None) -> EventRow:
    if fields.get("series_id") == "new":
        batch_id = batch_id or str(uuid.uuid4())
    series_id = _resolve_series(s, user, fields.get("series_id"), fields, batch_id)
    nxt = (s.execute(select(EventRow.sort_order).where(EventRow.season == fields["season"]).order_by(EventRow.sort_order.desc()).limit(1)).scalar() or 0) + 1
    r = EventRow(name=fields["name"], date=fields["date"], end_date=fields["end_date"], season=fields["season"], status=fields["status"],
                 kind=fields["kind"], cats=fields["cats"], tags=fields["tags"], show_date=fields["show_date"], note=fields["note"],
                 sort_order=nxt, order_by_cal={}, grp="", legacy_name="", series_id=series_id)
    for k, v in (extra or {}).items():
        setattr(r, k, v)
    s.add(r)
    s.flush()
    _set_placements(s, r, placements)
    s.flush()
    s.refresh(r, ["placements"])
    after = event_state(r)
    log(s, user, action, "event", r.id, None, after, summary or f"Vytvořena soutěž „{r.name}“ ({_fmt(after['date'])})", batch_id)
    return r


def update_event(s: Session, user: str, event_id: int, fields: dict, placements: Optional[dict] = None, action: str = "update",
                 batch_id: Optional[str] = None) -> EventRow:
    r = _load_event(s, event_id)
    if r is None:
        raise Conflict("Soutěž neexistuje.")
    before = event_state(r)
    r.name, r.date, r.end_date, r.season, r.status, r.kind = fields["name"], fields["date"], fields["end_date"], fields["season"], fields["status"], fields["kind"]
    r.cats, r.tags, r.show_date, r.note = fields["cats"], fields["tags"], fields["show_date"], fields["note"]
    if fields.get("series_id") is not None:
        if fields["series_id"] == "new":
            batch_id = batch_id or str(uuid.uuid4())
        r.series_id = _resolve_series(s, user, fields["series_id"], fields, batch_id)
    _set_placements(s, r, placements)
    s.flush()
    s.refresh(r, ["placements"])
    after = event_state(r)
    if canon(before) != canon(after):
        log(s, user, action, "event", r.id, before, after, _summary_update(before, after), batch_id)
    return r


def delete_event(s: Session, user: str, event_id: int) -> None:
    r = _load_event(s, event_id)
    if r is None:
        return
    before = event_state(r)
    s.delete(r)
    s.flush()
    log(s, user, "delete", "event", event_id, before, None, f"Smazána soutěž „{before['name']}“ ({_fmt(before['date'])})")


def duplicate_event(s: Session, user: str, event_id: int) -> EventRow:
    r = _load_event(s, event_id)
    if r is None:
        raise Conflict("Soutěž neexistuje.")
    f = {"name": r.name, "date": r.date, "end_date": r.end_date, "status": r.status, "cats": list(r.cats), "kind": r.kind,
         "season": r.season, "tags": list(r.tags or []), "show_date": r.show_date, "note": r.note, "series_id": r.series_id}
    parts = {}
    for cal in {p.calendar_key for p in r.placements}:
        parts[cal] = [Part(cats=None if p.cats is None else tuple(p.cats), style=p.style, level=p.level,
                           tags=None if p.tags is None else tuple(p.tags), name=p.name, visible=p.visible)
                      for p in sorted(r.placements, key=lambda p: p.seq) if p.calendar_key == cal]
    return create_event(s, user, f, parts, action="duplicate", summary=f"Zkopírována soutěž „{r.name}“")


def set_dates_bulk(s: Session, user: str, updates: list, action: str, status: Optional[str] = None) -> int:
    """updates: [(event_id, date|None, status|None)]. Used by 'to schedule' and 'to confirm'. Returns number changed."""
    n = 0
    batch = str(uuid.uuid4())
    for eid, date, st in updates:
        r = _load_event(s, eid)
        if r is None:
            continue
        before = event_state(r)
        if date is not None:
            if r.end_date and r.date:
                r.end_date = date + (r.end_date - r.date)
            r.date, r.season = date, date.year
        new_status = st or status
        if new_status:
            if new_status == UNSCHEDULED:
                r.date = r.end_date = None
            r.status = new_status
        elif date is not None and r.status == UNSCHEDULED:
            r.status = CONFIRMED
        s.flush()
        s.refresh(r, ["placements"])
        after = event_state(r)
        if canon(before) != canon(after):
            log(s, user, action, "event", r.id, before, after, _summary_update(before, after), batch)
            n += 1
    return n


# ------------------------------------------------------------------ series
def update_series(s: Session, user: str, series_id: int, *, rule: str, params: dict, active: bool, name: Optional[str] = None, note: str = "") -> SeriesRow:
    r = s.get(SeriesRow, series_id)
    if r is None:
        raise Conflict("Série neexistuje.")
    if rule not in RULES:
        raise Conflict("Neznámé pravidlo.")
    if rule == "same_as_series":
        anchor = params.get("series_id")
        if not anchor or int(anchor) == series_id or s.get(SeriesRow, int(anchor)) is None:
            raise Conflict("Zvolte jinou existující sérii, na kterou tato navazuje.")
    before = series_state(r)
    r.rule, r.params, r.active, r.note = rule, params, active, note
    if name:
        r.name = name.strip()[:300]
    s.flush()
    after = series_state(r)
    if canon(before) != canon(after):
        log(s, user, "series", "series", r.id, before, after, f"Série „{r.name}“: pravidlo / stav upraveno")
    return r


# ------------------------------------------------------------------ rollover
def rollover_rows(s: Session, src_year: int, dst_year: int) -> dict:
    """Everything the wizard needs: offered rows (not yet carried, series active), counts, existing target events.
    Competitions that were left out of the source season on purpose are offered from their last occurrence."""
    everything = repo.load_events(s)
    src = [e for e in everything if e.date and (e.date.year == src_year or (e.date.year < src_year and src_year in e.skipped))]
    target = repo.load_events(s, dst_year)
    series = {r.id: SeriesInfo(r.id, r.name, r.kind, r.rule, dict(r.params or {}), r.active) for r in s.execute(select(SeriesRow)).scalars()}
    carried = {t.carried_from_id for t in target if t.carried_from_id}
    hist: dict = {}
    for e in everything:
        if e.series_id is not None and e.date:
            hist.setdefault(e.series_id, []).append((e.date.year, e.date))
    rows = candidates(src, series, carried, dst_year, target, hist)
    return {"rows": rows, "by_id": {r.source.id: r for r in rows}, "source_total": len(src),
            "carried": len([e for e in src if e.id in carried]), "target": target, "series": series}


def commit_rollover(s: Session, user: str, src_year: int, dst_year: int, picks: list, dated_status: str = TENTATIVE) -> dict:
    info = rollover_rows(s, src_year, dst_year)
    plan = build_new_events(info["by_id"], picks, dst_year, dated_status)
    if plan.errors:
        raise Conflict(" ".join(plan.errors))
    batch, made = str(uuid.uuid4()), {}

    def series_for(source_id: int, active: bool = True) -> int:
        """Carrying (or ending) a competition says that it recurs, so an ungrouped one gets its series now."""
        ev = info["by_id"][source_id].source
        if ev.series_id is not None or source_id in made:
            return ev.series_id or made[source_id]
        sid = made[source_id] = new_series(s, user, name=ev.name, kind=ev.kind, cats=list(ev.cats), active=active, batch_id=batch).id
        _edit(s, user, source_id, lambda r: setattr(r, "series_id", sid), "series", batch)
        return sid

    for ne in plan.new:
        f = {"name": ne.name, "date": ne.date, "end_date": ne.end, "status": ne.status, "cats": list(ne.cats), "kind": ne.kind,
             "season": ne.season, "tags": list(ne.tags), "show_date": ne.show_date, "note": ne.note, "series_id": series_for(ne.source_id)}
        create_event(s, user, f, {cal: parts for cal, parts in ne.placements.items()}, action="rollover", batch_id=batch,
                     summary=f"Převzato „{ne.name}“ {'→ ' + CZ_MONTH(ne.date) if ne.date else '(bez termínu)'}",
                     extra={"carried_from_id": ne.source_id, "order_by_cal": dict(ne.order_by_cal), "grp": ne.group,
                            "sort_order": ne.order})
    retired = {series_for(i, active=False) for i in plan.retire}
    for sid in sorted(retired):
        sr = s.get(SeriesRow, sid)
        if sr and sr.active:
            before = series_state(sr)
            sr.active = False
            s.flush()
            log(s, user, "series", "series", sr.id, before, series_state(sr), f"Série „{sr.name}“ se už nekoná", batch)
    for i in plan.skip:
        _edit(s, user, i, lambda r: setattr(r, "skipped_seasons", sorted({*(r.skipped_seasons or []), dst_year})), "skip", batch)
    s.flush()
    return {"batch": batch, "created": len(plan.new), "dated": len([n for n in plan.new if n.date]),
            "unscheduled": len([n for n in plan.new if not n.date]), "retired": len(retired), "skipped": len(plan.skip)}


# ------------------------------------------------------------------ undo
def _check_current(s: Session, e: ChangeLog) -> None:
    if canon(current_state(s, e.object_type, e.object_id, e.object_key)) != canon(e.after):
        raise Conflict(f"Nelze vrátit: „{e.summary}“ se od té doby změnilo. Nejdřív vraťte pozdější změny.")


def undo(s: Session, user: str, log_id: int) -> None:
    e = s.get(ChangeLog, log_id)
    if e is None:
        raise Conflict("Záznam neexistuje.")
    if e.undone:
        raise Conflict("Tato změna už je vrácená.")
    _undo_entries(s, user, [e])


def undo_batch(s: Session, user: str, batch_id: str) -> int:
    entries = s.execute(select(ChangeLog).where(ChangeLog.batch_id == batch_id, ChangeLog.undone.is_(False)).order_by(ChangeLog.id.desc())).scalars().all()
    if not entries:
        raise Conflict("Není co vracet.")
    _undo_entries(s, user, entries)
    return len(entries)


def _undo_entries(s: Session, user: str, entries: list) -> None:
    # check ALL first (atomic): applying in reverse order, each state must equal what the entry recorded as 'after'
    for e in entries:
        _check_current(s, e)
    batch = str(uuid.uuid4()) if len(entries) > 1 else None
    for e in entries:
        apply_state(s, e.object_type, e.object_id, e.before, e.object_key)
        e.undone = True
        if e.action in ("undo", "redo") and e.reverts_id:          # undoing an undo = redo: the original is "done" again
            orig = s.get(ChangeLog, e.reverts_id)
            if orig:
                orig.undone = False
        log(s, user, "redo" if e.action == "undo" else "undo", e.object_type, e.object_id, e.after, e.before,
            f"{'Znovu provedeno' if e.action == 'undo' else 'Vráceno'}: {e.summary.split(': ', 1)[-1] if e.action == 'undo' else e.summary}", batch, reverts_id=e.id, object_key=e.object_key)
    s.flush()


def batch_sizes(s: Session, batch_ids) -> dict:
    """{batch_id: number of changes still in effect}, over the whole log (not only the page shown)."""
    q = select(ChangeLog.batch_id, func.count(ChangeLog.id)).where(ChangeLog.batch_id.in_(list(batch_ids)), ChangeLog.undone.is_(False)).group_by(ChangeLog.batch_id)
    return {b: n for b, n in s.execute(q)}


def recent_changes(s: Session, limit: int = 100) -> list:
    return s.execute(select(ChangeLog).order_by(ChangeLog.id.desc()).limit(limit)).scalars().all()


# ====================================================================== grid-editor operations
from core import editing as ed                                  # noqa: E402


def _edit(s: Session, user: str, event_id: int, fn, action: str = "update", batch_id: Optional[str] = None) -> EventRow:
    r = _load_event(s, event_id)
    if r is None:
        raise Conflict("Soutěž už neexistuje. Obnovte stránku.")
    before = event_state(r)
    fn(r)
    s.flush()
    s.refresh(r, ["placements"])
    after = event_state(r)
    if canon(before) != canon(after):
        log(s, user, action, "event", r.id, before, after, _summary_update(before, after), batch_id)
    return r


def edit_cats(s: Session, user: str, event_id: int, specs: dict, calendar: Optional[str], add: list, remove: list,
              batch_id: Optional[str] = None) -> EventRow:
    """calendar None = all calendars (changes the event); else only that calendar (creates/updates an override)."""
    if calendar is not None and calendar not in specs:
        raise Conflict("Neznámý kalendář.")
    known = repo.known_cats(specs)
    bad = [c for c, _ in add if c not in known] if calendar else [c for c in add if c not in known]

    def fn(r: EventRow):
        ev = repo._to_core(r)
        if calendar is None:
            cats, touched = ed.cats_global(ev, [a if isinstance(a, str) else a[0] for a in add], remove)
            if not cats:
                raise Conflict("Soutěž musí mít aspoň jednu kategorii. Chcete-li ji odstranit, smažte ji.")
            r.cats = list(cats)
            _set_placements(s, r, touched)
        else:
            pl = ed.cats_in_calendar(ev, specs[calendar], [(a, None) if isinstance(a, str) else tuple(a) for a in add], remove)
            _set_placements(s, r, {calendar: pl})
    if bad:
        raise Conflict(f"Neznámá kategorie: {', '.join(bad)}.")
    return _edit(s, user, event_id, fn, "categories", batch_id)


def set_event_level(s: Session, user: str, event_id: int, specs: dict, calendar: str, cats: list, level: str,
                    batch_id: Optional[str] = None) -> EventRow:
    if calendar not in specs or not specs[calendar].has_levels():
        raise Conflict("Tento kalendář nemá sloupce ČSJU a IJF/EJU.")
    if level not in ("domestic", "european"):
        raise Conflict("Neplatná úroveň.")

    def fn(r: EventRow):
        _set_placements(s, r, {calendar: ed.set_level(repo._to_core(r), specs[calendar], cats, level)})
    return _edit(s, user, event_id, fn, "level", batch_id)


def reset_calendar(s: Session, user: str, event_id: int, calendar: str) -> EventRow:
    return _edit(s, user, event_id, lambda r: _set_placements(s, r, {calendar: None}), "reset")


def move_event(s: Session, user: str, event_id: int, new_saturday: dt.date, duplicate: bool = False,
               batch_id: Optional[str] = None) -> EventRow:
    r = _load_event(s, event_id)
    if r is None:
        raise Conflict("Soutěž už neexistuje. Obnovte stránku.")
    if r.date is None:
        raise Conflict("Soutěž bez termínu nejde přesunout. Zadejte jí datum.")
    start, end = ed.moved_dates(repo._to_core(r), new_saturday)
    if duplicate:
        f = {"name": r.name, "date": start, "end_date": end, "status": r.status, "cats": list(r.cats), "kind": r.kind, "season": start.year,
             "tags": list(r.tags or []), "show_date": r.show_date, "note": r.note, "series_id": r.series_id}
        parts = {cal: [Part(cats=None if p.cats is None else tuple(p.cats), style=p.style, level=p.level, tags=None if p.tags is None else tuple(p.tags),
                            name=p.name, visible=p.visible) for p in sorted(r.placements, key=lambda p: p.seq) if p.calendar_key == cal]
                 for cal in {p.calendar_key for p in r.placements}}
        return create_event(s, user, f, parts, action="duplicate", batch_id=batch_id, summary=f"Zkopírována „{r.name}“ na {_fmt(start.isoformat())}")

    def fn(row: EventRow):
        row.date, row.end_date, row.season = start, end, start.year
    return _edit(s, user, event_id, fn, "move", batch_id)


def patch_event(s: Session, user: str, event_id: int, changes: dict, known_cats: set, kinds: set) -> EventRow:
    """Partial update from the side drawer (name, date, end_date, status, kind, tags, show_date, note)."""
    r = _load_event(s, event_id)
    if r is None:
        raise Conflict("Soutěž už neexistuje. Obnovte stránku.")
    cur = {"name": r.name, "date": r.date, "end_date": r.end_date, "status": r.status, "cats": list(r.cats), "kind": r.kind,
           "tags": list(r.tags or []), "show_date": r.show_date, "note": r.note, "season": r.season, "series_id": None}
    for k, v in changes.items():
        if k not in cur or k in ("cats", "series_id"):
            raise Conflict(f"Pole {k} nelze takto měnit.")
        cur[k] = v
    if "status" in changes and changes["status"] == UNSCHEDULED:
        cur["season"] = r.date.year if r.date else r.season
    fields = clean_event_fields(cur, known_cats, kinds)
    return update_event(s, user, event_id, fields, None, action="edit")


def quick_create(s: Session, user: str, specs: dict, *, calendar: str, saturday: dt.date, cats: list, name: str, kind: str,
                 status: str, level: Optional[str]) -> EventRow:
    fields = clean_event_fields({"name": name, "date": saturday, "end_date": None, "status": status, "cats": cats, "kind": kind,
                                 "tags": [], "show_date": False, "note": "", "season": saturday.year, "series_id": None}, repo.known_cats(specs), set(repo.load_kinds(s)))
    r = create_event(s, user, fields, None, summary=f"Přidána soutěž „{fields['name']}“ ({_fmt(saturday.isoformat())})")
    spec = specs.get(calendar)
    if spec is not None and spec.has_levels() and level and (spec.kind_rules.get(kind) or None) is not None and spec.kind_rules[kind].level != level:
        _edit(s, user, r.id, lambda row: _set_placements(s, row, {calendar: ed.set_level(repo._to_core(row), spec, cats, level)}), "level")
    return r


def bulk_edit(s: Session, user: str, specs: dict, ids: list, action: str, *, value: Optional[str] = None, calendar: Optional[str] = None,
              known_cats: set = frozenset(), kinds: set = frozenset()) -> int:
    """One undo step for the whole selection."""
    if not ids:
        raise Conflict("Nic není vybráno.")
    batch = str(uuid.uuid4())
    n = 0
    for eid in ids:
        if action == "add_cat":
            edit_cats(s, user, eid, specs, calendar, [(value, None)] if calendar else [value], [], batch)
        elif action == "remove_cat":
            edit_cats(s, user, eid, specs, calendar, [], [value], batch)
        elif action == "kind":
            r = _load_event(s, eid)
            if r is None:
                continue
            f = {"name": r.name, "date": r.date, "end_date": r.end_date, "status": r.status, "cats": list(r.cats), "kind": value,
                 "tags": list(r.tags or []), "show_date": r.show_date, "note": r.note, "season": r.season}
            update_event(s, user, eid, clean_event_fields(f, set(known_cats), set(kinds)), None, action="kind", batch_id=batch)
        elif action == "confirm":
            r = _load_event(s, eid)
            if r is not None and r.status == TENTATIVE:
                _edit(s, user, eid, lambda row: setattr(row, "status", CONFIRMED), "confirm", batch)
        elif action == "delete":
            r = _load_event(s, eid)
            if r is not None:
                before = event_state(r)
                s.delete(r); s.flush()
                log(s, user, "delete", "event", eid, before, None, f"Smazána soutěž „{before['name']}“ ({_fmt(before['date'])})", batch)
        else:
            raise Conflict("Neznámá hromadná akce.")
        n += 1
    return n


# ------------------------------------------------------------------ editor undo / redo (a stack built on the change log)
# Ctrl+Z works on competitions only: settings are skipped, and a whole import is never undone (or redone) by a keystroke.
def _is_import(s: Session, e: ChangeLog) -> bool:
    return e.batch_id is not None and s.execute(select(ChangeLog.id).where(ChangeLog.batch_id == e.batch_id, ChangeLog.object_type == "import").limit(1)).first() is not None


def _undo_candidate(s: Session) -> Optional[ChangeLog]:
    for e in recent_changes(s, 300):
        if not e.undone and e.action not in ("undo", "redo") and e.object_type not in ("calendar", "kind"):
            return None if _is_import(s, e) else e
    return None


def _redo_candidate(s: Session) -> Optional[ChangeLog]:
    e = s.execute(select(ChangeLog).order_by(ChangeLog.id.desc()).limit(1)).scalar_one_or_none()
    return e if e is not None and e.action == "undo" and not e.undone and e.object_type not in ("calendar", "kind") and not _is_import(s, e) else None


def undo_redo_state(s: Session) -> dict:
    u, r = _undo_candidate(s), _redo_candidate(s)
    return {"can_undo": u is not None, "undo_label": u.summary if u else "", "can_redo": r is not None, "redo_label": (r.summary if r else "")}


def undo_last(s: Session, user: str) -> str:
    e = _undo_candidate(s)
    if e is None:
        raise Conflict("Není co vracet.")
    if e.batch_id:
        undo_batch(s, user, e.batch_id)
    else:
        undo(s, user, e.id)
    return e.summary


def redo_last(s: Session, user: str) -> str:
    e = _redo_candidate(s)
    if e is None:
        raise Conflict("Není co opakovat.")
    if e.batch_id:
        undo_batch(s, user, e.batch_id)
    else:
        undo(s, user, e.id)
    return e.summary
