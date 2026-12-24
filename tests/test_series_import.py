"""Grouping into series, imports that can be undone, and what happens to series on a repeated import."""
import datetime as dt

import pytest

from core.importer import import_season
from core.presets import load_all
from core.rollover import Pick
from core.bundled import ALIASES_2026, SRC25, SRC26
from db import grouping, imports, ops, repo, session as dbs
from db.models import ChangeLog, EventRow, KindRow, SeriesRow

d = dt.date


def add(s, name, date, kind="PK", cats=("MU14", "WU14"), series=None):
    f = ops.clean_event_fields({"name": name, "date": date, "end_date": None, "status": "confirmed", "cats": list(cats), "kind": kind, "tags": [],
                                "show_date": False, "note": "", "season": date.year, "series_id": series}, repo.known_cats(repo.load_specs(s)), set(repo.load_kinds(s)))
    return ops.create_event(s, "t", f).id


def load(s, year, src, aliases=None, **kw):
    res = import_season(year, src, repo.load_specs(s), aliases=aliases)
    return imports.save_import(s, res, created_by="t", options={}, **{"replace": False, **kw})


def shape(s) -> dict:
    """Everything that matters about the events, to prove that an undo restores it exactly."""
    return {r.id: ops.canon(ops.event_state(r)) for r in s.query(EventRow)}


# ------------------------------------------------------------------ grouping
def test_a_new_event_has_no_series_until_someone_says_so(db):
    with dbs.session_scope() as s:
        a, b = add(s, "Velká cena Brna", d(2026, 3, 7)), add(s, "Velká cena Brna", d(2027, 3, 6))
        assert grouping.ungrouped_count(s) == 2 and s.query(SeriesRow).count() == 0
        plan = grouping.proposals(s)["plan"]
        assert [[e.id for e in g.events] for g in plan.groups] == [[a, b]] and plan.groups[0].sure
        c = add(s, "Turnaj Zlín", d(2027, 5, 1), series="new")
        assert s.get(SeriesRow, s.get(EventRow, c).series_id).name == "Turnaj Zlín"


def test_grouping_joins_and_undo(db):
    with dbs.session_scope() as s:
        a, b = add(s, "Velká cena Brna", d(2025, 3, 8)), add(s, "Velká cena Brna", d(2026, 3, 7))
        grouping.regroup(s, "t", new_groups=[[a, b]])
        sid = s.get(EventRow, a).series_id
        c = add(s, "Velká cena Brna", d(2027, 3, 6))
        plan = grouping.proposals(s)["plan"]
        assert [(j.event.id, j.series_id, j.sure) for j in plan.joins] == [(c, sid, True)]
        grouping.regroup(s, "t", assign={c: sid})
        assert grouping.ungrouped_count(s) == 0
        ops.undo_last(s, "t")
        assert s.get(EventRow, c).series_id is None and s.get(EventRow, a).series_id == sid


def test_merge_moves_events_repoints_followers_and_comes_back(db):
    with dbs.session_scope() as s:
        a = add(s, "Pohár Tábor", d(2025, 4, 5), series="new"); b = add(s, "Pohár Tábor", d(2026, 4, 11), series="new")
        f = add(s, "Navazující", d(2026, 4, 18), series="new")
        sa, sb, sf = (s.get(EventRow, i).series_id for i in (a, b, f))
        ops.update_series(s, "t", sf, rule="same_as_series", params={"series_id": sa, "extra_weeks": 1}, active=True)
        (keep, drop, _, _), = grouping.proposals(s)["merges"]
        assert {keep, drop} == {sa, sb} and keep == sb                              # equal size: the one with the newer season stays
        before = shape(s)
        grouping.regroup(s, "t", merges=[(keep, drop)])
        s.expire_all()
        assert s.get(SeriesRow, drop) is None and s.get(EventRow, a).series_id == keep
        assert s.get(SeriesRow, sf).params["series_id"] == keep
        ops.undo_last(s, "t"); s.expire_all()
        assert shape(s) == before and s.get(SeriesRow, drop).name == "Pohár Tábor" and s.get(SeriesRow, sf).params["series_id"] == drop


def test_merge_refuses_circles_and_missing_series(db):
    with dbs.session_scope() as s:
        a, b = (s.get(EventRow, add(s, n, d(2026, 4, 5), series="new")).series_id for n in ("A", "B"))
        with pytest.raises(ops.Conflict, match="kruhu"): grouping.regroup(s, "t", merges=[(a, b), (b, a)])
        with pytest.raises(ops.Conflict, match="neexistuje"): grouping.regroup(s, "t", merges=[(a, 999)])
        with pytest.raises(ops.Conflict, match="má soutěže"): grouping.delete_empty(s, "t", a)


