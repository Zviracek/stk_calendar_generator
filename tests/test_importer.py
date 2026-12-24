import datetime as dt
from tests.helpers import *

SPECS = load_all()
R26 = import_season(2026, SRC26, SPECS)
R25 = import_season(2025, SRC25, SPECS)
ev = lambda r, name: [e for e in r.events if e.name == name]

def test_counts_and_stale_records_are_reported_not_imported():
    assert R26.report["counts"] == {"ksju": 56, "csju": 33, "jcpl": 48}
    assert len(R26.report["stale"]) == 3 and all("2025" in s["record"] for s in R26.report["stale"])
    assert len(R25.report["stale"]) == 0 and len(R25.report["overrides"]) == 0     # 2025 files were consistent

def test_same_weekend_different_day_merges_and_is_flagged_harmless():
    (e,) = ev(R26, "ČP Brno")
    assert e.date == dt.date(2026, 9, 5)
    d = [x for x in R26.report["day_conflicts"] if x["event"] == "ČP Brno"][0]
    assert d["same_weekend"] is True

def test_kind_is_global_and_calendars_override_by_placement():
    (e,) = ev(R26, "Finále EXL")
    assert e.kind == "DL" and e.placements["csju"][0].style == "MCR" and e.placements["jcpl"][0].visible is False
    (e,) = ev(R26, "EC Teplice")
    assert e.kind == "EJUCZ" and not e.placements                  # K 'EJU' + C 'EJUCZ' -> one kind, no override needed

def test_memorial_has_two_parts_in_jcpl():
    (e,) = ev(R26, "Memorial Ing. Beneše")
    parts = e.placements["jcpl"]
    assert [p.style for p in parts] == ["JCPL", "CSJU"] and parts[1].cats == ("MU14", "WU14")

def test_tentative_comes_from_nep_origin():
    assert {e.name for e in R26.events if e.status == "tentative"} == {"Memorial Ing Radoše", "Předpokládaný termín KP"}
    assert all(e.kind == "PK" for e in R26.events if e.status == "tentative")

def test_possible_duplicates_are_listed_but_not_merged_until_confirmed():
    pairs = " | ".join(p["a"] + p["b"] for p in R26.report["possible_same"])
    assert "Pohár nadějí Olomouc" in pairs and "PO nadějí Prostějov" in pairs
    R = import_season(2026, SRC26, SPECS, aliases={"PO nadějí Prostějov": "Pohár nadějí Olomouc"})
    assert len(R.events) == len(R26.events) - 1 and not ev(R, "PO nadějí Prostějov")

def test_date_text_moves_from_names_into_real_dates():
    (lt,) = ev(R26, "LT Plasy")
    assert lt.date == dt.date(2026, 7, 25) and lt.end == dt.date(2026, 8, 1)          # two legacy records -> one event
    (n,) = ev(R26, "Nečtiny")
    assert (n.date, n.end) == (dt.date(2026, 5, 15), dt.date(2026, 5, 17))
    assert not [e for e in R26.events if "(" in e.name and ". " in e.name]            # no date text left in any name
    (sch,) = ev(R26, "Schromáždění delegátů ČSJU")
    assert sch.show_date and sch.date.weekday() == 5 and sch.legacy_name.endswith("(16. 5.)")

def test_name_date_wins_over_date_field_and_is_reported():
    c = R26.report["date_name_conflicts"]
    assert [x["name"] for x in c] == ["Minitrunaj (19. 6.)"] and c[0]["date_field"] == "2026-06-18"
    assert any(e.date == dt.date(2026, 6, 19) for e in ev(R26, "Minitrunaj"))

def test_conversion_can_be_switched_off_for_strict_parity():
    R = import_season(2026, SRC26, SPECS, convert_dates=False)
    assert ev(R, "LT Plasy (25. 7. -)") and not R.report["dates_converted"]

def test_every_calendar_event_is_either_shown_or_explicitly_hidden():
    for e in R26.events:
        for cal, parts in e.placements.items():
            assert parts and all(isinstance(p.visible, bool) for p in parts)
