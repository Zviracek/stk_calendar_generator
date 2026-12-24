import re
import shutil
import subprocess

import pytest

from tests.conftest import csrf_of, login

KINDS_ALL = ["ksju", "csju", "jcpl"]


def _boot(client):
    login(client)
    tok = csrf_of(client, "/")
    client.post("/imports/bundled", data={"csrf": tok})
    return tok


def _form(client, **kw):
    base = {"csrf": csrf_of(client, "/events/new?year=2027"), "name": "Jarní turnaj", "kind": "PK", "status": "confirmed", "date": "2027-03-06",
            "end_date": "", "season": "2027", "tags": "", "note": "", "cal_ksju": "default", "cal_csju": "default", "cal_jcpl": "default", "level_csju": "domestic"}
    base.update(kw)
    return base


def _post(client, url, data, **kw):
    return client.post(url, data=data, **kw)


# ----------------------------------------------------------------- event form
def test_create_edit_duplicate_delete_and_undo_through_the_ui(client):
    _boot(client)
    page = client.get("/events/new?year=2027")
    assert page.status_code == 200 and 'name="cats"' in page.text and "V kalendářích" in page.text
    r = _post(client, "/events/new", {**_form(client), "cats": ["MU14", "WU14"]})
    assert r.status_code == 303
    eid = int(r.headers["location"].rsplit("/", 1)[1])
    assert "Jarní turnaj" in client.get("/c/ksju/2027").text                                  # PK kind is shown in KSJu by default
    assert "Jarní turnaj" not in client.get("/c/csju/2027").text                              # ...and not in ČSJU
    # edit: new date + hide in KSJu + show in JCPL as club event
    r = _post(client, f"/events/{eid}/edit", {**_form(client), "cats": ["MU14"], "date": "2027-03-13", "cal_ksju": "hide", "cal_jcpl": "style:TUR"})
    assert r.status_code == 303
    assert "Jarní turnaj" not in client.get("/c/ksju/2027").text and "Jarní turnaj" in client.get("/c/jcpl/2027").text
    form = client.get(f"/events/{eid}/edit").text
    assert re.search(r'<option value="hide" selected>', form) and 'value="style:TUR" selected' in form        # choices round-trip
    # duplicate -> opens the copy's edit form
    d = _post(client, f"/events/{eid}/duplicate", {"csrf": csrf_of(client, f"/events/{eid}")})
    assert d.status_code == 303 and d.headers["location"].endswith("/edit") and d.headers["location"] != f"/events/{eid}/edit"
    # delete, then undo from the change log
    assert _post(client, f"/events/{eid}/delete", {"csrf": csrf_of(client, f"/events/{eid}")}).status_code == 303
    assert client.get(f"/events/{eid}").status_code == 404
    log = client.get("/changes").text
    assert "Smazána soutěž" in log and "Zkopírována" in log
    lid = int(re.search(r'/changes/(\d+)/undo"[^>]*>\s*<input[^>]*>\s*<button[^>]*>Vrátit zpět', log).group(1))
    assert _post(client, f"/changes/{lid}/undo", {"csrf": csrf_of(client, "/changes")}).status_code == 303
    assert client.get(f"/events/{eid}").status_code == 200


def test_form_validation_keeps_what_you_typed(client):
    _boot(client)
    r = _post(client, "/events/new", {**_form(client), "cats": [], "name": "Bez kategorie"})
    assert r.status_code == 400 and "alespoň jednu kategorii" in r.text and 'value="Bez kategorie"' in r.text
    r = _post(client, "/events/new", {**_form(client), "cats": ["M"], "date": "", "status": "confirmed"})
    assert r.status_code == 400 and "Doplňte datum" in r.text
    r = _post(client, "/events/new", {**_form(client), "cats": ["M"], "end_date": "2027-03-01"})
    assert r.status_code == 400 and "před jejím začátkem" in r.text
    assert _post(client, "/events/new", {**_form(client), "cats": ["M"], "csrf": "bad"}).status_code == 403


