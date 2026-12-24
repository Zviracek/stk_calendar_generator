"""Phase 2 routes: event form, planning inbox (to schedule / to confirm), rollover wizard, change log."""
from __future__ import annotations

import datetime as dt
from typing import Optional
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core import pdf as P
from core.layout import build_grid
from core.model import CONFIRMED, STATUSES, TENTATIVE, UNSCHEDULED, Event, Part
from core.presets import CAT_LAYOUT
from core.recurrence import RULE_LABELS
from core.rollover import Pick, build_new_events
from db import ops, repo
from db.models import ChangeLog, EventRow, SeriesRow
from . import services as S
from .security import admin_user, current_user, verify_csrf

STATUS_FORM = [(CONFIRMED, "potvrzeno"), (TENTATIVE, "nepotvrzeno (šedě)"), (UNSCHEDULED, "bez termínu"), ("cancelled", "zrušeno")]


def _date(v: str) -> Optional[dt.date]:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        raise ops.Conflict(f"Neplatné datum: {v}")


def register(app, render, flash, get_db):
    # ---------------------------------------------------------------- event form
    def placement_choice(ev: Optional[Event], key: str) -> str:
        parts = (ev.placements.get(key) if ev else None)
        if not parts:
            return "default"
        if len(parts) == 1:
            p = parts[0]
            if not p.visible:
                return "hide"
            if p.cats is None and p.tags is None and p.name is None and p.style:
                return f"style:{p.style}"
        return "keep"

    def form_ctx(db, ev: Optional[Event], values: dict = None, error: str = None, year: int = None) -> dict:
        specs = repo.load_specs(db)
        series = [{"id": r.id, "name": r.name, "kind": r.kind} for r in db.query(SeriesRow).order_by(SeriesRow.name)]
        choices = {k: placement_choice(ev, k) for k in specs}
        levels = {k: next((p.level for p in (ev.placements.get(k) or []) if p.level), "domestic") if ev else "domestic" for k in specs}
        return {"ev": ev, "specs": specs, "cats_layout": CAT_LAYOUT, "kinds": {k: r.label for k, r in repo.load_kinds(db).items()}, "statuses": STATUS_FORM, "series": series,
                "choices": choices, "levels": levels, "values": values, "error": error, "year": year or (ev.date.year if ev and ev.date else dt.date.today().year),
                "cals": repo.calendar_names(db), "tag_options": sorted({t.tag for sp in specs.values() for t in sp.tag_styles} | {"Body", "Open"})}

    def read_form(db, form, specs) -> tuple:
        raw = {"name": form.get("name"), "date": _date(form.get("date")), "end_date": _date(form.get("end_date")), "status": form.get("status"),
               "cats": form.getlist("cats"), "kind": form.get("kind"), "tags": [t for t in (form.get("tags") or "").split(",")],
               "show_date": bool(form.get("show_date")), "note": form.get("note"), "season": form.get("season"),
               "series_id": "new" if form.get("series_id") == "new" else int(form.get("series_id") or 0)}
        fields = ops.clean_event_fields(raw, repo.known_cats(specs), set(repo.load_kinds(db)))
        placements = {}
        for key, spec in specs.items():
            choice = form.get(f"cal_{key}") or "default"
            if choice == "keep":
                continue
            if choice == "default":
                placements[key] = None
            elif choice == "hide":
                placements[key] = [Part(visible=False)]
            elif choice.startswith("style:") and spec.style(choice[6:]):
                level = form.get(f"level_{key}") if spec.has_levels() else None
                placements[key] = [Part(style=choice[6:], level=level if level in ("domestic", "european") else ("domestic" if spec.has_levels() else None))]
            else:
                raise ops.Conflict("Neplatná volba zobrazení v kalendáři.")
        return fields, placements

    @app.get("/events/new", response_class=HTMLResponse)
    def event_new(request: Request, year: Optional[int] = None, date: str = "", u=Depends(admin_user), db=Depends(get_db)):
        vals = {"name": "", "date": date, "end_date": "", "status": CONFIRMED, "cats": [], "kind": "PK", "tags": "", "show_date": False,
                "note": "", "season": year or dt.date.today().year, "series_id": ""}
        return render(request, "event_form.html", dict(form_ctx(db, None, vals, year=year), mode="new"))

    @app.post("/events/new")
    async def event_create(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        specs = repo.load_specs(db)
        try:
            fields, placements = read_form(db, form, specs)
            r = ops.create_event(db, u["username"], fields, placements)
            db.commit()
        except ops.Conflict as e:
            db.rollback()
            return render(request, "event_form.html", dict(form_ctx(db, None, _echo(form), str(e)), mode="new"), 400)
        flash(request, f"Soutěž „{r.name}“ je vytvořená.")
        return RedirectResponse(f"/events/{r.id}", 303)

    def _echo(form) -> dict:
        return {"name": form.get("name", ""), "date": form.get("date", ""), "end_date": form.get("end_date", ""), "status": form.get("status", CONFIRMED),
                "cats": form.getlist("cats"), "kind": form.get("kind", "PK"), "tags": form.get("tags", ""), "show_date": bool(form.get("show_date")),
                "note": form.get("note", ""), "season": form.get("season", ""), "series_id": form.get("series_id", "")}

    @app.get("/events/{eid:int}/edit", response_class=HTMLResponse)
    def event_edit(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        ev = repo.get_event(db, eid)
        if ev is None:
            raise HTTPException(404, "Soutěž neexistuje.")
        vals = {"name": ev.name, "date": ev.date.isoformat() if ev.date else "", "end_date": ev.end.isoformat() if ev.end else "", "status": ev.status,
                "cats": list(ev.cats), "kind": ev.kind, "tags": ", ".join(ev.tags), "show_date": ev.show_date, "note": ev.note,
                "season": (ev.date.year if ev.date else _season_of(db, eid)), "series_id": ev.series_id or ""}
        return render(request, "event_form.html", dict(form_ctx(db, ev, vals), mode="edit"))

    def _season_of(db, eid):
        return db.get(EventRow, eid).season

    @app.post("/events/{eid:int}/edit")
    async def event_update(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        ev = repo.get_event(db, eid)
        if ev is None:
            raise HTTPException(404, "Soutěž neexistuje.")
        specs = repo.load_specs(db)
        try:
            fields, placements = read_form(db, form, specs)
            ops.update_event(db, u["username"], eid, fields, placements)
            db.commit()
        except ops.Conflict as e:
            db.rollback()
            return render(request, "event_form.html", dict(form_ctx(db, ev, _echo(form), str(e)), mode="edit"), 400)
        flash(request, "Změny jsou uložené.")
        return RedirectResponse(f"/events/{eid}", 303)

    @app.post("/events/{eid:int}/duplicate")
    async def event_duplicate(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        try:
            r = ops.duplicate_event(db, u["username"], eid)
            db.commit()
        except ops.Conflict as e:
            raise HTTPException(404, str(e))
        flash(request, "Soutěž je zkopírovaná. Upravte její termín.")
        return RedirectResponse(f"/events/{r.id}/edit", 303)

    @app.post("/events/{eid:int}/delete")
    async def event_delete(request: Request, eid: int, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        ev = repo.get_event(db, eid)
        year = (ev.date.year if ev and ev.date else dt.date.today().year)
        ops.delete_event(db, u["username"], eid)
        db.commit()
        flash(request, "Soutěž je smazaná. Na stránce Změny ji můžete vrátit.")
        return RedirectResponse(f"/events?year={year}", 303)

    # ---------------------------------------------------------------- planning inbox
    def _last_year_dates(db, events) -> dict:
        ids = {e.carried_from_id for e in events if e.carried_from_id}
        if not ids:
            return {}
        return {r.id: r.date for r in db.query(EventRow).filter(EventRow.id.in_(ids)) if r.date}

    @app.get("/plan", response_class=HTMLResponse)
    def plan(request: Request, year: Optional[int] = None, kind: str = "", u=Depends(current_user), db=Depends(get_db)):
        seasons = repo.season_overview(db)
        if year is None:
            year = next((s["year"] for s in seasons if s["unscheduled"] or s["tentative"]), seasons[0]["year"] if seasons else dt.date.today().year)
        kinds = repo.load_kinds(db)
        evs = [e for e in repo.load_events(db, year) if e.status in (UNSCHEDULED, TENTATIVE)]
        counts = S.kind_counts(evs, kinds)
        if kind:
            evs = [e for e in evs if e.kind == kind]
        by_kind = lambda es: [(k, [e for e in es if e.kind == k]) for k in S.kind_counts(es, kinds)]
        unsched = [e for e in evs if e.status == UNSCHEDULED]
        tent = [e for e in evs if e.status == TENTATIVE]
        last = _last_year_dates(db, unsched + tent)
        return render(request, "plan.html", {"year": year, "years": [s["year"] for s in seasons] or [year], "unsched": by_kind(unsched), "tent": by_kind(tent),
                                              "n_unsched": len(unsched), "n_tent": len(tent), "counts": counts, "kind": kind,
                                              "last": last, "cals": repo.calendar_names(db), "season_row": next((s for s in seasons if s["year"] == year), None)})

    @app.post("/plan/schedule")
    async def plan_schedule(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        year = int(form.get("year") or dt.date.today().year)
        ups, bad = [], []
        for eid in form.getlist("ids"):
            try:
                dte = _date(form.get(f"date_{eid}"))
            except ops.Conflict as e:
                bad.append(str(e)); continue
            if dte is None:
                continue
            if dte.year != year:
                bad.append(f"Termín {dte.strftime('%d.%m.%Y')} není v roce {year}."); continue
            ups.append((int(eid), dte, form.get(f"status_{eid}") if form.get(f"status_{eid}") in (CONFIRMED, TENTATIVE) else CONFIRMED))
        n = ops.set_dates_bulk(db, u["username"], ups, "schedule") if ups else 0
        db.commit()
        flash(request, (f"Termíny uloženy ({n})." if n else "Nebyl zadán žádný termín.") + (" " + " ".join(bad) if bad else ""), "warn" if bad or not n else "ok")
        return RedirectResponse(_plan_url(year, form), 303)

    def _plan_url(year: int, form) -> str:
        kind = form.get("kind") or ""
        return f"/plan?year={year}" + (f"&kind={quote(kind)}" if kind else "")

    @app.post("/plan/confirm")
    async def plan_confirm(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        year = int(form.get("year") or dt.date.today().year)
        action = form.get("action")
        ups, bad = [], []
        picked = set(form.getlist("confirm"))
        for eid in form.getlist("ids"):
            orig, new = form.get(f"orig_{eid}", ""), form.get(f"date_{eid}", "")
            try:
                dte = _date(new) if new != orig else None
            except ops.Conflict as e:
                bad.append(str(e)); continue
            if dte is not None and dte.year != year:
                bad.append(f"Termín {dte.strftime('%d.%m.%Y')} není v roce {year}."); continue
            st = CONFIRMED if (action == "confirm" and eid in picked) else None
            if dte is not None or st:
                ups.append((int(eid), dte, st))
        n = ops.set_dates_bulk(db, u["username"], ups, "confirm" if action == "confirm" else "reschedule") if ups else 0
        db.commit()
        flash(request, (f"Hotovo ({n})." if n else "Nic se nezměnilo.") + (" " + " ".join(bad) if bad else ""), "warn" if bad or not n else "ok")
        return RedirectResponse(_plan_url(year, form), 303)

    # ---------------------------------------------------------------- rollover wizard
    @app.get("/rollover", response_class=HTMLResponse)
    def rollover(request: Request, src: Optional[int] = None, dst: Optional[int] = None, u=Depends(admin_user), db=Depends(get_db)):
        seasons = [s["year"] for s in repo.season_overview(db)]
        if not seasons:
            raise HTTPException(400, "Nejdřív naimportujte nějakou sezónu.")
        src = src or seasons[0]
        dst = dst or src + 1
        if dst == src:
            raise HTTPException(400, "Zdrojová a cílová sezóna musí být různé.")
        info = ops.rollover_rows(db, src, dst)
        groups: dict = {}
        for r in info["rows"]:
            groups.setdefault(r.source.kind, []).append(r)
        order = list(repo.load_kinds(db))
        groups = {k: groups[k] for k in sorted(groups, key=lambda k: order.index(k) if k in order else 99)}
        return render(request, "rollover.html", {"src": src, "dst": dst, "seasons": sorted(set(seasons) | {dst}, reverse=True), "groups": groups,
                                                  "info": info, "RULE_LABELS": RULE_LABELS, "total_rows": len(info["rows"]),
                                                  "series_names": {sid: s.name for sid, s in info["series"].items()}})

    def _picks_from_form(form) -> list:
        """A competition that does not take place (this season, or any more) counts even when its row is not ticked."""
        picks = [Pick(int(k[7:]), retire=v == "1", skip=v == "skip") for k, v in form.items() if k.startswith("retire_") and k[7:].isdigit() and v in ("1", "skip")]
        off = {p.source_id for p in picks}
        return picks + [Pick(int(sid), _date(form.get(f"date_{sid}"))) for sid in form.getlist("pick") if int(sid) not in off]

    @app.post("/rollover/check")
    async def rollover_check(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        src, dst = int(form["src"]), int(form["dst"])
        try:
            picks = _picks_from_form(form)
            status = form.get("dated_status") if form.get("dated_status") in (TENTATIVE, CONFIRMED) else TENTATIVE
            info = ops.rollover_rows(db, src, dst)
            errors = build_new_events(info["by_id"], picks, dst, status).errors
            if errors:
                raise ops.Conflict(" ".join(errors))
            if not picks:
                raise ops.Conflict("Nic nevybráno. Zaškrtněte soutěže, které chcete převzít.")
        except ops.Conflict as e:
            flash(request, str(e), "err")
            return RedirectResponse(f"/rollover?src={src}&dst={dst}", 303)
        payload = {"kind": "rollover", "src": src, "dst": dst, "status": status,
                   "picks": [{"id": p.source_id, "date": p.date.isoformat() if p.date else None, "retire": p.retire, "skip": p.skip} for p in picks]}
        did = repo.create_draft(db, payload, u["username"])
        db.commit()
        return RedirectResponse(f"/rollover/draft/{did}", 303)

    def _draft_picks(payload) -> list:
        return [Pick(p["id"], dt.date.fromisoformat(p["date"]) if p["date"] else None, p["retire"], p.get("skip", False)) for p in payload["picks"]]

    @app.get("/rollover/draft/{did}", response_class=HTMLResponse)
    def rollover_draft(request: Request, did: str, u=Depends(admin_user), db=Depends(get_db)):
        d = repo.get_draft(db, did)
        if d is None or d.payload.get("kind") != "rollover":
            raise HTTPException(404, "Tento náhled už neexistuje. Začněte znovu.")
        pl = d.payload
        info = ops.rollover_rows(db, pl["src"], pl["dst"])
        out = build_new_events(info["by_id"], _draft_picks(pl), pl["dst"], pl["status"])
        if out.errors:
            raise HTTPException(409, " ".join(out.errors))
        new = out.new
        # what the calendars would look like: existing target events + the new ones (nothing is written)
        specs = repo.load_specs(db)
        tmp = [Event(id=-(i + 1), name=n.name, date=n.date, end=n.end, cats=n.cats, kind=n.kind, tags=n.tags, status=n.status, order=n.order,
                     order_by_cal=n.order_by_cal, placements=n.placements, show_date=n.show_date, series_id=n.series_id) for i, n in enumerate(new)]
        existing = info["target"]
        summary = []
        for k, sp in specs.items():
            g = build_grid(sp, existing + tmp, pl["dst"], measure=P.measure)
            summary.append({"name": sp.title, "events": S.shown_event_count(g), "warn": len([w for w in g.warnings if w.severity == "warn"]), "pending": len(g.pending)})
        clash = []
        have = {(e.name.lower(), e.date) for e in existing if e.date}
        for n in new:
            if n.date and (n.name.lower(), n.date) in have:
                clash.append(n.name)
        rows = [{"n": n, "src": info["by_id"][n.source_id].source} for n in new]
        name_of = lambda i: info["by_id"][i].source.name
        return render(request, "rollover_draft.html", {"did": did, "pl": pl, "rows": rows, "summary": summary, "clash": clash, "retired": [name_of(i) for i in out.retire], "skipped": [name_of(i) for i in out.skip],
                                                        "dated": len([n for n in new if n.date]), "unsched": len([n for n in new if not n.date]),
                                                        "cals": repo.calendar_names(db)})

    @app.post("/rollover/draft/{did}/commit")
    async def rollover_commit(request: Request, did: str, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        d = repo.get_draft(db, did)
        if d is None or d.payload.get("kind") != "rollover":
            raise HTTPException(404, "Tento náhled už neexistuje. Začněte znovu.")
        pl = d.payload
        try:
            res = ops.commit_rollover(db, u["username"], pl["src"], pl["dst"], _draft_picks(pl), pl["status"])
        except ops.Conflict as e:
            db.rollback()
            flash(request, str(e), "err")
            return RedirectResponse(f"/rollover?src={pl['src']}&dst={pl['dst']}", 303)
        db.delete(d)
        db.commit()
        flash(request, f"Převzato {res['created']} soutěží do roku {pl['dst']}: {res['dated']} s termínem, {res['unscheduled']} bez termínu"
                       + (f", {res['retired']} sérií ukončeno" if res["retired"] else "") + (f", {res['skipped']} letos vynecháno" if res["skipped"] else "") + ".")
        return RedirectResponse(f"/plan?year={pl['dst']}", 303)

    # ---------------------------------------------------------------- change log
    @app.get("/changes", response_class=HTMLResponse)
    def changes(request: Request, u=Depends(current_user), db=Depends(get_db)):
        rows, newest_in_batch = [], {}
        imported = {b for b, in db.query(ChangeLog.batch_id).filter(ChangeLog.object_type == "import")}
        for r in ops.recent_changes(db, 1000):
            if r.batch_id in imported and r.object_type != "import":
                continue                                       # an import is one line, not one per competition
            rows.append(r)
            if r.batch_id and not r.undone:
                newest_in_batch.setdefault(r.batch_id, r.id)
            if len(rows) == 150:
                break
        counts = ops.batch_sizes(db, newest_in_batch)
        return render(request, "changes.html", {"rows": rows, "newest": newest_in_batch, "counts": counts, "imported": imported})

    @app.post("/changes/{lid}/undo")
    async def change_undo(request: Request, lid: int, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        try:
            if form.get("batch"):
                n = ops.undo_batch(db, u["username"], form["batch"])
                flash(request, f"Vráceno {n} změn.")
            else:
                ops.undo(db, u["username"], lid)
                flash(request, "Změna je vrácená.")
            db.commit()
        except ops.Conflict as e:
            db.rollback()
            flash(request, str(e), "err")
        return RedirectResponse("/changes", 303)
