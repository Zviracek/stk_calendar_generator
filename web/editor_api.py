"""JSON API used by the in-browser grid editor (web/static/editor.js).

Every mutating call: admin only, CSRF token in the X-CSRF-Token header, JSON body with a `view` (calendar, year, options),
and the response contains the re-rendered grid + warnings + undo/redo state, so the browser never has to guess what changed.
"""
from __future__ import annotations

import datetime as dt
import functools
import hmac
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from core.html import render_legend, render_pending, render_table
from core.model import TENTATIVE, UNSCHEDULED, effective_parts
from core.presets import KIND_LABELS
from core.recurrence import RULE_LABELS
from db import ops, repo
from db.models import EventRow, SeriesRow
from . import services as S
from .phase2 import CAT_LAYOUT, STATUS_FORM
from .security import admin_user


def register(app, get_db):
    def err(msg: str, status: int = 409):
        return JSONResponse({"ok": False, "error": msg}, status_code=status)

    def check_csrf(request: Request):
        good, got = request.session.get("csrf", ""), request.headers.get("x-csrf-token", "")
        if not good or not hmac.compare_digest(good, got):
            raise HTTPException(403, "Platnost stránky vypršela. Načtěte ji znovu.")

    async def body(request: Request) -> dict:
        check_csrf(request)
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(400, "Neplatný požadavek.")
        return data if isinstance(data, dict) else {}

    def opts_of(view: dict) -> S.Options:
        return S.Options(tentative=bool(view.get("tentative", True)), corner=view.get("corner") if view.get("corner") in ("off", "auto", "always") else "auto",
                         pending=bool(view.get("pending", True)))

    def payload(db, view: dict) -> dict:
        cal, year = view.get("cal"), int(view.get("year"))
        spec, grid, events = S.build(db, cal, year, opts_of(view))
        if spec is None:
            raise ops.Conflict("Takový kalendář neexistuje.")
        warns = [{"message": w.message, "event_id": w.event_id} for w in grid.warnings if w.severity == "warn"]
        infos = [{"message": w.message, "event_id": w.event_id} for w in grid.warnings if w.severity == "info"]
        return {"grid": render_table(grid, editable=True), "pending": render_pending(grid), "legend": render_legend(grid),
                "warns": warns, "infos": infos, "event_count": S.shown_event_count(grid), **ops.undo_redo_state(db)}

    def known(db):
        specs = repo.load_specs(db)
        return specs, {c for sp in specs.values() for col in sp.columns for c in col.cats} | {"ost"}

    def done(db, view: dict, **extra):
        db.commit()
        return {"ok": True, "view": payload(db, view), **extra}

    def day(v) -> dt.date:
        try:
            return dt.date.fromisoformat(v)
        except (TypeError, ValueError):
            raise ops.Conflict("Neplatné datum.")

    def guard(fn):
        """Turn Conflict / bad input into JSON errors."""
        @functools.wraps(fn)
        async def wrapper(*a, **kw):
            db = kw.get("db")
            try:
                return await fn(*a, **kw)
            except ops.Conflict as e:
                if db is not None:
                    db.rollback()
                return err(str(e))
            except (ValueError, KeyError, TypeError) as e:
                if db is not None:
                    db.rollback()
                return err("Neplatný požadavek.", 400)
        return wrapper

    # ------------------------------------------------------------------ read
    @app.post("/api/view")
    @guard
    async def api_view(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        return {"ok": True, "view": payload(db, b["view"])}

    @app.get("/api/events/{eid:int}")
    async def api_event(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        ev = repo.get_event(db, eid)
        if ev is None:
            return err("Soutěž už neexistuje. Obnovte stránku.", 404)
        row = db.get(EventRow, eid)
        specs = repo.load_specs(db)
        names = repo.calendar_names(db)
        cals = []
        for key, spec in specs.items():
            parts = effective_parts(ev, spec)
            cals.append({"key": key, "name": names[key], "shown": bool(parts), "custom": key in ev.placements, "levelled": spec.has_levels(),
                         "parts": [{"cats": list(p.cats), "level": p.level, "style_label": (spec.style(spec.tentative_key if ev.status == TENTATIVE else p.style).label
                                    if spec.style(spec.tentative_key if ev.status == TENTATIVE else p.style) else ""),
                                    "style_bg": (spec.style(spec.tentative_key if ev.status == TENTATIVE else p.style).bg if spec.style(spec.tentative_key if ev.status == TENTATIVE else p.style) else "#fff")}
                                   for p in parts]})
        ser = db.get(SeriesRow, ev.series_id) if ev.series_id else None
        return {"ok": True, "event": {
            "id": ev.id, "name": ev.name, "date": ev.date.isoformat() if ev.date else "", "end_date": ev.end.isoformat() if ev.end else "",
            "status": ev.status, "kind": ev.kind, "cats": list(ev.cats), "tags": list(ev.tags), "show_date": ev.show_date, "note": ev.note,
            "season": row.season, "series": ({"id": ser.id, "name": ser.name, "rule": RULE_LABELS.get(ser.rule, ser.rule)} if ser else None),
            "calendars": cals},
            "kinds": [{"value": k, "label": v} for k, v in KIND_LABELS.items()],
            "statuses": [{"value": k, "label": v} for k, v in STATUS_FORM],
            "cats_layout": [{"label": l, "cats": c} for l, c in CAT_LAYOUT],
            "tag_options": sorted({t.tag for sp in specs.values() for t in sp.tag_styles} | {"Body", "Open"})}

    # ------------------------------------------------------------------ create / change
    @app.post("/api/events")
    @guard
    async def api_create(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        specs, _ = known(db)
        r = ops.quick_create(db, u["username"], specs, calendar=b["view"]["cal"], saturday=day(b["saturday"]), cats=list(b.get("cats") or []),
                             name=b.get("name") or "", kind=b.get("kind") or "PK", status=b.get("status") or "confirmed", level=b.get("level"))
        return done(db, b["view"], select=[r.id])

    @app.patch("/api/events/{eid:int}")
    @guard
    async def api_patch(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        _, cats = known(db)
        ch = dict(b.get("changes") or {})
        if "date" in ch:
            ch["date"] = day(ch["date"]) if ch["date"] else None
        if "end_date" in ch:
            ch["end_date"] = day(ch["end_date"]) if ch["end_date"] else None
        if "tags" in ch and isinstance(ch["tags"], str):
            ch["tags"] = [t for t in ch["tags"].split(",")]
        ops.patch_event(db, u["username"], eid, ch, cats, set(KIND_LABELS))
        return done(db, b["view"])

    @app.post("/api/events/{eid:int}/move")
    @guard
    async def api_move(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        r = ops.move_event(db, u["username"], eid, day(b["saturday"]), duplicate=bool(b.get("duplicate")))
        return done(db, b["view"], select=[r.id])

    @app.post("/api/events/{eid:int}/cats")
    @guard
    async def api_cats(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        specs, _ = known(db)
        cal = b.get("calendar") or None
        add = [(a["cat"], a.get("level")) if isinstance(a, dict) else a for a in (b.get("add") or [])]
        if cal is None:
            add = [a[0] if isinstance(a, tuple) else a for a in add]
        ops.edit_cats(db, u["username"], eid, specs, cal, add, list(b.get("remove") or []))
        return done(db, b["view"])

    @app.post("/api/events/{eid:int}/level")
    @guard
    async def api_level(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        specs, _ = known(db)
        ops.set_event_level(db, u["username"], eid, specs, b["calendar"], list(b["cats"]), b["level"])
        return done(db, b["view"])

    @app.post("/api/events/{eid:int}/reset")
    @guard
    async def api_reset(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        ops.reset_calendar(db, u["username"], eid, b["calendar"])
        return done(db, b["view"])

    @app.post("/api/events/{eid:int}/duplicate")
    @guard
    async def api_duplicate(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        r = ops.duplicate_event(db, u["username"], eid)
        return done(db, b["view"], select=[r.id])

    @app.post("/api/events/{eid:int}/delete")
    @guard
    async def api_delete(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        ops.delete_event(db, u["username"], eid)
        return done(db, b["view"], select=[])

    @app.post("/api/events/{eid:int}/confirm")
    @guard
    async def api_confirm(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        specs, _ = known(db)
        ops.bulk_edit(db, u["username"], specs, [eid], "confirm")
        return done(db, b["view"])

    @app.post("/api/bulk")
    @guard
    async def api_bulk(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        specs, cats = known(db)
        ids = [int(i) for i in (b.get("ids") or [])]
        n = ops.bulk_edit(db, u["username"], specs, ids, b["action"], value=b.get("value"), calendar=b.get("calendar") or None,
                          known_cats=cats, kinds=set(KIND_LABELS))
        return done(db, b["view"], count=n, select=[] if b["action"] == "delete" else ids)

    @app.post("/api/undo")
    @guard
    async def api_undo(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        what = ops.undo_last(db, u["username"])
        return done(db, b["view"], message=f"Vráceno: {what}")

    @app.post("/api/redo")
    @guard
    async def api_redo(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        b = await body(request)
        what = ops.redo_last(db, u["username"])
        return done(db, b["view"], message="Znovu provedeno.")