def test_unscheduled_event_shows_only_a_note_in_the_calendar(client):
    _boot(client)
    r = _post(client, "/events/new", {**_form(client), "cats": ["M", "W"], "name": "Finále", "kind": "DL", "status": "unscheduled", "date": "", "season": "2027"})
    assert r.status_code == 303
    page = client.get("/c/csju/2027").text
    assert "Termín bude upřesněn" in page and "Finále" in page and 'class="pending"' not in page.split("<table")[0]
    assert "Termín bude upřesněn" not in client.get("/c/csju/2027?pending=0").text
    assert "bez termínu" in client.get("/events?year=2027&status=unscheduled").text


def test_viewer_cannot_use_any_editing_route_but_can_read_the_new_pages(client):
    _boot(client)
    client.post("/logout", data={"csrf": csrf_of(client, "/")})
    login(client, "viewer", "viewer-password-1")
    tok = csrf_of(client, "/")
    for url in ("/events/new", "/rollover"):
        assert client.get(url).status_code == 403
    for url, data in (("/events/new", {}), ("/plan/schedule", {}), ("/plan/confirm", {}), ("/rollover/check", {}), ("/series/1", {}), ("/changes/1/undo", {})):
        assert client.post(url, data={"csrf": tok, **data}).status_code == 403, url
    for url in ("/plan", "/series", "/changes", "/events/1"):
        assert client.get(url).status_code == 200, url
    assert "Upravit" not in client.get("/events/1").text and 'action="/series/' not in client.get("/series").text


# ----------------------------------------------------------------- rollover wizard (real data, in batches)
def _wizard_rows(html):
    ids = re.findall(r'name="pick" value="(\d+)"', html)
    dates = {i: (re.search(rf'name="date_{i}" value="([^"]*)"', html).group(1)) for i in ids}
    return ids, dates


