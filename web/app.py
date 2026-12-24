"""Judo calendar web app (server-rendered, no JS framework). `uvicorn web.app:app`."""
from __future__ import annotations

import datetime as dt
import io
import json
import os
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from core import importer
from core.html import CSS as GRID_CSS, render_legend, render_pending, render_table
from core.importer import import_season, report_markdown
from core.model import TENTATIVE, effective_parts
from core.editing import default_kind
from core.presets import KIND_LABELS
from db import repo
from db.auth import verify_password
from core.recurrence import RULE_LABELS
from db.models import CalendarRow, EventRow, ImportRow, SeriesRow, VersionRow
from db.session import new_session
from . import services as S
from .config import ROOT, Settings
from .security import LoginRequired, Throttle, admin_user, csrf_token, current_user, safe_next, verify_csrf

CS_MONTHS = ["", "ledna", "února", "března", "dubna", "května", "června", "července", "srpna", "září", "října", "listopadu", "prosince"]
CS_WD = ["po", "út", "st", "čt", "pá", "so", "ne"]
STATUS_LABEL = {"confirmed": "potvrzeno", "tentative": "nepotvrzeno", "cancelled": "zrušeno"}
MAX_UPLOAD = 1_000_000


def cz_date(d: dt.date, weekday: bool = False) -> str:
    return (f"{CS_WD[d.weekday()]} " if weekday else "") + f"{d.day}. {d.month}. {d.year}"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    st = settings or Settings()
    if not st.secret_key or st.secret_key.startswith("change-me"):
        raise RuntimeError("SECRET_KEY is not set (or still the example value). Generate one: python -c \"import secrets;print(secrets.token_hex(32))\"")
    app = FastAPI(title="Kalendář soutěží", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = st
    app.state.throttle = Throttle()
    app.add_middleware(SessionMiddleware, secret_key=st.secret_key, session_cookie="judo_session", https_only=st.https_only,
                       same_site="lax", max_age=st.session_days * 86400)
    app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")
    templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))
    env = templates.env
    env.globals.update(csrf=csrf_token, version=st.version, kind_label=lambda k: KIND_LABELS.get(k, k),
                       status_label=lambda s: STATUS_LABEL.get(s, s))
    env.filters["cz"] = cz_date
    env.filters["czwd"] = lambda d: cz_date(d, True)
    env.filters["iso"] = lambda d: d.isoformat() if d else ""
    env.filters["dt"] = lambda v: v.astimezone().strftime("%d.%m.%Y %H:%M") if v else ""

    def render(request: Request, name: str, ctx: dict = None, status: int = 200) -> HTMLResponse:
        ctx = dict(ctx or {})
        ctx.setdefault("user", request.session.get("username"))
        ctx.setdefault("is_admin", bool(request.session.get("is_admin")))
        ctx["flash"] = request.session.pop("flash", None)
        ctx["path"] = request.url.path
        return templates.TemplateResponse(request, name, ctx, status_code=status)

    def flash(request: Request, msg: str, level: str = "ok"):
        request.session["flash"] = {"msg": msg, "level": level}

    def get_db():
        db = new_session()
        try:
            yield db
        finally:
            db.close()

    # ---------------------------------------------------------------- middleware / errors
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                "font-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'")
        return resp

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"ok": False, "error": "Přihlášení vypršelo. Načtěte stránku znovu."}, status_code=401)
        return RedirectResponse(f"/login?next={exc.next_url}", status_code=303)

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/healthz"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        if request.url.path.startswith("/api/"):
            return JSONResponse({"ok": False, "error": str(exc.detail)}, status_code=exc.status_code)
        return render(request, "error.html", {"code": exc.status_code, "message": exc.detail}, exc.status_code)

    # ---------------------------------------------------------------- health + auth
    @app.get("/healthz")
    def healthz():
        try:
            db = new_session()
            try:
                db.execute(text("select 1"))
            finally:
                db.close()
        except Exception:
            return JSONResponse({"status": "db-unavailable"}, status_code=503)
        return {"status": "ok", "version": st.version}

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = "/"):
        if request.session.get("uid"):
            return RedirectResponse(safe_next(next), 303)
        return render(request, "login.html", {"next": safe_next(next), "error": None})

    @app.post("/login")
    def login(request: Request, username: str = Form(""), password: str = Form(""), next: str = Form("/"),
              csrf: str = Form(""), db=Depends(get_db)):
        verify_csrf(request, csrf)
        key = (request.client.host if request.client else "?", username.strip().lower())
        if app.state.throttle.blocked(key):
            return render(request, "login.html", {"next": safe_next(next), "error": "Příliš mnoho pokusů. Zkuste to za několik minut."}, 429)
        user = repo.get_user(db, username.strip())
        if user is None or not verify_password(password, user.password_hash):
            app.state.throttle.fail(key)
            return render(request, "login.html", {"next": safe_next(next), "error": "Uživatelské jméno nebo heslo nesedí."}, 401)
        app.state.throttle.clear(key)
        request.session.clear()
        request.session.update({"uid": user.id, "username": user.username, "is_admin": user.is_admin})
        csrf_token(request)
        return RedirectResponse(safe_next(next), 303)

    @app.post("/logout")
    def logout(request: Request, csrf: str = Form("")):
        verify_csrf(request, csrf)
        request.session.clear()
        return RedirectResponse("/login", 303)

    # ---------------------------------------------------------------- home
    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, u=Depends(current_user), db=Depends(get_db)):
        return render(request, "home.html", {
            "seasons": repo.season_overview(db), "cals": repo.calendar_names(db),
            "versions": repo.list_versions(db)[:5], "imports": db.query(ImportRow).order_by(ImportRow.created_at.desc()).limit(3).all()})

    # ---------------------------------------------------------------- calendar view
    def _years(db) -> list:
        return [s["year"] for s in repo.season_overview(db)]

    @app.get("/c/{cal}/{year}", response_class=HTMLResponse)
    def calendar_view(request: Request, cal: str, year: int, u=Depends(current_user), db=Depends(get_db)):
        opts = S.Options.from_query(request.query_params)
        spec, grid, events = S.build(db, cal, year, opts)
        if spec is None:
            raise HTTPException(404, "Takový kalendář neexistuje.")
        warns = [w for w in grid.warnings if w.severity == "warn"]
        infos = [w for w in grid.warnings if w.severity == "info"]
        return render(request, "calendar.html", {
            "cal": cal, "year": year, "cals": repo.calendar_names(db), "years": sorted(set(_years(db)) | {year}, reverse=True),
            "spec": spec, "grid_css": GRID_CSS, "table": render_table(grid, editable=bool(request.session.get("is_admin"))), "pending": render_pending(grid), "legend": render_legend(grid), "warns": warns, "infos": infos,
            "notes": spec.notes, "opts": opts, "event_count": S.shown_event_count(grid), "has_events": bool(events), "pending_names": S.pending_names(events, spec),
            "editor_view": json.dumps({"cal": cal, "year": year, **opts.dict()}), "editor_kinds": json.dumps(KIND_LABELS, ensure_ascii=False),
            "editor_defkind": json.dumps({"": default_kind(cal, None), "domestic": default_kind(cal, "domestic"), "european": default_kind(cal, "european")}),
            "versions": repo.list_versions(db, cal, year), "today": S.today_cz(), "base_url": st.base_url or str(request.base_url).rstrip("/")})

    @app.get("/c/{cal}/{year}/pdf")
    def calendar_pdf(request: Request, cal: str, year: int, version: str = "", date: str = "", u=Depends(current_user), db=Depends(get_db)):
        opts = S.Options.from_query(request.query_params)
        spec, grid, _ = S.build(db, cal, year, opts)
        if spec is None:
            raise HTTPException(404, "Takový kalendář neexistuje.")
        version, date = (version or "v1").strip()[:60], (date or S.today_cz()).strip()[:20]
        short = repo.calendar_names(db).get(cal, cal).replace(" ", "_")
        return Response(S.pdf_bytes(grid, version, date), media_type="application/pdf",
                        headers={"Content-Disposition": S.content_disposition(f"Kalendář_{short}_{year}_{version}.pdf")})

    @app.get("/c/{cal}/{year}/legacy.yaml")
    def calendar_legacy_yaml(cal: str, year: int, u=Depends(current_user), db=Depends(get_db)):
        """Fallback: this calendar as a legacy YAML file for the old Tk generator."""
        from core.legacy_export import export_legacy_yaml
        specs = repo.load_specs(db)
        if cal not in specs:
            raise HTTPException(404, "Takový kalendář neexistuje.")
        body = export_legacy_yaml(specs[cal], repo.load_events(db, year), year)
        return Response(body, media_type="text/yaml; charset=utf-8",
                        headers={"Content-Disposition": S.content_disposition(f"competitions_{cal}_{year}.yaml")})

    @app.post("/c/{cal}/{year}/versions")
    def create_version(request: Request, cal: str, year: int, label: str = Form(""), date_str: str = Form(""),
                       tentative: str = Form("1"), corner: str = Form("auto"), pending: str = Form("1"), csrf: str = Form(""),
                       u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        opts = S.Options(tentative=tentative != "0", corner=corner if corner in ("off", "auto", "always") else "auto", pending=pending != "0")
        spec, grid, _ = S.build(db, cal, year, opts)
        if spec is None:
            raise HTTPException(404, "Takový kalendář neexistuje.")
        label, date_str = (label.strip() or "v1")[:60], (date_str.strip() or S.today_cz())[:20]
        db.add(VersionRow(calendar_key=cal, year=year, label=label, date_str=date_str, options=opts.dict(), created_by=u["username"],
                          pdf=S.pdf_bytes(grid, label, date_str), html=S.html_page(grid, label, date_str),
                          event_count=S.shown_event_count(grid), warning_count=len([w for w in grid.warnings if w.severity == "warn"])))
        db.commit()
        flash(request, f"Verze {label} je uložena.")
        return RedirectResponse(f"/c/{cal}/{year}?{opts.qs()}#verze", 303)

    # ---------------------------------------------------------------- versions + sharing
    @app.get("/versions", response_class=HTMLResponse)
    def versions(request: Request, u=Depends(current_user), db=Depends(get_db)):
        return render(request, "versions.html", {"versions": repo.list_versions(db), "cals": repo.calendar_names(db),
                                                 "base_url": st.base_url or str(request.base_url).rstrip("/")})

    @app.get("/versions/{vid}.pdf")
    def version_pdf(vid: int, u=Depends(current_user), db=Depends(get_db)):
        v = db.get(VersionRow, vid)
        if v is None:
            raise HTTPException(404, "Verze neexistuje.")
        short = repo.calendar_names(db).get(v.calendar_key, v.calendar_key).replace(" ", "_")
        return Response(v.pdf, media_type="application/pdf",
                        headers={"Content-Disposition": S.content_disposition(f"Kalendář_{short}_{v.year}_{v.label}.pdf")})

    def _back(request: Request, default="/versions") -> str:
        return safe_next(request.headers.get("referer", "").replace(str(request.base_url).rstrip("/"), "") or default)

    @app.post("/versions/{vid}/share")
    def version_share(request: Request, vid: int, on: str = Form("1"), csrf: str = Form(""), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        tok = repo.set_share(db, vid, on == "1")
        if tok is None and on == "1":
            raise HTTPException(404, "Verze neexistuje.")
        db.commit()
        flash(request, "Odkaz ke sdílení je zapnutý." if on == "1" else "Sdílení je vypnuté, starý odkaz už nefunguje.")
        return RedirectResponse(_back(request), 303)

    @app.post("/versions/{vid}/delete")
    def version_delete(request: Request, vid: int, csrf: str = Form(""), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        v = db.get(VersionRow, vid)
        if v is not None:
            db.delete(v)
            db.commit()
        flash(request, "Verze je smazaná.")
        return RedirectResponse(_back(request), 303)

    def _shared(db, token: str) -> VersionRow:
        v = db.query(VersionRow).filter(VersionRow.share_token == token).one_or_none() if token else None
        if v is None:
            raise HTTPException(404, "Tento odkaz neplatí. Požádejte o nový.")
        return v

    @app.get("/share/{token}.pdf")
    def share_pdf(token: str, db=Depends(get_db)):
        v = _shared(db, token)
        return Response(v.pdf, media_type="application/pdf",
                        headers={"Content-Disposition": S.content_disposition(f"Kalendář_{v.calendar_key}_{v.year}_{v.label}.pdf", inline=True),
                                 "X-Robots-Tag": "noindex"})

    @app.get("/share/{token}", response_class=HTMLResponse)
    def share_page(token: str, db=Depends(get_db)):
        v = _shared(db, token)
        link = f' &nbsp;<a href="/share/{token}.pdf" style="font-size:12px">Stáhnout PDF</a>'
        return HTMLResponse(v.html.replace("<!--SHARE_LINKS-->", link), headers={"X-Robots-Tag": "noindex"})

    # ---------------------------------------------------------------- events (read-only in this phase)
    def _presence(ev, specs) -> dict:
        out = {}
        for key, spec in specs.items():
            parts = effective_parts(ev, spec)
            out[key] = {"shown": bool(parts), "override": key in ev.placements, "parts": len(parts)}
        return out

    @app.get("/events", response_class=HTMLResponse)
    def events(request: Request, year: Optional[int] = None, q: str = "", kind: str = "", status: str = "",
               u=Depends(current_user), db=Depends(get_db)):
        seasons = repo.season_overview(db)
        if year is None and seasons:
            year = seasons[0]["year"]
        specs = repo.load_specs(db)
        evs = repo.load_events(db, year) if year else []
        kinds = sorted({e.kind for e in evs})
        if q:
            evs = [e for e in evs if q.lower() in e.name.lower()]
        if kind:
            evs = [e for e in evs if e.kind == kind]
        if status:
            evs = [e for e in evs if e.status == status]
        rows = [{"ev": e, "pres": _presence(e, specs)} for e in evs]
        return render(request, "events.html", {"rows": rows, "year": year, "years": [s["year"] for s in seasons], "kinds": kinds,
                                               "q": q, "kind": kind, "status": status, "cals": repo.calendar_names(db)})

    @app.get("/events/{eid:int}", response_class=HTMLResponse)
    def event_detail(request: Request, eid: int, u=Depends(current_user), db=Depends(get_db)):
        ev = repo.get_event(db, eid)
        if ev is None:
            raise HTTPException(404, "Soutěž neexistuje.")
        specs = repo.load_specs(db)
        per = []
        for key, spec in specs.items():
            parts = effective_parts(ev, spec)
            per.append({"key": key, "spec": spec, "parts": [{"p": p, "style": spec.style(spec.tentative_key if ev.status == TENTATIVE else p.style)} for p in parts],
                        "override": key in ev.placements, "rule": spec.kind_rules.get(ev.kind)})
        ser = db.get(SeriesRow, ev.series_id) if ev.series_id else None
        hist = db.query(EventRow).filter(EventRow.series_id == ev.series_id).order_by(EventRow.date).all() if ev.series_id else []
        src = db.get(EventRow, ev.carried_from_id) if ev.carried_from_id else None
        return render(request, "event.html", {"ev": ev, "per": per, "cals": repo.calendar_names(db), "series": ser, "hist": hist, "src": src,
                                              "season": db.get(EventRow, eid).season, "RULE_LABELS": RULE_LABELS})

    from . import editor_api, phase2
    phase2.register(app, render, flash, get_db)
    editor_api.register(app, get_db)

    # ---------------------------------------------------------------- imports
    @app.get("/imports", response_class=HTMLResponse)
    def imports(request: Request, u=Depends(current_user), db=Depends(get_db)):
        rows = db.query(ImportRow).order_by(ImportRow.created_at.desc()).all()
        return render(request, "imports.html", {"rows": rows, "cals": repo.calendar_names(db)})

    @app.get("/imports/new", response_class=HTMLResponse)
    def import_new(request: Request, u=Depends(admin_user), db=Depends(get_db)):
        return render(request, "import_new.html", {"cals": repo.calendar_names(db), "year": dt.date.today().year + (1 if dt.date.today().month >= 9 else 0)})

    @app.post("/imports/check")
    async def import_check(request: Request, year: int = Form(...), convert_dates: str = Form(""), aliases: str = Form(""),
                           csrf: str = Form(""), ksju: Optional[UploadFile] = File(None), csju: Optional[UploadFile] = File(None),
                           jcpl: Optional[UploadFile] = File(None), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        files, names = {}, {}
        for key, up in (("ksju", ksju), ("csju", csju), ("jcpl", jcpl)):
            if up is not None and up.filename:
                raw = await up.read(MAX_UPLOAD + 1)
                if len(raw) > MAX_UPLOAD:
                    return render(request, "import_new.html", {"cals": repo.calendar_names(db), "year": year, "error": f"Soubor {up.filename} je větší než 1 MB."}, 400)
                try:
                    files[key] = raw.decode("utf-8")
                except UnicodeDecodeError:
                    return render(request, "import_new.html", {"cals": repo.calendar_names(db), "year": year, "error": f"Soubor {up.filename} není v kódování UTF-8."}, 400)
                names[key] = up.filename
        if not files:
            return render(request, "import_new.html", {"cals": repo.calendar_names(db), "year": year, "error": "Vyberte alespoň jeden soubor."}, 400)
        payload = {"year": year, "files": files, "names": names, "convert_dates": bool(convert_dates), "aliases": S.parse_aliases(aliases)}
        try:
            _run_import(db, payload)
        except ValueError as e:
            return render(request, "import_new.html", {"cals": repo.calendar_names(db), "year": year, "error": str(e)}, 400)
        did = repo.create_draft(db, payload, u["username"])
        db.commit()
        return RedirectResponse(f"/imports/draft/{did}", 303)

    def _run_import(db, payload):
        specs = repo.load_specs(db)
        srcs = {}
        for k, txt in payload["files"].items():
            f = io.StringIO(txt)
            f.name = payload["names"].get(k, k)
            srcs[k] = f
        return import_season(int(payload["year"]), srcs, specs, aliases=payload.get("aliases") or None,
                             convert_dates=payload.get("convert_dates", True)), specs

    @app.get("/imports/draft/{did}", response_class=HTMLResponse)
    def import_draft(request: Request, did: str, u=Depends(admin_user), db=Depends(get_db)):
        d = repo.get_draft(db, did)
        if d is None:
            raise HTTPException(404, "Tento import už neexistuje. Začněte znovu.")
        try:
            res, specs = _run_import(db, d.payload)
        except ValueError as e:
            raise HTTPException(400, str(e))
        from core.layout import build_grid
        from core import pdf as P
        summary = []
        for k, spec in specs.items():
            g = build_grid(spec, res.events, res.year, measure=P.measure)
            summary.append({"key": k, "name": spec.title, "events": S.shown_event_count(g), "warn": len([w for w in g.warnings if w.severity == "warn"])})
        return render(request, "import_draft.html", {
            "d": d, "did": did, "rep": res.report, "year": res.year, "existing": repo.count_events(db, res.year), "summary": summary,
            "aliases": d.payload.get("aliases") or {}, "cals": repo.calendar_names(db), "convert": d.payload.get("convert_dates", True)})

    @app.post("/imports/draft/{did}/aliases")
    def import_draft_aliases(request: Request, did: str, alias: list[str] = Form([]), csrf: str = Form(""), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        d = repo.get_draft(db, did)
        if d is None:
            raise HTTPException(404, "Tento import už neexistuje. Začněte znovu.")
        payload = dict(d.payload)
        al = dict(payload.get("aliases") or {})
        for a in alias:
            if "=>" in a:
                src, dst = a.split("=>", 1)
                al[src] = dst
        payload["aliases"] = al
        d.payload = payload
        db.commit()
        return RedirectResponse(f"/imports/draft/{did}", 303)

    @app.post("/imports/draft/{did}/commit")
    def import_commit(request: Request, did: str, replace: str = Form(""), csrf: str = Form(""), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        d = repo.get_draft(db, did)
        if d is None:
            raise HTTPException(404, "Tento import už neexistuje. Začněte znovu.")
        res, _ = _run_import(db, d.payload)
        existing = repo.count_events(db, res.year)
        if existing and not replace:
            flash(request, f"Rok {res.year} už obsahuje {existing} soutěží. Potvrďte jejich nahrazení.", "warn")
            return RedirectResponse(f"/imports/draft/{did}", 303)
        imp = repo.save_import(db, res, created_by=u["username"], replace=bool(replace),
                               options={"convert_dates": d.payload.get("convert_dates", True), "aliases": d.payload.get("aliases") or {},
                                        "files": d.payload.get("names", {})})
        db.delete(d)
        db.commit()
        flash(request, f"Import dokončen: {imp.events_created} soutěží v roce {res.year}.")
        return RedirectResponse(f"/imports/{imp.id}", 303)

    @app.post("/imports/bundled")
    def import_bundled(request: Request, csrf: str = Form(""), u=Depends(admin_user), db=Depends(get_db)):
        verify_csrf(request, csrf)
        from core.bundled import BUNDLED
        specs = repo.load_specs(db)
        total = 0
        for year, src, aliases in BUNDLED:
            if repo.count_events(db, year):
                continue
            res = import_season(year, src, specs, aliases=aliases)
            repo.save_import(db, res, created_by=u["username"], replace=False, options={"bundled": True, "aliases": aliases or {}})
            total += len(res.events)
        db.commit()
        flash(request, f"Načteno {total} soutěží z přiložených dat." if total else "Přiložená data už jsou načtená.")
        return RedirectResponse("/", 303)

    @app.get("/imports/{iid}", response_class=HTMLResponse)
    def import_detail(request: Request, iid: int, u=Depends(current_user), db=Depends(get_db)):
        imp = db.get(ImportRow, iid)
        if imp is None:
            raise HTTPException(404, "Import neexistuje.")
        return render(request, "import_detail.html", {"imp": imp, "rep": imp.report, "cals": repo.calendar_names(db)})

    @app.get("/imports/{iid}/report.md")
    def import_report_md(iid: int, u=Depends(current_user), db=Depends(get_db)):
        imp = db.get(ImportRow, iid)
        if imp is None:
            raise HTTPException(404, "Import neexistuje.")
        return Response(report_markdown(imp.report), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": S.content_disposition(f"import_{imp.year}_{imp.id}.md")})

    return app


app = None  # created lazily by `uvicorn web.app:get_app --factory` or the module-level shim below


def get_app() -> FastAPI:
    return create_app()
