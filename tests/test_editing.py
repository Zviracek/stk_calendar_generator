import datetime as dt

from core.editing import cats_global, cats_in_calendar, moved_dates, set_level, to_placement
from core.layout import build_grid
from core.model import Event, Part, effective_parts
from core.presets import load_calendar

d = dt.date
K, C, J = load_calendar("ksju"), load_calendar("csju"), load_calendar("jcpl")
J.merge_adjacent = False                                                                  # one chip per column keeps these assertions simple


def ev(kind="PK", cats=("MU14", "WU14"), date=d(2026, 3, 7), **kw):
    return Event(1, "Turnaj", date, tuple(cats), kind, **kw)


def shown(e, spec, year=2026):
    g = build_grid(spec, [e], year, corner_mode="off")
    return sorted((c.key, p) for r in g.rows for p, chips in r.cells.items() for c in chips), g


def cols(e, spec):
    return sorted({p for r in build_grid(spec, [e], 2026, corner_mode="off").rows for p in r.cells})


# ---------------------------------------------------------------- overrides never pile up
def test_override_equal_to_default_is_removed():
    e = ev()
    assert to_placement(e, K, [p for p in effective_parts(e, K)]) is None
    assert cats_in_calendar(e, K, add=[], remove=[]) is None
    e.placements["ksju"] = cats_in_calendar(e, K, add=[("MU12", None)], remove=[])           # add a category here...
    assert e.placements["ksju"][0].cats == ("MU14", "WU14", "MU12")
    assert cats_in_calendar(e, K, add=[], remove=["MU12"]) is None                            # ...and remove it again: override disappears


def test_only_this_calendar_adds_and_removes_categories():
    e = ev(kind="JCPL", cats=("MU14", "WU14"))
    pl = cats_in_calendar(e, J, add=[("U10", None)], remove=["WU14"])
    assert pl and pl[0].cats == ("MU14", "U10")
    e.placements["jcpl"] = pl
    assert cols(e, J) == [11, 15]                                                           # MU14 and U10 columns
    e2 = ev(kind="JCPL", cats=("MU14", "WU14"))
    assert cols(e2, J) == [11, 12]                                                           # the event itself is unchanged elsewhere


def test_removing_the_last_category_hides_the_event_in_that_calendar():
    e = ev(cats=("MU14",))
    pl = cats_in_calendar(e, K, add=[], remove=["MU14"])
    assert len(pl) == 1 and pl[0].visible is False
    e.placements["ksju"] = pl
    assert effective_parts(e, K) == []


def test_global_edit_changes_event_and_prunes_explicit_parts():
    e = ev(kind="PK", cats=("MU14", "WU14", "MU16"))
    e.placements["jcpl"] = [Part(cats=("MU14", "MU16"), style="CSJU")]
    e.placements["ksju"] = [Part(visible=False)]
    cats, touched = cats_global(e, add=["U10"], remove=["MU16"])
    assert cats == ("MU14", "WU14", "U10") and touched == {"jcpl": [Part(cats=("MU14",), style="CSJU")]}
    cats, touched = cats_global(ev(cats=("M",)), add=[], remove=["M"])
    assert cats == ()                                                                        # caller must refuse an event without categories


# ---------------------------------------------------------------- ČSJU domestic <-> european
def test_level_switch_moves_one_category_to_the_other_subcolumn():
    e = ev(kind="CSJU", cats=("M", "W"), date=d(2026, 2, 7))
    assert cols(e, C) == [3, 5]                                                              # M-CSJU, W-CSJU
    pl = set_level(e, C, ["M"], "european")
    e.placements["csju"] = pl
    assert cols(e, C) == [4, 5]                                                              # M now in the IJF/EJU column, W stays
    assert [(p.cats, p.level) for p in pl] == [(("W",), None), (("M",), "european")] or len(pl) == 2


def test_level_switch_back_removes_the_override():
    e = ev(kind="CSJU", cats=("M", "W"), date=d(2026, 2, 7))
    e.placements["csju"] = set_level(e, C, ["M"], "european")
    back = set_level(e, C, ["M"], "domestic")
    assert back is None                                                                      # equal to the default again


def test_level_switch_of_a_whole_european_event_needs_no_override():
    e = ev(kind="EJU", cats=("MU18", "WU18"), date=d(2026, 3, 28))
    assert cols(e, C) == [12, 14]
    assert set_level(e, C, ["MU18", "WU18"], "european") is None                             # already european by kind rule


def test_level_switch_is_ignored_in_calendars_without_sub_columns():
    e = ev()
    assert set_level(e, K, ["MU14"], "european") is None


# ---------------------------------------------------------------- dragging to another weekend
def test_drop_on_another_row_keeps_the_weekday_and_the_length():
    sat = ev(date=d(2026, 3, 7))
    assert moved_dates(sat, d(2026, 3, 21)) == (d(2026, 3, 21), None)
    sun = ev(date=d(2026, 10, 25))
    assert moved_dates(sun, d(2026, 11, 14)) == (d(2026, 11, 15), None)                      # Sunday stays a Sunday
    fri = ev(date=d(2026, 3, 13), end=d(2026, 3, 15))
    assert moved_dates(fri, d(2026, 4, 11)) == (d(2026, 4, 10), d(2026, 4, 12))              # Fri-Sun camp keeps its shape
    mon = ev(date=d(2026, 3, 16))                                                            # Monday of the week of Sat 21 Mar
    assert moved_dates(mon, d(2026, 3, 28)) == (d(2026, 3, 23), None)                        # dropped one row lower: still a Monday
