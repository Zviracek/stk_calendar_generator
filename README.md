# Judo calendar generator (web app)

Calendars for ČSJU, KSJu PK and Judoclub Plzeň from **one** pool of competitions: import, check, view, export PDF,
save versions, share a read-only link, plan the next season (rollover in batches, to schedule / to confirm, series rules, undo),
edit the calendars and competition types in the app (Nastavení). Czech UI.

**Deploy:** see `docs/DEPLOY.md` (Docker Compose: app + PostgreSQL; your own reverse proxy). This zip is complete; every release replaces the previous one.

    cp .env.example .env && nano .env
    docker compose up -d --build

| folder | what |
|---|---|
| `core/` | pure calendar logic: model, import, `build_grid()`, PDF + HTML renderers, legacy export |
| `db/`, `migrations/` | SQLAlchemy models + repository, Alembic; `ops` = logged, undoable changes, `imports`, `grouping` (series), `settings` |
| `web/` | FastAPI app, Jinja templates, static files |
| `scripts/` | `bootstrap`, `create_user`, `import_legacy`, `backup.sh`, `restore.sh`, `build_release` |
| `legacy_data/` | the original YAML configs + 2025/2026 data (also used to seed the calendars; afterwards they are edited in the app) |
| `legacy_code/`, `golden/` | old generators + published KSJu v0.9.5 PDF: the parity reference used by the tests |
| `e2e/` | browser tests for the editor (Node + Chromium, see its README) |
| `docs/` | `DEPLOY.md`, `POLISH_PHASE.md` (open decisions) |

Development: `pip install -r requirements-dev.txt && python -m pytest -q` (218 tests; DB tests run on a real embedded PostgreSQL 16).
Release: `python -m scripts.build_release`.
