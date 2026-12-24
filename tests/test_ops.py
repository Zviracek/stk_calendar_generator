import datetime as dt

import pytest
import sqlalchemy as sa

from core.bundled import SRC25, SRC26, ALIASES_2026
from core.importer import import_season
from core.layout import build_grid
from core.model import Part
from core.presets import load_all
from core.rollover import Pick
from db import grouping, imports, ops, repo, session as dbs
from db.models import ChangeLog, EventRow, SeriesRow

d = dt.date
KINDS = {"PK", "JC", "KK", "EJU", "EJUCZ", "MCR", "CSJU", "DL", "KV", "TUR", "JCPL"}
CATS = {"M", "W", "MU21", "WU21", "MU18", "WU18", "MU16", "WU16", "MU14", "WU14", "MU12", "WU12", "U10", "U8", "ost"}


def fields(**kw):
    base = dict(name="Nová soutěž", date=d(2027, 3, 6), end_date=None, status="confirmed", cats=["MU14", "WU14"], kind="PK",
                tags=[], show_date=False, note="", season=2027, series_id=None)
    base.update(kw)
    return ops.clean_event_fields(base, CATS, KINDS)


@pytest.fixture()
def seeded(db):
    specs = load_all()
    with dbs.session_scope() as s:
        for year, src, al in ((2025, SRC25, None), (2026, SRC26, ALIASES_2026)):
            imports.save_import(s, import_season(year, src, specs, aliases=al), created_by="t", options={}, replace=False)
    return db


# ------------------------------------------------------------------ series linking after import
def test_import_groups_what_clearly_recurs_and_leaves_the_rest_alone(seeded):
    with dbs.session_scope() as s:
        assert s.query(SeriesRow).count() == 45                                        # the clear matches between 2025 and 2026
        left = s.query(EventRow).filter(EventRow.series_id.is_(None)).count()
        assert left == grouping.ungrouped_count(s) == 36                               # one-off and uncertain ones wait for the user
        assert all(s.query(EventRow).filter_by(series_id=r.id).count() > 1 for r in s.query(SeriesRow))
        kl = s.query(EventRow).filter(EventRow.name == "KL ML", EventRow.season == 2026).all()
        assert len(kl) == 2 and kl[0].series_id == kl[1].series_id
        rules = {r.kind: r.rule for r in s.query(SeriesRow).all()}
        assert rules["MCR"] == "manual" and rules["PK"] == "nearest_weekday"


# ------------------------------------------------------------------ CRUD + undo
def test_create_update_delete_each_logged_and_undoable(db):
    with dbs.session_scope() as s:
        r = ops.create_event(s, "ann", fields(), {"ksju": None})
        eid = r.id
        ops.update_event(s, "ann", eid, fields(name="Jarní turnaj", date=d(2027, 3, 13)))
        ops.delete_event(s, "ann", eid)
    with dbs.session_scope() as s:
        log = ops.recent_changes(s)
        assert [x.action for x in log] == ["delete", "update", "create"] and "termín 6. 3. 2027 → 13. 3. 2027" in log[1].summary
        ops.undo(s, "ann", log[0].id)                                                  # bring it back
        assert s.get(EventRow, eid).name == "Jarní turnaj" and s.get(EventRow, eid).date == d(2027, 3, 13)
        with pytest.raises(ops.Conflict):
            ops.undo(s, "ann", log[0].id)                                              # already undone
        with pytest.raises(ops.Conflict):
            ops.undo(s, "ann", log[2].id)                                              # create can't be undone while later changes exist
        ops.undo(s, "ann", log[1].id)
        assert s.get(EventRow, eid).name == "Nová soutěž"


