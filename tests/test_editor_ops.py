import datetime as dt

import pytest

from core.layout import build_grid
from core.presets import KINDS as KIND_PRESETS, load_all
from db import ops, repo, session as dbs
from db.models import EventRow

d = dt.date
CATS = {"M", "W", "MU21", "WU21", "MU18", "WU18", "MU16", "WU16", "MU14", "WU14", "MU12", "WU12", "U10", "U8", "ost"}
KINDS = set(KIND_PRESETS)


def make(s, name="Turnaj", date=d(2027, 3, 6), cats=("MU14", "WU14"), kind="PK", **kw):
    f = ops.clean_event_fields({"name": name, "date": date, "end_date": kw.get("end"), "status": kw.get("status", "confirmed"), "cats": list(cats),
                                "kind": kind, "tags": [], "show_date": False, "note": "", "season": date.year}, CATS, KINDS)
    return ops.create_event(s, "t", f)


@pytest.fixture()
def specs(db):
    with dbs.session_scope() as s:
        return repo.load_specs(s)


def test_edit_categories_everywhere_and_only_in_one_calendar(db, specs):
    with dbs.session_scope() as s:
        e = make(s, kind="JCPL"); eid = e.id
        ops.edit_cats(s, "t", eid, specs, None, ["U10"], ["WU14"])                   # all calendars
        assert repo.get_event(s, eid).cats == ("MU14", "U10")
        ops.edit_cats(s, "t", eid, specs, "jcpl", [("MU12", None)], [])              # only JCPL
        ev = repo.get_event(s, eid)
        assert ev.cats == ("MU14", "U10") and ev.placements["jcpl"][0].cats == ("MU14", "U10", "MU12")
        ops.edit_cats(s, "t", eid, specs, "jcpl", [], ["MU12"])                      # back to default -> override gone
        assert "jcpl" not in repo.get_event(s, eid).placements
        with pytest.raises(ops.Conflict, match="aspoň jednu"): ops.edit_cats(s, "t", eid, specs, None, [], ["MU14", "U10"])
        with pytest.raises(ops.Conflict, match="Neznámá kategorie"): ops.edit_cats(s, "t", eid, specs, None, ["XX"], [])


def test_level_switch_and_back(db, specs):
    with dbs.session_scope() as s:
        e = make(s, name="ČP Praha", kind="CSJU", cats=("M", "W"), date=d(2027, 2, 6)); eid = e.id
        ops.set_event_level(s, "t", eid, specs, "csju", ["M"], "european")
        g = build_grid(specs["csju"], repo.load_events(s, 2027), 2027)
        assert sorted(p for r in g.rows for p in r.cells) == [4, 5]                  # M in IJF/EJU, W stays in ČSJU
        ops.set_event_level(s, "t", eid, specs, "csju", ["M"], "domestic")
        assert "csju" not in repo.get_event(s, eid).placements
        with pytest.raises(ops.Conflict, match="nemá sloupce"): ops.set_event_level(s, "t", eid, specs, "ksju", ["M"], "european")


def test_move_keeps_weekday_duplicate_copies_and_unscheduled_is_refused(db, specs):
    with dbs.session_scope() as s:
        e = make(s, date=d(2027, 10, 23), kind="JCPL"); eid = e.id
        ops.edit_cats(s, "t", eid, specs, "jcpl", [], ["WU14"])
        r = ops.move_event(s, "t", eid, d(2027, 11, 13))
        assert r.date == d(2027, 11, 13) and r.season == 2027
        c = ops.move_event(s, "t", eid, d(2027, 11, 20), duplicate=True)
        assert c.id != eid and c.date == d(2027, 11, 20) and repo.get_event(s, eid).date == d(2027, 11, 13)
        assert [p.cats for p in repo.get_event(s, c.id).placements["jcpl"]] == [("MU14",)]      # override copied with it
        u = make(s, name="Bez", status="unscheduled", date=d(2027, 1, 1))
        with pytest.raises(ops.Conflict, match="bez termínu"): ops.move_event(s, "t", u.id, d(2027, 3, 6))
        sun = make(s, name="Neděle", date=d(2027, 5, 9))
        assert ops.move_event(s, "t", sun.id, d(2027, 6, 5)).date == d(2027, 6, 6)               # a Sunday stays a Sunday


