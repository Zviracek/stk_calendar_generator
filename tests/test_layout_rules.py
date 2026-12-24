import datetime as dt
from core.model import Event, Part, CONFIRMED, TENTATIVE
from core.layout import build_grid, weekend_of, second_december_saturday, corner_text
from core.presets import load_calendar

def ev(i, name, date, cats, kind="PK", **kw):
    return Event(id=i, name=name, date=dt.date.fromisoformat(date), cats=tuple(cats), kind=kind, order=i, **kw)

def chips(grid, sat):
    r = [r for r in grid.rows if r.sat == dt.date.fromisoformat(sat)][0]
    return r.cells

def test_week_mapping_monday_goes_to_next_saturday():
    assert weekend_of(dt.date(2026, 10, 12)) == dt.date(2026, 10, 17)     # Monday
    assert weekend_of(dt.date(2026, 10, 17)) == dt.date(2026, 10, 17)     # Saturday
    assert weekend_of(dt.date(2026, 10, 18)) == dt.date(2026, 10, 17)     # Sunday

def test_season_rows_start_and_end():
    g = build_grid(load_calendar("ksju"), [], 2026)
    assert g.rows[0].sat == dt.date(2026, 1, 3) and g.rows[-1].sat == second_december_saturday(2026) == dt.date(2026, 12, 12)
    g = build_grid(load_calendar("ksju"), [ev(1, "Late", "2026-12-19", ["M"])], 2026)
    assert g.rows[-1].sat == dt.date(2026, 12, 19)

def test_stacked_chips_shrink_and_ost_is_white_and_smaller():
    s = load_calendar("ksju")
    g = build_grid(s, [ev(1, "A", "2026-05-02", ["M"]), ev(2, "B", "2026-05-02", ["M"], kind="JC"),
                       ev(3, "Info", "2026-05-09", ["ost"], kind="CSJU")], 2026, corner_mode="off")
    assert [c.size for c in chips(g, "2026-05-02")[3]] == [4, 4]
    c = chips(g, "2026-05-09")[16][0]
    assert c.bg == "#ffffff" and c.size == 4

def test_body_bold_only_in_u14_columns():
    s = load_calendar("ksju")
    g = build_grid(s, [ev(1, "Cup", "2026-05-02", ["MU14", "MU16"], tags=("Body",))], 2026, corner_mode="off")
    cells = chips(g, "2026-05-02")
    assert cells[11][0].bold and not cells[9][0].bold

def test_open_tag_is_red_in_csju_only():
    s = load_calendar("csju")
    g = build_grid(s, [ev(1, "EO", "2026-06-27", ["M"], kind="EJU", tags=("Open",))], 2026, corner_mode="off")
    assert chips(g, "2026-06-27")[4][0].fg == "#FF0000"          # european sub-column of 'M'

def test_tentative_is_grey_and_legend_flag():
    s = load_calendar("jcpl")
    g = build_grid(s, [ev(1, "X", "2026-05-02", ["M"], kind="JCPL", status=TENTATIVE)], 2026, corner_mode="off")
    assert chips(g, "2026-05-02")[3][0].bg == "#AAAAAA" and g.uses_tentative
    g2 = build_grid(s, [ev(1, "X", "2026-05-02", ["M"], kind="JCPL")], 2026, corner_mode="off")
    assert not g2.uses_tentative

def test_corner_date_rules():
    d = dt.date
    e = lambda **k: Event(id=1, name="x", date=k.pop("date"), cats=("M",), kind="PK", **k)
    assert corner_text(e(date=d(2026, 10, 24)), "auto") is None                       # plain Saturday
    assert corner_text(e(date=d(2026, 10, 25)), "auto") == "ne 25. 10."               # Sunday
    assert corner_text(e(date=d(2026, 7, 25), end=d(2026, 8, 1)), "auto") == "25. 7. – 1. 8."
    assert corner_text(e(date=d(2026, 2, 6), end=d(2026, 2, 8)), "auto") == "6. – 8. 2."
    assert corner_text(e(date=d(2026, 10, 24)), "always") == "so 24. 10."
    assert corner_text(e(date=d(2026, 10, 25)), "off") is None

def test_multi_day_event_appears_on_every_weekend_it_touches():
    s = load_calendar("jcpl")
    g = build_grid(s, [ev(1, "LT", "2026-07-25", ["M"], kind="JCPL", end=dt.date(2026, 8, 1))], 2026, corner_mode="auto")
    assert chips(g, "2026-07-25")[3][0].corner == "25. 7. – 1. 8." and chips(g, "2026-08-01")[3][0].corner == "25. 7. – 1. 8."

def test_merge_adjacent_identical_chips_jcpl_only():
    s = load_calendar("jcpl"); assert s.merge_adjacent
    g = build_grid(s, [ev(1, "Camp", "2026-05-16", ["MU18", "WU18", "MU16", "WU16"], kind="JCPL")], 2026, corner_mode="off")
    r = [r for r in g.rows if r.sat == dt.date(2026, 5, 16)][0]
    assert list(r.cells) == [7] and r.cells[7][0].colspan == 4 and r.covered == {8, 9, 10}
    k = load_calendar("ksju"); assert not k.merge_adjacent