def test_undo_of_undo_is_redo(db):
    with dbs.session_scope() as s:
        r = ops.create_event(s, "ann", fields())
        ops.update_event(s, "ann", r.id, fields(name="B"))
        eid = r.id
    with dbs.session_scope() as s:
        upd = ops.recent_changes(s)[0]
        ops.undo(s, "ann", upd.id)
        assert s.get(EventRow, eid).name == "Nová soutěž"
    with dbs.session_scope() as s:
        und = ops.recent_changes(s)[0]
        assert und.action == "undo"
        ops.undo(s, "ann", und.id)                                                     # redo
        assert s.get(EventRow, eid).name == "B" and s.get(ChangeLog, upd.id).undone is False


def test_placements_survive_update_delete_and_undo(db):
    with dbs.session_scope() as s:
        r = ops.create_event(s, "a", fields(), {"jcpl": [Part(visible=False)], "csju": [Part(style="CSJU", level="domestic"), Part(cats=("MU14",))]})
        eid = r.id
    with dbs.session_scope() as s:
        ops.delete_event(s, "a", eid)
        assert s.get(EventRow, eid) is None
        ops.undo(s, "a", ops.recent_changes(s)[0].id)
    with dbs.session_scope() as s:
        ev = repo.get_event(s, eid)
        assert [(p.visible) for p in ev.placements["jcpl"]] == [False] and len(ev.placements["csju"]) == 2 and ev.placements["csju"][1].cats == ("MU14",)


def test_validation_messages():
    with pytest.raises(ops.Conflict, match="Název"): fields(name=" ")
    with pytest.raises(ops.Conflict, match="Doplňte datum"): fields(date=None)
    with pytest.raises(ops.Conflict, match="před jejím začátkem"): fields(end_date=d(2027, 3, 1))
    with pytest.raises(ops.Conflict, match="Neznámá kategorie"): fields(cats=["XX"])
    with pytest.raises(ops.Conflict, match="alespoň jednu"): fields(cats=[])
    with pytest.raises(ops.Conflict, match="Neznámý druh"): fields(kind="NOPE")
    u = fields(status="unscheduled", date=d(2027, 3, 6))
    assert u["date"] is None and u["season"] == 2027                                    # unscheduled: date dropped, season kept


def test_duplicate_copies_placements_and_series(db):
    with dbs.session_scope() as s:
        r = ops.create_event(s, "a", fields(), {"jcpl": [Part(visible=False)]})
        c = ops.duplicate_event(s, "a", r.id)
        assert c.id != r.id and c.series_id == r.series_id and [p.visible for p in c.placements] == [False]


# ------------------------------------------------------------------ rollover (real data)
def test_rollover_in_batches_unscheduled_placeholders_and_repeatability(seeded):
    with dbs.session_scope() as s:
        info = ops.rollover_rows(s, 2026, 2027)
        by = {r.source.name: r for r in info["rows"]}
        assert info["source_total"] == 74 and len(info["rows"]) == 74 and info["carried"] == 0
        regional = [r for r in info["rows"] if not r.manual]
        manual = [r for r in info["rows"] if r.manual]
        assert regional and manual and all(r.proposed for r in regional) and all(r.proposed is None for r in manual)
        # batch 1: regional competitions with their proposed dates
        res = ops.commit_rollover(s, "ann", 2026, 2027, [Pick(r.source.id, r.proposed) for r in regional])
        assert res["created"] == len(regional) and res["unscheduled"] == 0
    with dbs.session_scope() as s:
        info2 = ops.rollover_rows(s, 2026, 2027)
        assert len(info2["rows"]) == len(manual) and info2["carried"] == len(regional)  # only the rest is offered
        evs = repo.load_events(s, 2027)
        assert all(e.status == "tentative" and e.carried_from_id for e in evs)          # predicted = tentative
        # batch 2 (later): federation ones as placeholders, one with a known date
        known = manual[0]
        picks = [Pick(r.source.id, d(2027, 6, 5) if r is known else None) for r in manual]
        res2 = ops.commit_rollover(s, "ann", 2026, 2027, picks)
        assert res2["unscheduled"] == len(manual) - 1 and res2["dated"] == 1
    with dbs.session_scope() as s:
        assert ops.rollover_rows(s, 2026, 2027)["rows"] == []                           # nothing left to offer
        assert repo.count_events(s, 2027) == 74
        ov = {x["year"]: x for x in repo.season_overview(s)}
        assert ov[2027]["unscheduled"] == len(manual) - 1 and ov[2027]["events"] == 74


