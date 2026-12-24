"""Series pages: list with date rules, merge / split, and the check that puts ungrouped competitions where they belong."""
from __future__ import annotations

import datetime as dt

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core.recurrence import RULE_LABELS, RULES
from db import grouping, ops, repo
from db.models import EventRow, SeriesRow
from . import services as S
from .security import admin_user, current_user, safe_next, verify_csrf


def register(app, render, flash, get_db):
    @app.get("/series", response_class=HTMLResponse)
    def series(request: Request, kind: str = "", q: str = "", inactive: str = "", u=Depends(current_user), db=Depends(get_db)):
        items = repo.list_series(db)
        names = {i["row"].id: i["row"].name for i in items}
        if q:
            items = [i for i in items if q.lower() in i["row"].name.lower()]
        if not inactive:
            items = [i for i in items if i["row"].active]
        kinds = repo.load_kinds(db)
        counts = S.kind_counts([i["row"] for i in items], kinds)
        if kind:
            items = [i for i in items if i["row"].kind == kind]
        groups = [(k, [i for i in items if i["row"].kind == k]) for k in S.kind_counts([i["row"] for i in items], kinds)]
        return render(request, "series.html", {"groups": groups, "counts": counts, "kind": kind, "q": q, "inactive": inactive, "RULE_LABELS": RULE_LABELS,
                                                "RULES": RULES, "names": names, "ungrouped": grouping.ungrouped_count(db)})

    @app.post("/series/{sid:int}")
    async def series_update(request: Request, sid: int, u=Depends(admin_user), db=Depends(get_db)):
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        rule = form.get("rule", "")
        params: dict = {}
        try:
            if rule == "same_as_series":
                params = {"series_id": int(form.get("anchor") or 0), "extra_weeks": int(form.get("extra_weeks") or 0)}
            elif rule == "fixed_date":
                if form.get("fix_month") and form.get("fix_day"):
                    dt.date(2028, int(form["fix_month"]), int(form["fix_day"]))
                    params = {"month": int(form["fix_month"]), "day": int(form["fix_day"])}
            elif rule == "nth_weekday_of_month" and form.get("nth"):
                params = {"n": int(form["nth"])}
            ops.update_series(db, u["username"], sid, rule=rule, params=params, active=form.get("active") == "1", name=form.get("name"), note=form.get("note", ""))
            db.commit()
        except (ValueError, ops.Conflict) as e:
            db.rollback()
            flash(request, str(e) if isinstance(e, ops.Conflict) else "Neplatná hodnota pravidla.", "err")
            return RedirectResponse(safe_next(form.get("next") or "/series"), 303)
        flash(request, "Série je uložená.")
        return RedirectResponse(safe_next(form.get("next") or "/series"), 303)

    async def _change(request: Request, db, u, back: str, work):
        """Run one grouping change: work(form) -> message. Conflicts are shown, nothing is half-done."""
        form = await request.form()
        verify_csrf(request, form.get("csrf", ""))
        try:
            msg = work(form)
            db.commit()
            flash(request, msg)
        except (ops.Conflict, ValueError) as e:
            db.rollback()
            flash(request, str(e) if isinstance(e, ops.Conflict) else "Neplatný požadavek.", "err")
        return RedirectResponse(safe_next(form.get("next") or back), 303)

    @app.post("/series/merge")
    async def series_merge(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            ids = [int(i) for i in form.getlist("sid")]
            if len(ids) < 2:
                raise ops.Conflict("Zaškrtněte aspoň dvě série, které patří k sobě.")
            size = {i: db.query(EventRow).filter_by(series_id=i).count() for i in ids}
            keep = max(ids, key=lambda i: (size[i], -i))
            grouping.regroup(db, u["username"], merges=[(keep, i) for i in ids if i != keep])
            return f"Sloučeno do série „{db.get(SeriesRow, keep).name}“. Na stránce Změny to můžete vrátit."
        return await _change(request, db, u, "/series", work)

    # ---------------------------------------------------------------- one series: split, move, delete
    @app.get("/series/{sid:int}", response_class=HTMLResponse)
    def series_detail(request: Request, sid: int, u=Depends(current_user), db=Depends(get_db)):
        r = db.get(SeriesRow, sid)
        if r is None:
            raise HTTPException(404, "Série neexistuje.")
        evs = db.query(EventRow).filter_by(series_id=sid).order_by(EventRow.season.desc(), EventRow.date).all()
        return render(request, "series_detail.html", {"r": r, "events": evs, "RULE_LABELS": RULE_LABELS,
                                                       "all_series": db.query(SeriesRow).filter(SeriesRow.id != sid).order_by(SeriesRow.name).all()})

    @app.post("/series/{sid:int}/move")
    async def series_move(request: Request, sid: int, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            ids, to = [int(i) for i in form.getlist("eid")], form.get("to", "")
            if not ids:
                raise ops.Conflict("Zaškrtněte soutěže, které do série nepatří.")
            if db.query(EventRow).filter(EventRow.id.in_(ids), EventRow.series_id == sid).count() != len(set(ids)):
                raise ops.Conflict("Soutěže se mezitím přesunuly. Obnovte stránku.")
            if to == "new":
                grouping.regroup(db, u["username"], new_groups=[ids])
                return f"Odděleno {len(ids)} soutěží do nové série."
            grouping.regroup(db, u["username"], assign={i: int(to) if to else None for i in ids})
            return f"Přesunuto {len(ids)} soutěží." if to else f"{len(ids)} soutěží je teď bez série."
        return await _change(request, db, u, f"/series/{sid}", work)

    @app.post("/series/{sid:int}/delete")
    async def series_delete(request: Request, sid: int, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            grouping.delete_empty(db, u["username"], sid)
            return "Prázdná série je smazaná."
        return await _change(request, db, u, "/series", work)

    # ---------------------------------------------------------------- check
    @app.get("/series/check", response_class=HTMLResponse)
    def series_check(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        p = grouping.proposals(db)
        rows = {r.id: r for r in db.query(SeriesRow).order_by(SeriesRow.name)}
        single = [r for r in rows.values() if len(p["members"].get(r.id, [])) == 1 and not any(r.id in m[:2] for m in p["merges"])]
        single.sort(key=lambda r: (r.kind, r.name))
        return render(request, "series_check.html", {"plan": p["plan"], "merges": p["merges"], "members": p["members"], "series": rows, "single": single})

    @app.post("/series/check")
    async def series_check_apply(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        def work(form):
            assign, groups, merges = {}, [], []
            for v in form.getlist("join"):
                eid, sid = v.split(":")
                assign[int(eid)] = int(sid)
            for v in form.getlist("group"):
                groups.append([int(i) for i in v.split(",")])
            for v in form.getlist("merge"):
                keep, drop = v.split(":")
                merges.append((int(keep), int(drop)))
            for k, v in form.items():                                    # decided by hand in the list of the rest
                if k.startswith("to_") and v:
                    if v == "new":
                        groups.append([int(k[3:])])
                    else:
                        assign[int(k[3:])] = int(v)
            ids = list(assign) + [i for g in groups for i in g]
            if db.query(EventRow).filter(EventRow.id.in_(ids), EventRow.series_id.is_(None)).count() != len(set(ids)) or len(set(ids)) != len(ids):
                raise ops.Conflict("Některá soutěž už mezitím sérii má. Zkontrolujte návrhy znovu.")
            if not ids and not merges:
                raise ops.Conflict("Nic není zaškrtnuté.")
            grouping.regroup(db, u["username"], assign=assign, new_groups=groups, merges=merges)
            return (f"Hotovo: {len(assign)} soutěží přiřazeno, {len(groups)} nových sérií, {len(merges)} sloučení. "
                    "Na stránce Změny to můžete vrátit.")
        return await _change(request, db, u, "/series/check", work)
