import os
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from core.presets import load_all
from core.layout import build_grid
from core.importer import import_season
from core.bundled import SRC26, ALIASES_2026
from db import imports, repo, session as dbs
from tests.helpers import grid_body


def test_migration_matches_models_and_has_no_drift(migrated):
    from db.models import Base
    with sa.create_engine(migrated).connect() as c:
        assert compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata) == []
        assert {"users", "calendars", "events", "placements", "imports", "import_drafts", "calendar_versions"} <= set(sa.inspect(c).get_table_names())


def test_seed_is_idempotent_and_roundtrips_the_specs(db):
    with dbs.session_scope() as s:
        assert repo.seed_calendars(s) == []                       # already there
        loaded = repo.load_specs(s)
    fresh = load_all()
    assert list(loaded) == ["ksju", "csju", "jcpl"]
    for k in fresh:
        a, b = fresh[k], loaded[k]
        assert (a.columns, a.styles, a.kind_rules, a.tag_styles, a.notes, a.month_names, a.merge_adjacent, a.column_width) == \
               (b.columns, b.styles, b.kind_rules, b.tag_styles, b.notes, b.month_names, b.merge_adjacent, b.column_width)


def test_events_survive_the_database_exactly(db):
    """import -> save -> load -> render must equal rendering the in-memory import (every calendar, every cell)."""
    specs = load_all()
    res = import_season(2026, SRC26, specs, aliases=ALIASES_2026)
    with dbs.session_scope() as s:
        imports.save_import(s, res, created_by="t", options={}, replace=False)
    with dbs.session_scope() as s:
        loaded = repo.load_events(s, 2026)
        specs_db = repo.load_specs(s)
    assert len(loaded) == len(res.events)
    for cal in ("ksju", "csju", "jcpl"):
        a = build_grid(specs[cal], res.events, 2026)
        b = build_grid(specs_db[cal], loaded, 2026)
        assert grid_body(a) == grid_body(b), cal


def test_replace_season_deletes_old_events_and_placements(db):
    specs = load_all()
    res = import_season(2026, SRC26, specs)
    with dbs.session_scope() as s:
        imports.save_import(s, res, created_by="t", options={}, replace=False)
        n1 = repo.count_events(s, 2026)
        imp = imports.save_import(s, res, created_by="t", options={}, replace=True)
        assert imp.replaced_events == n1 and repo.count_events(s, 2026) == n1
        assert s.execute(sa.text("select count(*) from placements p left join events e on e.id=p.event_id where e.id is null")).scalar() == 0


def test_password_hash_roundtrip():
    from db.auth import hash_password, verify_password
    h = hash_password("tajne-heslo-123")
    assert verify_password("tajne-heslo-123", h) and not verify_password("jine", h) and not verify_password("x", "garbage")