def test_carried_events_keep_series_placements_and_stack_order(seeded):
    with dbs.session_scope() as s:
        info = ops.rollover_rows(s, 2026, 2027)
        memorial = next(r for r in info["rows"] if r.source.name == "Memorial Ing. Beneše")
        ops.commit_rollover(s, "a", 2026, 2027, [Pick(memorial.source.id, memorial.proposed)])
    with dbs.session_scope() as s:
        new = next(e for e in repo.load_events(s, 2027) if e.name == "Memorial Ing. Beneše")
        assert new.series_id == memorial.source.series_id and new.date.weekday() == memorial.source.date.weekday()
        assert [p.style for p in new.placements["jcpl"]] == ["JCPL", "CSJU"]            # the two JCPL parts came along
        assert new.order_by_cal == memorial.source.order_by_cal


def test_retire_stops_a_series_from_being_offered_and_undo_restores_everything(seeded):
    with dbs.session_scope() as s:
        info = ops.rollover_rows(s, 2026, 2027)
        gone, keep = [r for r in info["rows"] if not r.manual and r.source.series_id][:2]
        res = ops.commit_rollover(s, "a", 2026, 2027, [Pick(gone.source.id, retire=True), Pick(keep.source.id, keep.proposed)])
        assert res["created"] == 1 and res["retired"] == 1
    with dbs.session_scope() as s:
        offered = {r.source.id for r in ops.rollover_rows(s, 2026, 2027)["rows"]}
        assert gone.source.id not in offered and keep.source.id not in offered
        assert ops.undo_batch(s, "a", res["batch"]) == 2                                      # the whole rollover in one step
    with dbs.session_scope() as s:
        offered = {r.source.id for r in ops.rollover_rows(s, 2026, 2027)["rows"]}
        assert gone.source.id in offered and keep.source.id in offered and repo.count_events(s, 2027) == 0


def test_undo_batch_is_refused_if_something_changed_since(seeded):
    with dbs.session_scope() as s:
        info = ops.rollover_rows(s, 2026, 2027)
        r = next(x for x in info["rows"] if not x.manual)
        res = ops.commit_rollover(s, "a", 2026, 2027, [Pick(r.source.id, r.proposed)])
        ev = s.query(EventRow).filter(EventRow.carried_from_id == r.source.id).one()
        ops.update_event(s, "a", ev.id, fields(name="Změněno", date=ev.date, season=2027, kind=ev.kind, cats=list(ev.cats)))
    with dbs.session_scope() as s:
        with pytest.raises(ops.Conflict, match="od té doby změnilo"):
            ops.undo_batch(s, "a", res["batch"])
        assert s.get(EventRow, ev.id) is not None                                        # nothing was half-undone


# ------------------------------------------------------------------ schedule / confirm / pending note
def test_scheduling_a_placeholder_puts_it_in_the_calendar_and_removes_the_note(seeded):
    specs = load_all()
    with dbs.session_scope() as s:
        info = ops.rollover_rows(s, 2026, 2027)
        manual = next(r for r in info["rows"] if r.manual and r.source.name == "ČP Ostrava")
        ops.commit_rollover(s, "a", 2026, 2027, [Pick(manual.source.id, None)])
    with dbs.session_scope() as s:
        evs = repo.load_events(s, 2027)
        g = build_grid(specs["csju"], evs, 2027)
        assert g.pending == ["ČP Ostrava"] and not any(r.cells for r in g.rows)
        assert build_grid(specs["csju"], evs, 2027, pending_note=False).pending == []
        eid = evs[0].id
        assert ops.set_dates_bulk(s, "a", [(eid, d(2027, 3, 20), None)], "schedule") == 1
    with dbs.session_scope() as s:
        ev = repo.load_events(s, 2027)[0]
        assert ev.status == "confirmed" and ev.date == d(2027, 3, 20)                    # a date given = confirmed
        g = build_grid(specs["csju"], [ev], 2027)
        assert g.pending == [] and any(r.cells for r in g.rows)


