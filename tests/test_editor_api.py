import re

import pytest

from tests.conftest import csrf_of, login

VIEW = {"cal": "ksju", "year": 2026, "tentative": True, "corner": "auto", "pending": True}


def _boot(client):
    login(client)
    tok = csrf_of(client, "/")
    client.post("/imports/bundled", data={"csrf": tok})
    page = client.get("/c/ksju/2026").text
    return re.search(r'id="editor"[^>]*data-csrf="([^"]+)"', page).group(1)


def _api(client, tok, method, url, body=None):
    return client.request(method, url, json=body, headers={"X-CSRF-Token": tok})


def test_calendar_page_exposes_the_editor_only_to_admins(client):
    login(client)
    client.post("/imports/bundled", data={"csrf": csrf_of(client, "/")})
    admin = client.get("/c/ksju/2026").text
    assert 'id="editor"' in admin and "editor.js" in admin and 'data-ev="' in admin and 'class="cal editable"' in admin
    assert 'data-sat="2026-01-24"' in admin and 'data-pos="3"' in admin and "data-colcats=" in admin
    client.post("/logout", data={"csrf": csrf_of(client, "/")})
    login(client, "viewer", "viewer-password-1")
    viewer = client.get("/c/ksju/2026").text
    assert 'id="editor"' not in viewer and "editor.js" not in viewer and 'class="cal editable"' not in viewer and 'data-ev="' in viewer


def test_api_requires_login_admin_and_csrf_and_answers_in_json(client):
    r = client.post("/api/view", json={"view": VIEW})
    assert r.status_code == 401 and r.json()["ok"] is False                      # not logged in: JSON, not a redirect
    tok = _boot(client)
    assert _api(client, "wrong", "POST", "/api/view", {"view": VIEW}).status_code == 403
    assert client.post("/api/view", json={"view": VIEW}).status_code == 403    # no header at all
    ok = _api(client, tok, "POST", "/api/view", {"view": VIEW}).json()
    assert ok["ok"] and ok["view"]["grid"].startswith('<table class="cal editable"') and ok["view"]["can_undo"] is False
    client.post("/logout", data={"csrf": csrf_of(client, "/")})
    login(client, "viewer", "viewer-password-1")
    vt = csrf_of(client, "/")
    assert client.post("/api/view", json={"view": VIEW}, headers={"X-CSRF-Token": vt}).status_code == 403


def test_create_patch_move_cats_level_bulk_undo_redo_over_http(client):
    tok = _boot(client)
    r = _api(client, tok, "POST", "/api/events", {"view": VIEW, "saturday": "2026-08-08", "cats": ["MU14", "WU14"], "name": "Letní turnaj", "kind": "PK", "status": "confirmed"}).json()
    eid = r["select"][0]
    assert 'data-ev="%d"' % eid in r["view"]["grid"] and r["view"]["can_undo"] and "Letní turnaj" in r["view"]["undo_label"]
    d = _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]
    assert d["cats"] == ["MU14", "WU14"] and d["date"] == "2026-08-08" and {c["key"] for c in d["calendars"]} == {"ksju", "csju", "jcpl"}
    assert _api(client, tok, "PATCH", f"/api/events/{eid}", {"view": VIEW, "changes": {"name": "Letní pohár", "tags": "Body, Open", "end_date": "2026-08-09"}}).json()["ok"]
    d = _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]
    assert (d["name"], d["tags"], d["end_date"]) == ("Letní pohár", ["Body", "Open"], "2026-08-09")
    m = _api(client, tok, "POST", f"/api/events/{eid}/move", {"view": VIEW, "saturday": "2026-08-22"}).json()
    assert _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["date"] == "2026-08-22"
    assert _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["end_date"] == "2026-08-23"       # range keeps its length
    c = _api(client, tok, "POST", f"/api/events/{eid}/cats", {"view": VIEW, "calendar": None, "add": ["U10"], "remove": ["WU14"]}).json()
    assert c["ok"] and _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["cats"] == ["MU14", "U10"]
    b = _api(client, tok, "POST", "/api/bulk", {"view": VIEW, "ids": [eid], "action": "kind", "value": "JC"}).json()
    assert b["ok"] and b["count"] == 1 and _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["kind"] == "JC"
    u = _api(client, tok, "POST", "/api/undo", {"view": VIEW}).json()
    assert u["ok"] and u["view"]["can_redo"] and _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["kind"] == "PK"
    rd = _api(client, tok, "POST", "/api/redo", {"view": VIEW}).json()
    assert rd["ok"] and not rd["view"]["can_redo"] and _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["kind"] == "JC"
    dup = _api(client, tok, "POST", f"/api/events/{eid}/duplicate", {"view": VIEW}).json()
    assert dup["select"][0] != eid
    assert _api(client, tok, "POST", f"/api/events/{eid}/delete", {"view": VIEW}).json()["ok"]
    assert _api(client, tok, "GET", f"/api/events/{eid}").status_code == 404


