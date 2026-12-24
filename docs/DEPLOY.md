# Deploying the Judo calendar

The zip is **complete**: you never need an earlier zip. First install and every update use the same steps.

## What you need
A Linux host with Docker and the Docker Compose plugin (`docker compose version` works). Nothing else:
Python, PostgreSQL, fonts and the database schema all come from the zip / images. TLS is your Caddy's job.

## First install
```sh
unzip judo-calendar-1.0.0.zip && cd judo-calendar
cp .env.example .env
nano .env                  # set the 4 secrets below, BASE_URL and APP_BIND
docker compose up -d --build
docker compose logs -f app # wait for "Uvicorn running"; Ctrl+C leaves it running
curl http://127.0.0.1:8000/healthz     # {"status":"ok",...}
```
In `.env` you must set: `POSTGRES_PASSWORD`, `SECRET_KEY` (`python3 -c "import secrets;print(secrets.token_hex(32))"`),
`ADMIN_PASSWORD` (>= 10 characters), `BASE_URL` (the https address people will use). The app refuses to start with
the example values. On first start it creates the schema, the three calendars, the competition types and the admin user.

Open the address, log in as `ADMIN_USERNAME`, press **Načíst přiložená data 2025 a 2026** (or **Importy -> Nový import**
for your own YAML files). `ADMIN_PASSWORD` is only used while no user exists; change passwords later with
`docker compose exec app python -m scripts.create_user NAME --reset`.

## Your Caddy (on the other server)
The app listens on `APP_BIND:APP_PORT` of this host (default `127.0.0.1:8000`, i.e. unreachable from outside).
Set `APP_BIND` to this host's private/VPN address (or `0.0.0.0` plus a firewall rule that allows only your Caddy server).
```
kalendar.example.cz {
    reverse_proxy 10.0.0.5:8000
}
```
Caddy sets `X-Forwarded-*`; the app trusts them (`--proxy-headers`), so keep the app port reachable **only** from Caddy.
Cookies are `Secure` automatically when `BASE_URL` starts with `https://`.

## Release notes
**1.3.0**: settings (tab **Nastavení**, admins only): columns, legend colours, tags, footer notes and shown competition types of every calendar, own
calendars (copied from an existing one, with their own import file and sample) and own competition types, all with a preview and undo.
Competitions, planning, series and rollover are grouped and coloured by type; groups fold and the list filters by type.
Series: clear matches are assigned on import, uncertain ones are asked about on the import check, **Série -> Zkontrolovat série** proposes joins, new
series and merges; series can be merged and split. Sample YAML for each calendar on the import page. An import, including one that replaced a season,
can be undone on **Změny**. Saved versions list what changed since the previous one (also on the shared page). Rollover: a following competition
moves with the one it follows; "v roce ... ne" leaves a competition out for one season only.
Database migration `0003` runs automatically on start and keeps all data; versions saved before 1.3.0 have nothing to compare with.
New competitions no longer get a series by themselves: they stay without one until you assign them or carry them to the next season.
**1.2.0** (Phase 3): in-calendar editor (switch "Upravovat v kalendáři" above the grid, admins only): click an empty cell to add, drag across
cells for several categories, click a competition for the autosaving side panel, drag to another weekend to move (Alt = copy), drag between the
ČSJU and IJF/EJU sub-columns, × and + on a chip, Ctrl/Shift-click for several + bulk actions, Ctrl+Z / Ctrl+Shift+Z.
**Fix:** since 1.0.0 the calendar grid on the app pages was missing its table styling (and unreadable in dark mode); it now has a proper
light/dark theme, a Vzhled button (auto / light / dark) and a size selector. No database migration; nothing to configure.
**1.1.0** (Phase 2): event form (create / edit / duplicate / delete), planning inbox (to schedule / to confirm), rollover wizard
(carry events to the next season in batches), series with date-prediction rules, change log with undo, "Termín bude upřesněn" footnote
for events without a date. Database migration `0002` runs automatically on start and keeps all 1.0.0 data
(each existing event gets its season; series are created for existing events on first start).
**1.0.0**: first release (import, calendars, PDF, versions, share links).

## Updating to a new zip
```sh
scripts/backup.sh                       # always first
cd .. && unzip -o judo-calendar-NEW.zip # same folder: keeps your .env and the database volume
cd judo-calendar && docker compose up -d --build
```
Database migrations run automatically on start (`alembic upgrade head`); the data lives in the `pgdata` volume and survives rebuilds.
If an update misbehaves: `scripts/restore.sh backups/judo-....sql.gz`, then start the previous zip again.

## Backup and restore
`scripts/backup.sh` writes `backups/judo-DATE.sql.gz` (copy it off the host; a cron line such as `15 3 * * * /path/scripts/backup.sh`
is enough). `scripts/restore.sh FILE` replaces all data with the backup.

## Users
* admin: imports, saves versions, shares links.  Other users: look, filter, download PDF.
* `docker compose exec app python -m scripts.create_user NAME [--admin]`   (asks for the password)
* Login attempts are limited (8 failures / 10 min per address and name).

## Sharing
*Calendar -> Export a verze -> Uložit jako verzi -> Zapnout odkaz.* The link opens that saved version (page + PDF) without a login,
shows nothing else, is not indexed, and stops working when you press **Vypnout** or delete the version. Share links are secret
URLs: anyone who has the link can read it.

## Troubleshooting
| Symptom | Look at |
|---|---|
| app container restarts | `docker compose logs app`: missing/default `SECRET_KEY`, wrong `POSTGRES_PASSWORD` (changing it later does not change the existing volume) |
| "bootstrap: no user exists and ADMIN_PASSWORD ..." | set `ADMIN_PASSWORD` or run `scripts.create_user --admin` |
| can log in over http but not https (or the reverse) | `BASE_URL` / `COOKIE_SECURE` |
| share links show the wrong address | `BASE_URL` |
| 502 from Caddy | `APP_BIND` / firewall / `curl http://APP_BIND:APP_PORT/healthz` from the Caddy server |

## For developers
`pip install -r requirements-dev.txt && python -m pytest -q` (runs against a real embedded PostgreSQL; set `TEST_DATABASE_URL` to use your own).
Layout: `core/` pure calendar logic, `db/` models + repository, `web/` app, `migrations/`, `scripts/`, `legacy_code/` + `golden/` (parity reference), `docs/POLISH_PHASE.md`.