def test_wrong_year_events_are_not_shown_and_nothing_crashes():
    g = build_grid(load_calendar("csju"), [ev(1, "Old", "2025-07-05", ["M"], kind="CSJU")], 2026)
    assert all(not r.cells for r in g.rows)

def test_missing_column_and_overflow_are_reported_as_data():
    s = load_calendar("csju")
    g = build_grid(s, [ev(1, "MU12 only", "2026-05-02", ["MU12"], kind="CSJU")], 2026)
    assert any(w.code == "no_column" for w in g.warnings)
    k = load_calendar("ksju")
    g = build_grid(k, [ev(1, "Velmi dlouhý název soutěže který se nevejde do buňky vůbec", "2026-05-02", ["M"])], 2026)
    assert any(w.code == "overflow" for w in g.warnings)

def test_more_than_two_in_a_cell_warns():
    k = load_calendar("ksju")
    g = build_grid(k, [ev(i, f"E{i}", "2026-05-02", ["M"]) for i in (1, 2, 3)], 2026)
    assert any(w.code == "many_in_cell" for w in g.warnings)

def test_csju_header_is_two_rows_with_spans_from_data():
    g = build_grid(load_calendar("csju"), [], 2026)
    assert len(g.header) == 2 and g.header[1][3:5] == ["CSJU", "IJF/EJU"]
    cols = {c.pos: c for c in g.spec.columns}
    assert cols[3].colspan == 2 and cols[4].covered and cols[15].rowspan == 2
    assert [c.pos for c in g.spec.columns if "ost" in c.cats] == [17]     # Appendix A item 7


def test_identical_stacks_in_adjacent_columns_are_joined_as_one_block():
    s = load_calendar("jcpl")
    evs = [ev(1, "Cup A", "2026-03-28", ["MU16", "WU16", "MU14", "WU14"], kind="JCPL"),
           ev(2, "Cup B", "2026-03-28", ["MU16", "WU16"], kind="JCPL")]
    g = build_grid(s, evs, 2026, corner_mode="off")
    r = [r for r in g.rows if r.sat == dt.date(2026, 3, 28)][0]
    assert [c.text for c in r.cells[9]] == ["Cup A", "Cup B"] and all(c.colspan == 2 for c in r.cells[9])   # MU16+WU16 stack joined
    assert [c.text for c in r.cells[11]] == ["Cup A"] and r.cells[11][0].colspan == 2                       # MU14+WU14 single joined
    assert r.covered == {10, 12}

def test_corner_goes_bottom_unless_it_would_touch_the_name():
    from core.layout import place_corner, Chip
    wide = lambda t, sz, b=False: len(t) * sz * 0.5
    short = Chip(1, "Camp", "#fff", "#000", False, 6, corner="ne 1. 2.")
    assert place_corner(short, 1, 54, wide) == ("bottom", 0.0)                     # one-line name: free band under it
    long2 = Chip(1, "Dlouhý název soutěže na dva řádky text", "#fff", "#000", False, 6, corner="25. 7. – 1. 8.")
    r = place_corner(long2, 1, 54, wide)
    assert r is None or r[0] in ("top", "bottom")
    jammed = Chip(1, "X" * 20, "#fff", "#000", False, 4, corner="so 28. 3.")
    assert place_corner(jammed, 2, 54, wide) is None                        # stacked cell, name fills the width

def test_collision_drops_the_corner_and_warns():
    s = load_calendar("ksju")
    wide = lambda t, sz, b=False: len(t) * sz * 0.5
    e1, e2 = ev(1, "X" * 20, "2026-10-25", ["M"]), ev(2, "Y", "2026-10-25", ["M"])
    g = build_grid(s, [e1, e2], 2026, measure=wide, corner_mode="auto")      # both on a Sunday -> corner wanted
    assert any(w.code == "corner_hidden" for w in g.warnings)
    chips = [r for r in g.rows if r.sat == dt.date(2026, 10, 24)][0].cells[3]
    assert chips[0].corner is None

def test_multi_day_event_chip_on_each_touched_weekend_with_full_range_in_corner():
    s = load_calendar("ksju")
    e = ev(1, "Camp", "2026-08-16", ["M"], end=dt.date(2026, 8, 22))         # Sunday .. next Saturday
    g = build_grid(s, [e], 2026)
    rows = [r for r in g.rows if r.cells]
    assert [r.sat for r in rows] == [dt.date(2026, 8, 15), dt.date(2026, 8, 22)]
    assert all(r.cells[3][0].corner == "16. – 22. 8." for r in rows)

def test_show_date_forces_corner_on_a_plain_saturday():
    s = load_calendar("ksju")
    g = build_grid(s, [ev(1, "Sch", "2026-05-16", ["ost"], kind="CSJU", show_date=True)], 2026)
    assert [r for r in g.rows if r.sat == dt.date(2026, 5, 16)][0].cells[16][0].corner == "so 16. 5."


def test_two_line_name_is_nudged_up_to_make_room_for_the_date():
    from core.layout import place_corner, Chip
    wide = lambda t, sz, b=False: len(t) * sz * 0.5
    two = Chip(1, "Soustředění<br/>Prášily dlouhé", "#fff", "#000", False, 6, corner="1. – 7. 2.")
    pos, shift = place_corner(two, 1, 54, wide)
    assert pos == "bottom" and 0 < shift <= 2.7