def test_level_switch_and_reset_over_http(client):
    tok = _boot(client)
    csju = {**VIEW, "cal": "csju"}
    page = client.get("/c/csju/2026").text
    eid = int(re.search(r'<div class="ev" data-ev="(\d+)"[^>]*><span class="t">ČP Praha', page).group(1))
    r = _api(client, tok, "POST", f"/api/events/{eid}/level", {"view": csju, "calendar": "csju", "cats": ["M"], "level": "european"}).json()
    assert r["ok"] and 'data-pos="4" data-cat="M" data-cats="M" data-level="european"' in r["view"]["grid"]
    cal = [c for c in _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["calendars"] if c["key"] == "csju"][0]
    assert cal["custom"] and cal["levelled"]
    r = _api(client, tok, "POST", f"/api/events/{eid}/reset", {"view": csju, "calendar": "csju"}).json()
    assert r["ok"] and not [c for c in _api(client, tok, "GET", f"/api/events/{eid}").json()["event"]["calendars"] if c["key"] == "csju"][0]["custom"]


def test_api_errors_are_json_with_czech_messages_and_do_not_change_data(client):
    tok = _boot(client)
    cases = [
        ("POST", "/api/events", {"view": VIEW, "saturday": "2026-08-08", "cats": [], "name": "X", "kind": "PK"}, "alespoň jednu"),
        ("POST", "/api/events", {"view": VIEW, "saturday": "2026-08-08", "cats": ["M"], "name": " ", "kind": "PK"}, "Název"),
        ("POST", "/api/events", {"view": VIEW, "saturday": "bad", "cats": ["M"], "name": "X", "kind": "PK"}, "Neplatné datum"),
        ("POST", "/api/events", {"view": VIEW, "saturday": "2026-08-08", "cats": ["M"], "name": "X", "kind": "ZZ"}, "druh"),
        ("POST", "/api/events/999999/move", {"view": VIEW, "saturday": "2026-08-08"}, "neexistuje"),
        ("PATCH", "/api/events/1", {"view": VIEW, "changes": {"cats": ["M"]}}, "nelze takto měnit"),
        ("POST", "/api/bulk", {"view": VIEW, "ids": [], "action": "delete"}, "Nic není vybráno"),
        ("POST", "/api/bulk", {"view": VIEW, "ids": [1], "action": "explode"}, "Neznámá"),
        ("POST", "/api/events/1/level", {"view": VIEW, "calendar": "ksju", "cats": ["M"], "level": "european"}, "nemá sloupce"),
        ("POST", "/api/undo", {"view": VIEW}, "Není co vracet"),
        ("POST", "/api/redo", {"view": VIEW}, "Není co opakovat"),
    ]
    for method, url, body, needle in cases:
        r = _api(client, tok, method, url, body)
        assert r.status_code in (400, 404, 409) and r.json()["ok"] is False and needle in r.json()["error"], (url, r.text[:200])
    assert _api(client, tok, "POST", "/api/view", {"view": VIEW}).json()["view"]["can_undo"] is False        # nothing was written
    assert _api(client, tok, "POST", "/api/view", "not json").status_code in (400, 422)


def test_grid_html_contract_for_the_editor(client):
    tok = _boot(client)
    g = _api(client, tok, "POST", "/api/view", {"view": {**VIEW, "cal": "csju"}}).json()["view"]["grid"]
    assert re.search(r'<tr data-sat="2026-01-03"', g) and 'data-level="domestic"' in g and 'data-level="european"' in g
    assert 'data-act="rm"' in g and 'data-act="addl"' in g and 'data-act="addr"' in g
    j = _api(client, tok, "POST", "/api/view", {"view": {**VIEW, "cal": "jcpl"}}).json()["view"]["grid"]
    assert re.search(r'<td class="c[^"]*" colspan="([2-9]|1\d)" data-pos', j)                              # merged chips keep a column span
