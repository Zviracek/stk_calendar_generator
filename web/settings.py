"""Nastavení: calendars (columns, legend, tags, notes, what they show) and competition types. Admin only."""
from __future__ import annotations

import datetime as dt

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from core.html import CSS as GRID_CSS, render_legend, render_pending, render_table
from core.model import CalendarSpec
from core.presets import ALL_CATS
from core.spec_edit import SpecError, build_spec
from db import ops, repo, settings as store
from db.models import CalendarRow, EventRow, KindRow
from . import services as S
from .security import admin_user, verify_csrf

RESERVED = {"year", "csrf", "aliases", "convert_dates"}        # field names of the import form, which has one file field per calendar


def spec_to_form(spec: CalendarSpec, short_name: str, accent: str) -> dict:
    """The settings page draws this; `read_form` returns the same shape."""
    return {
        "title": spec.title, "short_name": short_name, "accent": accent.lower(), "column_width": spec.column_width, "corner_date": spec.corner_date,
        "merge_adjacent": spec.merge_adjacent, "legend_per_row": spec.legend_per_row,
        "columns": [{"header": c.header, "subheader": c.subheader, "cats": ", ".join(c.cats), "level": c.level or "", "tint": c.tint or "",
                     "sep": c.sep_before, "join": c.covered} for c in spec.columns],
        "styles": [{"key": s.key, "label": s.label, "bg": s.bg.lower(), "fg": s.fg.lower()} for s in spec.styles],
        "rules": {k: {"style": r.style if r.visible else "", "level": r.level or ""} for k, r in spec.kind_rules.items()},
        "tags": [{"tag": t.tag, "use_color": bool(t.color), "color": (t.color or "#000000").lower(), "bold": t.bold, "cats": ", ".join(t.scope_cats)}
                 for t in spec.tag_styles],
        "notes": [{"text": n.get("text", ""), "color": n.get("color", "#000000").lower()} for n in spec.notes]}


def read_form(form, kinds: dict) -> dict:
    def rows(prefix: str, *names: str, flags: tuple = ()) -> list:
        lists = [form.getlist(f"{prefix}_{n}") for n in names]
        if len({len(x) for x in lists}) > 1:
            raise SpecError("Formulář je neúplný. Načtěte stránku znovu.")
        return [{n: (v == "1" if n in flags else v) for n, v in zip(names, vals)} for vals in zip(*lists)]
    return {
        **{k: form.get(k, "") for k in ("title", "short_name", "accent", "column_width", "corner_date", "legend_per_row")},
        "merge_adjacent": form.get("merge_adjacent") == "1",
        "columns": rows("col", "header", "subheader", "cats", "level", "tint", "sep", "join", flags=("sep", "join")),
        "styles": rows("st", "key", "label", "bg", "fg"),
        "rules": {k: {"style": form.get(f"rule_{k}", ""), "level": form.get(f"level_{k}", "")} for k in kinds},
        "tags": rows("tag", "tag", "use_color", "color", "bold", "cats", flags=("use_color", "bold")),
        "notes": rows("note", "text", "color")}