def test_patch_from_the_drawer(db, specs):
    with dbs.session_scope() as s:
        e = make(s); eid = e.id
        ops.patch_event(s, "t", eid, {"name": "Jarní turnaj", "date": d(2027, 3, 13), "kind": "KK"}, CATS, KINDS)
        r = repo.get_event(s, eid)
        assert (r.name, r.date, r.kind) == ("Jarní turnaj", d(2027, 3, 13), "KK")
        ops.patch_event(s, "t", eid, {"status": "unscheduled"}, CATS, KINDS)
        assert repo.get_event(s, eid).date is None
        with pytest.raises(ops.Conflict, match="nelze takto měnit"): ops.patch_event(s, "t", eid, {"cats": ["M"]}, CATS, KINDS)
        with pytest.raises(ops.Conflict, match="Název"): ops.patch_event(s, "t", eid, {"name": " "}, CATS, KINDS)


def test_quick_create_by_clicking_a_cell(db, specs):
    with dbs.session_scope() as s:
        r = ops.quick_create(s, "t", specs, calendar="csju", saturday=d(2027, 3, 6), cats=["MU18", "WU18"], name="EC Teplice", kind="EJU", status="confirmed", level="european")
        assert "csju" not in repo.get_event(s, r.id).placements                      # EJU is european by default: no override
        r2 = ops.quick_create(s, "t", specs, calendar="csju", saturday=d(2027, 3, 13), cats=["M"], name="Cizí turnaj", kind="CSJU", status="tentative", level="european")
        assert repo.get_event(s, r2.id).placements["csju"][0].level == "european"   # clicked the IJF/EJU column of a domestic kind
        with pytest.raises(ops.Conflict): ops.quick_create(s, "t", specs, calendar="ksju", saturday=d(2027, 3, 6), cats=[], name="x", kind="PK", status="confirmed", level=None)


def test_bulk_edit_is_one_undo_step(db, specs):
    with dbs.session_scope() as s:
        ids = [make(s, name=f"T{i}", date=d(2027, 3, 6 + 7 * i), status="tentative" if i < 2 else "confirmed").id for i in range(3)]
        assert ops.bulk_edit(s, "t", specs, ids, "add_cat", value="U10") == 3
        assert all("U10" in repo.get_event(s, i).cats for i in ids)
        assert ops.bulk_edit(s, "t", specs, ids, "confirm") == 3
        assert {repo.get_event(s, i).status for i in ids} == {"confirmed"}
        ops.bulk_edit(s, "t", specs, ids, "kind", value="JC", known_cats=CATS, kinds=KINDS)
        assert {repo.get_event(s, i).kind for i in ids} == {"JC"}
        st = ops.undo_redo_state(s)
        assert st["can_undo"] and not st["can_redo"]
        ops.undo_last(s, "t")                                                          # the kind change of all three, at once
        assert {repo.get_event(s, i).kind for i in ids} == {"PK"}
        ops.bulk_edit(s, "t", specs, ids[:2], "delete")
        assert [repo.get_event(s, i) is None for i in ids] == [True, True, False]
        ops.undo_last(s, "t")
        assert all(repo.get_event(s, i) is not None for i in ids)
        with pytest.raises(ops.Conflict, match="Neznámá"): ops.bulk_edit(s, "t", specs, ids, "explode")
        with pytest.raises(ops.Conflict, match="Nic není vybráno"): ops.bulk_edit(s, "t", specs, [], "confirm")


def test_undo_redo_stack_semantics(db, specs):
    with dbs.session_scope() as s:
        e = make(s, name="A"); eid = e.id
        ops.patch_event(s, "t", eid, {"name": "B"}, CATS, KINDS)
        ops.patch_event(s, "t", eid, {"name": "C"}, CATS, KINDS)
        assert ops.undo_redo_state(s)["undo_label"].startswith("„C“")
        ops.undo_last(s, "t"); assert repo.get_event(s, eid).name == "B" and ops.undo_redo_state(s)["can_redo"]
        ops.undo_last(s, "t"); assert repo.get_event(s, eid).name == "A"
        ops.redo_last(s, "t"); assert repo.get_event(s, eid).name == "B"
        st = ops.undo_redo_state(s)
        assert st["can_redo"] is False                                                    # a redo does not leave another redo behind
        ops.undo_last(s, "t"); assert repo.get_event(s, eid).name == "A"                  # undo works again right after redo
        ops.redo_last(s, "t"); ops.redo_last(s, "t") if ops.undo_redo_state(s)["can_redo"] else None
        ops.patch_event(s, "t", eid, {"name": "D"}, CATS, KINDS)
        assert ops.undo_redo_state(s)["can_redo"] is False                                # a new change clears the redo stack
        with pytest.raises(ops.Conflict, match="Není co opakovat"): ops.redo_last(s, "t")
        ops.undo_last(s, "t")
        assert repo.get_event(s, eid).name == "B"