def test_rollover_wizard_batches_preview_commit_and_pending_note(client):
    tok = _boot(client)
    page = client.get("/rollover?src=2026&dst=2027")
    assert page.status_code == 200 and "Převzetí sezóny 2026 → 2027" in page.text and "Už převzato: <b>0</b> z 74" in page.text
    ids, dates = _wizard_rows(page.text)
    assert len(ids) == 74
    dated = [i for i in ids if dates[i]]
    manual = [i for i in ids if not dates[i]]
    assert dated and manual and "stejný den v týdnu" in page.text and "vždy zadat ručně" in page.text
    # ---- batch 1: only the regional ones (those with a proposed date)
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": dated, "dated_status": "tentative", **{f"date_{i}": dates[i] for i in dated}})
    assert r.status_code == 303 and "/rollover/draft/" in r.headers["location"]
    draft = client.get(r.headers["location"])
    assert draft.status_code == 200 and f"Vznikne {len(dated)} soutěží" in draft.text and "Zatím se nic neuložilo" in draft.text
    assert client.get("/events?year=2027").text.count('href="/events/') < 5                    # nothing written yet
    r2 = _post(client, r.headers["location"] + "/commit", {"csrf": tok})
    assert r2.status_code == 303 and r2.headers["location"] == "/plan?year=2027"
    ev = client.get("/events?year=2027").text
    assert ev.count("nepotvrzeno</span>") == len(dated) and "Veklá cena Sušice" in ev           # predicted = tentative (grey)
    assert "KSJu PK" in client.get("/c/ksju/2027").text
    # ---- batch 2 (later): only what is left is offered
    page2 = client.get("/rollover?src=2026&dst=2027")
    ids2, dates2 = _wizard_rows(page2.text)
    assert sorted(ids2) == sorted(manual) and f"Už převzato: <b>{len(dated)}</b> z 74" in page2.text
    known = manual[0]
    data = {"csrf": tok, "src": "2026", "dst": "2027", "pick": manual, "dated_status": "confirmed", **{f"date_{i}": "" for i in manual}}
    data[f"date_{known}"] = "2027-06-05"
    r = _post(client, "/rollover/check", data)
    assert _post(client, r.headers["location"] + "/commit", {"csrf": tok}).status_code == 303
    plan = client.get("/plan?year=2027").text
    assert f"Bez termínu <span" in plan and f'<span class="count warn">{len(manual) - 1}</span>' in plan
    assert "Termín bude upřesněn" in client.get("/c/csju/2027").text                           # footnote for the federation placeholders
    assert client.get("/rollover?src=2026&dst=2027").text.count('name="pick"') == 0 and "Není co přebírat" in client.get("/rollover?src=2026&dst=2027").text
    # ---- saved version keeps the note
    _post(client, "/c/csju/2027/versions", {"csrf": tok, "label": "v0.1", "date_str": "1.1.2027", "tentative": "1", "corner": "auto", "pending": "1"})
    vid = re.search(r"/versions/(\d+)\.pdf", client.get("/versions").text).group(1)
    _post(client, f"/versions/{vid}/share", {"csrf": tok, "on": "1"})
    tokn = re.search(r"/share/([A-Za-z0-9_-]+)\"", client.get("/versions").text).group(1)
    assert "Termín bude upřesněn" in client.get(f"/share/{tokn}").text


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler not installed")
def test_pdf_footnote_lists_pending_series(client, tmp_path):
    tok = _boot(client)
    ids, dates = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    manual = [i for i in ids if not dates[i]]
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": manual, "dated_status": "tentative", **{f"date_{i}": "" for i in manual}})
    _post(client, r.headers["location"] + "/commit", {"csrf": tok})
    pdf = client.get("/c/csju/2027/pdf?version=v0&date=1.1.2027").content
    (tmp_path / "a.pdf").write_bytes(pdf)
    txt = subprocess.run(["pdftotext", "-layout", str(tmp_path / "a.pdf"), "-"], capture_output=True, text=True).stdout
    assert "Termín bude upřesněn:" in txt and "ČP Ostrava" in txt
    pdf2 = client.get("/c/csju/2027/pdf?version=v0&date=1.1.2027&pending=0").content
    (tmp_path / "b.pdf").write_bytes(pdf2)
    assert "Termín bude upřesněn" not in subprocess.run(["pdftotext", str(tmp_path / "b.pdf"), "-"], capture_output=True, text=True).stdout


def test_wizard_rejects_wrong_year_empty_selection_and_supports_retire(client):
    tok = _boot(client)
    ids, dates = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    i = [x for x in ids if dates[x]][0]
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": [i], f"date_{i}": "2026-04-11"})
    assert r.status_code == 303 and r.headers["location"].startswith("/rollover?")
    assert "není v roce 2027" in client.get(r.headers["location"]).text
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027"})
    assert "Nic nevybráno" in client.get(r.headers["location"]).text
    # retire one competition: it disappears from the offer without being carried
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": [i], f"date_{i}": dates[i], f"retire_{i}": "1"})
    assert "Ukončené série" in client.get(r.headers["location"]).text
    _post(client, r.headers["location"] + "/commit", {"csrf": tok})
    left, _ = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    assert i not in left and len(left) == 73
    assert client.get("/events?year=2027").text.count('href="/events/') < 3                  # retired = nothing created


def test_rollover_batch_can_be_undone_in_one_click_from_the_change_log(client):
    tok = _boot(client)
    ids, dates = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    pick = [i for i in ids if dates[i]][:6]
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": pick, "dated_status": "tentative", **{f"date_{i}": dates[i] for i in pick}})
    _post(client, r.headers["location"] + "/commit", {"csrf": tok})
    log = client.get("/changes").text
    m = re.search(r'name="batch" value="([^"]+)"><button[^>]*>Vrátit celou dávku \((\d+)\)', log)
    assert m and int(m.group(2)) >= 6                                                  # 6 competitions + series for those that had none
    lid = re.search(r'/changes/(\d+)/undo"[^>]*>\s*<input[^>]*>\s*<input type="hidden" name="batch"', log).group(1)
    assert _post(client, f"/changes/{lid}/undo", {"csrf": tok, "batch": m.group(1)}).status_code == 303
    assert client.get("/events?year=2027").text.count('href="/events/') < 3
    assert len(_wizard_rows(client.get("/rollover?src=2026&dst=2027").text)[0]) == 74       # everything offered again