def test_confirm_flow_and_multi_day_shift(db):
    with dbs.session_scope() as s:
        r = ops.create_event(s, "a", fields(name="Camp", date=d(2027, 7, 24), end_date=d(2027, 7, 31), status="tentative"))
        ops.set_dates_bulk(s, "a", [(r.id, d(2027, 7, 31), "confirmed")], "confirm")
    with dbs.session_scope() as s:
        ev = repo.get_event(s, r.id)
        assert (ev.date, ev.end, ev.status) == (d(2027, 7, 31), d(2027, 8, 7), "confirmed")


# ------------------------------------------------------------------ series rules
def test_series_rule_validation_and_log(seeded):
    with dbs.session_scope() as s:
        a, b = s.query(SeriesRow).limit(2).all()
        ops.update_series(s, "a", a.id, rule="same_as_series", params={"series_id": b.id, "extra_weeks": 1}, active=True)
        with pytest.raises(ops.Conflict, match="jinou"): ops.update_series(s, "a", a.id, rule="same_as_series", params={"series_id": a.id}, active=True)
        with pytest.raises(ops.Conflict, match="pravidlo"): ops.update_series(s, "a", a.id, rule="bogus", params={}, active=True)
        assert ops.recent_changes(s)[0].object_type == "series"
        ops.undo(s, "a", ops.recent_changes(s)[0].id)
        assert s.get(SeriesRow, a.id).rule != "same_as_series"


# ------------------------------------------------------------------ upgrade from a LIVE 1.0.0 database
def test_upgrade_from_1_0_0_keeps_data_and_the_app_works(pg_url, tmp_path):
    import os
    from alembic import command
    from alembic.config import Config
    root = os.path.dirname(os.path.dirname(__file__))
    admin = sa.create_engine(pg_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text("DROP DATABASE IF EXISTS upg")); c.execute(sa.text("CREATE DATABASE upg"))
    url = pg_url.replace("/postgres?", "/upg?")
    cfg = Config(os.path.join(root, "alembic.ini"))
    old = os.environ.get("DATABASE_URL"); os.environ["DATABASE_URL"] = url
    cwd = os.getcwd(); os.chdir(root)
    try:
        command.upgrade(cfg, "0001")
        e = sa.create_engine(url)
        with e.begin() as c:
            c.execute(sa.text("INSERT INTO calendars(key,title,short_name,position,config) VALUES ('ksju','K','K',0,'{}')"))
            c.execute(sa.text("""INSERT INTO events(name,date,status,kind,cats,tags,sort_order,order_by_cal,grp,legacy_name,show_date,note)
               VALUES ('ČP Praha','2026-02-07','confirmed','CSJU','["M","W"]','[]',1,'{}','',      '',false,''),
                      ('ČP Praha','2027-02-06','tentative','CSJU','["M","W"]','[]',2,'{}','','',false,'')"""))
        command.upgrade(cfg, "head")
        with e.connect() as c:
            assert c.execute(sa.text("select season from events order by id")).scalars().all() == [2026, 2027]
        dbs.reset(url)
        with dbs.session_scope() as s:
            plan = grouping.proposals(s)["plan"]                                        # existing events are proposed as one series
            assert len(plan.groups) == 1 and plan.groups[0].sure and not plan.alone
            grouping.regroup(s, "a", new_groups=[[e.id for e in plan.groups[0].events]])
            assert len({r.series_id for r in s.query(EventRow).all()}) == 1
            assert [x["year"] for x in repo.season_overview(s)] == [2027, 2026]
    finally:
        os.chdir(cwd)
        if old: os.environ["DATABASE_URL"] = old
        dbs.reset()