# ------------------------------------------------------------------ imports
def test_second_season_goes_into_the_series_of_the_first(db):
    with dbs.session_scope() as s:
        load(s, 2025, SRC25)
        first = {r.name for r in s.query(SeriesRow)}
        assert "KL ML" in first and len(first) == 2                                # one season alone: only what is held twice a year
        load(s, 2026, SRC26, ALIASES_2026)
        kl = s.query(EventRow).filter_by(name="KL ML").all()
        assert len(kl) >= 3 and len({e.series_id for e in kl}) == 1 and kl[0].series_id


def test_choices_decide_what_is_unsure(db):
    with dbs.session_scope() as s:
        load(s, 2025, SRC25)
        res = import_season(2026, SRC26, repo.load_specs(s), aliases=ALIASES_2026)
        plan, had = imports.plan_series(s, res), s.query(SeriesRow).count()
        assert plan.groups and all(e.id < 0 for g in plan.groups for e in g.events if e.date.year == 2026)
        one = plan.groups[0]
        imports.save_import(s, res, created_by="t", options={}, replace=False, choices=imports.Choices({}, {imports.group_key(one)}))
        s.flush()
        assert s.query(SeriesRow).count() == had + 1                               # only the ticked one
        assert all(s.query(EventRow).filter_by(name=e.name, season=2026).first().series_id is None for e in plan.alone if e.date.year == 2026)


def test_replacing_a_season_keeps_series_and_links_and_can_be_undone_and_redone(db):
    with dbs.session_scope() as s:
        load(s, 2025, SRC25); load(s, 2026, SRC26, ALIASES_2026)
        info = ops.rollover_rows(s, 2026, 2027)
        rows = [r for r in info["rows"] if not r.manual][:3]
        ops.commit_rollover(s, "t", 2026, 2027, [Pick(r.source.id, r.proposed) for r in rows[:2]] + [Pick(rows[2].source.id, skip=True)])
        n_series, before = s.query(SeriesRow).count(), shape(s)
        by_name = {(e.name, e.date): e.series_id for e in s.query(EventRow).filter_by(season=2026)}
        load(s, 2026, SRC26, ALIASES_2026, replace=True)
        s.expire_all()
        assert s.query(SeriesRow).count() == n_series                               # no duplicate series
        same = [e.series_id == by_name[(e.name, e.date)] for e in s.query(EventRow).filter_by(season=2026)]
        assert all(same)
        carried = s.query(EventRow).filter_by(season=2027).all()
        assert all(s.get(EventRow, e.carried_from_id).season == 2026 for e in carried)
        offered = {r.source.name for r in ops.rollover_rows(s, 2026, 2027)["rows"]}
        assert len(offered) and not any(r.source.id in before for r in ops.rollover_rows(s, 2026, 2027)["rows"])
        assert ops.rollover_rows(s, 2026, 2027)["carried"] == 2
        after = shape(s)
        batch = s.query(ChangeLog).filter_by(object_type="import").order_by(ChangeLog.id.desc()).first().batch_id
        ops.undo_batch(s, "t", batch); s.expire_all()
        assert shape(s) == before
        redo = s.query(ChangeLog).filter_by(object_type="import", action="undo").order_by(ChangeLog.id.desc()).first().batch_id
        ops.undo_batch(s, "t", redo); s.expire_all()
        assert shape(s) == after


def test_ctrl_z_never_takes_back_a_whole_import(db):
    with dbs.session_scope() as s:
        load(s, 2025, SRC25)
        with pytest.raises(ops.Conflict):
            ops.undo_last(s, "t")
        assert s.query(EventRow).count() > 50


def test_unknown_type_is_reported_and_created_with_the_import(db, tmp_path):
    (tmp_path / "c.yaml").write_text('competitions:\n  Březen:\n    - [2026-03-07, "Noční liga Brno", [M, W], LIGAX, CSJU, []]\n', encoding="utf-8")
    with dbs.session_scope() as s:
        res = import_season(2026, {"csju": str(tmp_path / "c.yaml")}, repo.load_specs(s))
        assert [x["key"] for x in res.report["unknown_kinds"]] == ["LIGAX"], res.report
        imports.save_import(s, res, created_by="t", options={}, replace=False)
        assert s.get(KindRow, "LIGAX") is not None and s.query(EventRow).one().kind == "LIGAX"


def test_rollover_offers_a_skipped_competition_again_next_year(db):
    with dbs.session_scope() as s:
        a = add(s, "Memoriál", d(2026, 3, 7))
        ops.commit_rollover(s, "t", 2026, 2027, [Pick(a, skip=True)])
        assert not ops.rollover_rows(s, 2026, 2027)["rows"]
        assert [r.source.id for r in ops.rollover_rows(s, 2027, 2028)["rows"]] == [a]
        ops.undo_last(s, "t")
        assert ops.rollover_rows(s, 2026, 2027)["rows"]
