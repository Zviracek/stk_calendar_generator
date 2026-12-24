import collections
import datetime as dt

import pytest

from core.bundled import ALIASES_2026, SRC25, SRC26
from core.importer import import_season
from core.model import CONFIRMED, Event, UNSCHEDULED, TENTATIVE
from core.presets import load_all
from core.recurrence import (default_rule, nearest_weekday, nth_weekday, propose)
from core.rollover import Pick, SeriesInfo, build_new_events, candidates, moved_last_year
from core.series import assign_series, match_score

d = dt.date


# ------------------------------------------------------------------ recurrence rules
def test_nearest_weekday_examples_from_the_plan():
    assert nearest_weekday(d(2025, 1, 25), 2026) == d(2026, 1, 24)
    assert nearest_weekday(d(2025, 12, 13), 2026) == d(2026, 12, 12)
    assert nearest_weekday(d(2026, 2, 7), 2027) == d(2027, 2, 6)


@pytest.mark.parametrize("src", [d(2026, 1, 1) + dt.timedelta(days=i) for i in range(0, 365, 7)] + [d(2026, 3, 1) + dt.timedelta(days=i) for i in range(7)])
def test_nearest_weekday_keeps_the_weekday_and_never_moves_more_than_3_days_from_month_day(src):
    t = nearest_weekday(src, 2027)
    assert t.weekday() == src.weekday() and abs((t - d(2027, src.month, src.day)).days) <= 3


def test_edge_cases_leap_day_year_boundary_and_friday_sunday_monday():
    assert nearest_weekday(d(2024, 2, 29), 2025) == d(2025, 2, 27)                      # Thursday nearest to 28 Feb
    assert nearest_weekday(d(2028, 2, 29), 2027).weekday() == d(2028, 2, 29).weekday()
    assert nearest_weekday(d(2026, 12, 31), 2027).year in (2027, 2028)                  # may spill over the year: caller validates
    for src in (d(2026, 4, 3), d(2026, 4, 5), d(2026, 4, 6)):                           # Fri, Sun, Mon
        assert nearest_weekday(src, 2027).weekday() == src.weekday()


def test_nth_weekday_and_fixed_date_and_multi_day_shift():
    assert nth_weekday(2027, 12, 5, 2) == d(2027, 12, 11)
    assert nth_weekday(2027, 2, 5, 5) == d(2027, 2, 27)                                  # no 5th Saturday -> the last one
    assert propose("nth_weekday_of_month", d(2026, 12, 12), None, 2027).start == d(2027, 12, 11)
    assert propose("fixed_date", d(2026, 5, 16), None, 2027).start == d(2027, 5, 16)
    assert propose("fixed_date", d(2024, 2, 29), None, 2025).start == d(2025, 2, 28)
    p = propose("nearest_weekday", d(2026, 7, 25), d(2026, 8, 1), 2027)
    assert (p.start, p.end) == (d(2027, 7, 24), d(2027, 7, 31))                          # range keeps its length
    assert propose("manual", d(2026, 7, 25), None, 2027).start is None


def test_same_as_series_follows_the_anchor():
    p = propose("same_as_series", d(2026, 5, 9), None, 2027, {"extra_weeks": 1}, anchor_start=d(2027, 5, 8), anchor_delta_days=0)
    assert p.start == d(2027, 5, 15)
    assert propose("same_as_series", d(2026, 5, 9), None, 2027, {}, anchor_start=None).start is None


def test_default_rules_by_kind():
    assert default_rule("MCR", ("M",)) == default_rule("DL", ("M",)) == default_rule("CSJU", ("M",)) == "manual"
    assert default_rule("PK", ("MU14",)) == "nearest_weekday" and default_rule("JC", ()) == "nearest_weekday"
    assert default_rule("PK", ("ost",)) == "manual"                                       # school holidays


# ------------------------------------------------------------------ series matching on the REAL data
@pytest.fixture(scope="module")
def two_seasons():
    specs = load_all()
    e25 = import_season(2025, SRC25, specs).events
    e26 = import_season(2026, SRC26, specs, aliases=ALIASES_2026).events
    for i, e in enumerate(e25):
        e.id = 1000 + i
    asg = assign_series({2025: e25, 2026: e26}, {})
    groups = collections.defaultdict(list)
    for e in e25 + e26:
        groups[asg[e.id]].append(e)
    return e25, e26, asg, groups


def test_round_numbers_never_match_each_other():
    a = Event(1, "I. L 1. kolo", d(2025, 5, 17), ("M",), "DL")
    b = Event(2, "I. L 2. kolo", d(2026, 5, 9), ("M",), "DL")
    c = Event(3, "I. L 1. kolo", d(2026, 6, 13), ("M",), "DL")
    assert match_score(a, b) == 0.0 and match_score(a, c) > 0


def test_series_matching_reproduces_the_plan_numbers(two_seasons):
    _, _, _, groups = two_seasons
    pairs = exact = within = 0
    for g in groups.values():
        a = sorted([x for x in g if x.date.year == 2025], key=lambda e: e.date)
        b = sorted([x for x in g if x.date.year == 2026], key=lambda e: e.date)
        for x, y in zip(a, b):
            pairs += 1
            gap = abs((y.date - nearest_weekday(x.date, 2026)).days)
            exact += gap == 0; within += gap <= 7
    assert pairs == 49                                                                    # plan 2.7: 49 matched events
    assert 0.33 <= exact / pairs <= 0.45 and 0.58 <= within / pairs <= 0.70               # plan 2.7: ~39% / ~63%