def register(app, render, flash, get_db):
    def _calendar(db, key: str) -> tuple:
        row, spec = db.get(CalendarRow, key), repo.load_specs(db).get(key)
        if row is None or spec is None:
            raise HTTPException(404, "Takový kalendář neexistuje.")
        return row, spec

    def _preview_year(db) -> int:
        seasons = repo.season_overview(db)
        return next((s["year"] for s in seasons if s["events"] > s["unscheduled"]), dt.date.today().year)

    # ---------------------------------------------------------------- overview
    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        cals = db.query(CalendarRow).order_by(CalendarRow.position).all()
        used = {k: db.query(EventRow).filter_by(kind=k).count() for k in repo.load_kinds(db)}
        return render(request, "settings.html", {"cals": cals, "specs": repo.load_specs(db), "kinds": repo.load_kinds(db), "used": used})

    async def _do(request: Request, db, back: str, work):
        """work(form) -> (message, where to go)"""
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        try:
            msg, to = work(form)
            db.commit()
            flash(request, msg)
            return RedirectResponse(to, 303)
        except (ops.Conflict, SpecError) as e:
            db.rollback()
            flash(request, str(e), "err")
            return RedirectResponse(back, 303)

    # ---------------------------------------------------------------- calendars
    @app.post("/settings/calendars/new")
    async def calendar_new(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            r = store.copy_calendar(db, u["username"], form.get("source", ""), form.get("title", ""), form.get("short_name", ""), RESERVED)
            return f"Kalendář {r.short_name} je vytvořený. Upravte, co má zobrazovat.", f"/settings/calendar/{r.key}"
        return await _do(request, db, "/settings", work)

    def _page(request: Request, db, row: CalendarRow, spec: CalendarSpec, data: dict, error: str = None):
        return render(request, "settings_calendar.html", {
            "row": row, "spec": spec, "f": data, "error": error, "kinds": repo.load_kinds(db), "ALL_CATS": ALL_CATS, "year": _preview_year(db),
            "used_styles": store.used_styles(db, row.key), "accent": row.accent, "grid_css": GRID_CSS}, 400 if error else 200)

    @app.get("/settings/calendar/{key}", response_class=HTMLResponse)
    def calendar_edit(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        row, spec = _calendar(db, key)
        return _page(request, db, row, spec, spec_to_form(spec, row.short_name, row.accent))

    async def _submitted(request: Request, db, key: str) -> tuple:
        """-> (row, stored spec, form data, new spec or None, error or None)"""
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        row, spec = _calendar(db, key)
        kinds = {k: r.label for k, r in repo.load_kinds(db).items()}
        data = spec_to_form(spec, row.short_name, row.accent)
        try:
            data = read_form(form, kinds)
            return row, spec, data, build_spec(spec, data, kinds), None
        except SpecError as e:
            return row, spec, data, None, str(e)

    @app.post("/settings/calendar/{key}")
    async def calendar_save(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        row, spec, data, new, error = await _submitted(request, db, key)
        if new is not None:
            try:
                store.save_calendar(db, u["username"], key, new, data["short_name"], data["accent"])
                db.commit()
            except (ops.Conflict, SpecError) as e:
                db.rollback()
                error = str(e)
        if error:
            return _page(request, db, *_calendar(db, key), data, error)
        flash(request, "Nastavení je uložené a platí pro všechny sezóny. Na stránce Změny ho můžete vrátit.")
        return RedirectResponse(f"/settings/calendar/{key}", 303)

    @app.post("/settings/calendar/{key}/preview")
    async def calendar_preview(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        row, _, _, new, error = await _submitted(request, db, key)
        if error:
            return JSONResponse({"ok": False, "error": error})
        year = _preview_year(db)
        _, grid, _ = S.build(db, key, year, S.Options(corner=new.corner_date), spec=new)
        warns = [w.message for w in grid.warnings if w.severity == "warn"]
        lost = [w.message for w in grid.warnings if w.code == "no_column"]
        return JSONResponse({"ok": True, "html": render_table(grid) + render_pending(grid) + render_legend(grid), "year": year,
                             "events": S.shown_event_count(grid), "warns": warns + lost})

    @app.post("/settings/calendar/{key}/preview.pdf")
    async def calendar_preview_pdf(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        row, _, _, new, error = await _submitted(request, db, key)
        if error:
            raise HTTPException(400, error)
        _, grid, _ = S.build(db, key, _preview_year(db), S.Options(corner=new.corner_date), spec=new)
        return Response(S.pdf_bytes(grid, "náhled", S.today_cz()), media_type="application/pdf",
                        headers={"Content-Disposition": S.content_disposition(f"nahled_{key}.pdf", inline=True)})

    @app.post("/settings/calendar/{key}/reset")
    async def calendar_reset(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            store.reset_calendar(db, u["username"], key)
            return "Kalendář má zase výchozí nastavení.", f"/settings/calendar/{key}"
        return await _do(request, db, f"/settings/calendar/{key}", work)

    @app.post("/settings/calendar/{key}/delete")
    async def calendar_delete(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            store.delete_calendar(db, u["username"], key)
            return "Kalendář je smazaný. Na stránce Změny ho můžete vrátit.", "/settings"
        return await _do(request, db, f"/settings/calendar/{key}", work)

    # ---------------------------------------------------------------- competition types
    def _kind_page(request: Request, db, r, values: dict, error: str = None):
        cals = db.query(CalendarRow).order_by(CalendarRow.position).all()
        return render(request, "settings_kind.html", {"r": r, "v": values, "cals": cals, "specs": repo.load_specs(db), "error": error,
                                                       "used": db.query(EventRow).filter_by(kind=r.key).count() if r else 0}, 400 if error else 200)

    def _kind_values(db, r) -> dict:
        rules = {c: sp.kind_rules.get(r.key) if r else None for c, sp in repo.load_specs(db).items()}
        return {"label": r.label if r else "", "color": r.color.lower() if r else "#8e7cc3",
                "rules": {c: {"style": x.style if x and x.visible else "", "level": (x.level if x else "") or ""} for c, x in rules.items()}}

    @app.get("/settings/kind/{key}", response_class=HTMLResponse)
    def kind_edit(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        r = db.get(KindRow, key)
        if r is None and key != "new":
            raise HTTPException(404, "Druh soutěže neexistuje.")
        return _kind_page(request, db, r, _kind_values(db, r))

    @app.post("/settings/kind/{key}")
    async def kind_save(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        values = {"label": form.get("label", ""), "color": form.get("color", ""),
                  "rules": {c: {"style": form.get(f"style_{c}", ""), "level": form.get(f"level_{c}", "")} for c in repo.calendar_names(db)}}
        try:
            r = store.save_kind(db, u["username"], None if key == "new" else key, values["label"], values["color"], values["rules"])
            db.commit()
        except (ops.Conflict, SpecError) as e:
            db.rollback()
            return _kind_page(request, db, None if key == "new" else db.get(KindRow, key), values, str(e))
        flash(request, f"Druh „{r.label}“ je uložený.")
        return RedirectResponse("/settings#druhy", 303)

    @app.post("/settings/kind/{key}/delete")
    async def kind_delete(request: Request, key: str, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            store.delete_kind(db, u["username"], key)
            return "Druh soutěže je smazaný.", "/settings#druhy"
        return await _do(request, db, f"/settings/kind/{key}", work)