# ----------------------------------------------------------------- planning inbox
def test_plan_schedule_confirm_and_move(client):
    tok = _boot(client)
    ids, dates = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    cp = [i for i in ids if not dates[i]][:2]
    dated = [i for i in ids if dates[i]][:2]
    r = _post(client, "/rollover/check", {"csrf": tok, "src": "2026", "dst": "2027", "pick": cp + dated, "dated_status": "tentative", **{f"date_{i}": dates[i] for i in cp + dated}})
    _post(client, r.headers["location"] + "/commit", {"csrf": tok})
    plan = client.get("/plan?year=2027").text
    un = re.findall(r'name="ids" value="(\d+)"', plan.split("K potvrzení")[0])
    tent = re.findall(r'name="ids" value="(\d+)"', plan.split("K potvrzení")[1])
    assert len(un) == 2 and len(tent) == 2
    # schedule one placeholder; reject a date of another year; leave the other empty
    r = _post(client, "/plan/schedule", {"csrf": tok, "year": "2027", "ids": un, f"date_{un[0]}": "2027-03-20", f"status_{un[0]}": "confirmed", f"date_{un[1]}": "2026-03-20"})
    assert "není v roce 2027" in client.get(r.headers["location"]).text
    assert re.search(r'Bez termínu <span class="count warn">1</span>', client.get("/plan?year=2027").text)
    # move one tentative by a week and confirm the other
    old = re.search(rf'name="orig_{tent[0]}" value="([^"]+)"', client.get("/plan?year=2027").text).group(1)
    r = _post(client, "/plan/confirm", {"csrf": tok, "year": "2027", "action": "confirm", "ids": tent, "confirm": [tent[1]], f"orig_{tent[0]}": old, f"date_{tent[0]}": "2027-04-17",
                                        f"orig_{tent[1]}": "x", f"date_{tent[1]}": "x"})
    p = client.get("/plan?year=2027").text
    assert re.search(r'K potvrzení <span class="count">1</span>', p) and "2027-04-17" in p                   # one confirmed, one moved but still tentative
    log = client.get("/changes").text
    assert "stav nepotvrzeno → potvrzeno" in log and "stav bez termínu → potvrzeno" in log and "termín" in log


# ----------------------------------------------------------------- series
def test_series_rule_editing_and_follow_rule_validation(client):
    tok = _boot(client)
    page = client.get("/series?q=EXL")
    sid = int(re.search(r'action="/series/(\d+)"', page.text).group(1))
    il = client.get("/series?q=I.%20L%201").text
    anchor = int(re.search(r'action="/series/(\d+)"', il).group(1))
    r = _post(client, f"/series/{sid}", {"csrf": tok, "rule": "same_as_series", "anchor": str(sid), "extra_weeks": "0", "active": "1"})
    assert "jinou existující sérii" in client.get("/series").text or "jinou" in client.get(r.headers["location"]).text
    r = _post(client, f"/series/{sid}", {"csrf": tok, "rule": "same_as_series", "anchor": str(anchor), "extra_weeks": "0", "active": "1", "name": "EXL 1. kolo", "next": "/series?q=EXL"})
    assert "Série je uložená" in client.get(r.headers["location"]).text
    # now the wizard proposes EXL 1. kolo from I. L 1. kolo once that one has a date
    ids, dates = _wizard_rows(client.get("/rollover?src=2026&dst=2027").text)
    assert "podle: I. L 1. kolo" in client.get("/rollover?src=2026&dst=2027").text
    bad = _post(client, f"/series/{sid}", {"csrf": tok, "rule": "fixed_date", "fix_month": "2", "fix_day": "31", "active": "1"})
    assert "Neplatná hodnota" in client.get(bad.headers["location"]).text