def test_series_are_one_to_one_per_season_except_real_multi_occurrence(two_seasons):
    _, _, asg, groups = two_seasons
    names = {frozenset(e.name for e in g) for g in groups.values() if len({e.name for e in g}) > 1}
    assert names == {frozenset({"EC Prague", "EO Prague"}), frozenset({"Pohár nadějí Olomouc", "Pohár nadějí Prostějov"})}
    kl = [g for g in groups.values() if g[0].name == "KL ML"]
    assert len(kl) == 1 and len([e for e in kl[0] if e.date.year == 2026]) == 2          # spring+autumn = ONE series, two occurrences
    mcr = [g for g in groups.values() if g[0].name == "MČR"]
    assert len(mcr) >= 4                                                                  # different categories = different series


def test_known_series_are_kept_and_only_new_events_get_assigned(two_seasons):
    e25, e26, asg, _ = two_seasons
    known = {e.id: 7 for e in e25}
    out = assign_series({2025: e25, 2026: e26}, known)
    assert not set(out) & set(known) and all(e.id in out for e in e26)
    assert any(v == 7 for v in out.values())                                              # 2026 events attach to the known series


def test_moved_last_year_flag():
    hist = [(2025, d(2025, 4, 12)), (2026, d(2026, 6, 13))]
    assert moved_last_year(hist, 2026) and not moved_last_year([(2025, d(2025, 1, 25)), (2026, d(2026, 1, 24))], 2026)


# ------------------------------------------------------------------ rollover planning (pure)
def _src():
    mk = lambda i, n, dt_, kind, ser, **kw: Event(i, n, dt_, ("MU14",), kind, series_id=ser, order=i, **kw)
    return [mk(1, "Veklá cena Sušice", d(2026, 4, 11), "PK", 1),
            mk(2, "ČP Brno", d(2026, 9, 5), "CSJU", 2),
            mk(3, "Camp", d(2026, 7, 25), "JCPL", 3, end=d(2026, 8, 1)),
            mk(4, "I. L 1. kolo", d(2026, 5, 9), "DL", 4),
            mk(5, "EXL 1. kolo", d(2026, 5, 9), "DL", 5)]


def _series():
    return {1: SeriesInfo(1, "VC", "PK", "nearest_weekday", {}), 2: SeriesInfo(2, "ČP", "CSJU", "manual", {}),
            3: SeriesInfo(3, "Camp", "JCPL", "nearest_weekday", {}), 4: SeriesInfo(4, "IL", "DL", "manual", {}),
            5: SeriesInfo(5, "EXL", "DL", "same_as_series", {"series_id": 4})}


def test_candidates_propose_by_rule_and_leave_manual_empty():
    rows = {r.source.id: r for r in candidates(_src(), _series(), set(), 2027, [])}
    assert rows[1].proposed == d(2027, 4, 10) and rows[3].proposed == d(2027, 7, 24) and rows[3].proposed_end == d(2027, 7, 31)
    assert rows[2].proposed is None and rows[2].manual
    assert rows[5].proposed is None and "zatím nemá termín" in rows[5].note               # anchor (I. L) is manual and not dated yet


def test_follower_uses_the_anchor_once_the_anchor_has_a_date_in_the_target_season():
    carried_il = Event(90, "I. L 1. kolo", d(2027, 5, 15), ("MU14",), "DL", series_id=4, carried_from_id=4, status=TENTATIVE)
    rows = {r.source.id: r for r in candidates(_src(), _series(), {4}, 2027, [carried_il])}
    assert 4 not in rows and rows[5].proposed == d(2027, 5, 15)                           # EXL follows I. L, same weekend


def test_rollover_is_repeatable_carried_events_are_not_offered_again():
    rows = {r.source.id: r for r in candidates(_src(), _series(), set(), 2027, [])}
    new, retire, err = build_new_events(rows, [Pick(1, d(2027, 4, 10)), Pick(2, None)], 2027)
    assert not err and [(n.source_id, n.status) for n in new] == [(1, TENTATIVE), (2, UNSCHEDULED)]
    again = {r.source.id for r in candidates(_src(), _series(), {1, 2}, 2027, [])}
    assert again == {3, 4, 5}


def test_build_new_events_validates_and_handles_retire_and_ranges():
    rows = {r.source.id: r for r in candidates(_src(), _series(), set(), 2027, [])}
    new, retire, err = build_new_events(rows, [Pick(1, d(2026, 4, 10)), Pick(3, d(2027, 7, 24)), Pick(4, retire=True), Pick(99, d(2027, 1, 1))], 2027, dated_status=CONFIRMED)
    assert len(err) == 2 and "není v roce 2027" in err[0] and "už není k převzetí" in err[1]
    assert [(n.name, n.date, n.end, n.status) for n in new] == [("Camp", d(2027, 7, 24), d(2027, 7, 31), CONFIRMED)]
    assert retire == [4]


def test_inactive_series_are_not_offered():
    s = _series(); s[1].active = False
    assert 1 not in {r.source.id for r in candidates(_src(), s, set(), 2027, [])}
