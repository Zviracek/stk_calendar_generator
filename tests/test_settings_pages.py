"""Settings, custom calendars and types, samples, version summaries and the grouped lists, through the web pages."""
import html
import re

import pytest
import sqlalchemy as sa

from tests.conftest import csrf_of, login
from core.presets import KINDS, load_all
from db import ops, repo, session as dbs
from db.models import CalendarRow, EventRow, KindRow, SeriesRow, VersionRow


def boot(client, seasons=(2025, 2026)):
    login(client)
    tok = csrf_of(client, "/imports/new")
    if seasons:
        assert client.post("/imports/bundled", data={"csrf": tok}).status_code == 303
    return tok


def fields(page: str, form_id: str = None) -> list:
    """What a browser would send for the (first / given) form on the page."""
    page = re.sub(r"<template.*?</template>", "", page, flags=re.S)
    m = re.search(r"<form[^>]*%s.*?</form>" % (f'id="{form_id}"' if form_id else 'method="post"'), page, re.S)
    out = []
    for t in re.finditer(r"<input([^>]*)>|<textarea([^>]*)>(.*?)</textarea>|<select([^>]*)>(.*?)</select>", m[0], re.S):
        attrs = t[1] or t[2] or t[4]
        name = re.search(r'name="([^"]+)"', attrs)
        if not name:
            continue
        if t[2]:
            v = t[3]
        elif t[4]:
            opts = re.findall(r'<option value="([^"]*)"([^>]*)>', t[5])
            v = next((o for o, a in opts if "selected" in a), opts[0][0])
        else:
            if "checkbox" in attrs and "checked" not in attrs:
                continue
            v = re.search(r'value="([^"]*)"', attrs); v = v[1] if v else ""
        out.append((name[1], html.unescape(v)))
    return out


def as_data(pairs: list) -> dict:
    d = {}
    for k, v in pairs:
        d.setdefault(k, []).append(v)
    return d


# ------------------------------------------------------------------ calendars
@pytest.mark.parametrize("key", ["ksju", "csju", "jcpl"])
def test_saving_an_untouched_settings_page_changes_nothing(client, key):
    boot(client, ())
    with dbs.session_scope() as s:
        before = repo.load_specs(s)[key]
    r = client.post(f"/settings/calendar/{key}", data=as_data(fields(client.get(f"/settings/calendar/{key}").text, "calform")))
    assert r.status_code == 303, re.findall(r'class="error"[^>]*>([^<]+)', r.text)
    with dbs.session_scope() as s:
        assert repo.load_specs(s)[key] == before


def test_edit_preview_undo_and_reset(client):
    tok = boot(client)
    data = as_data(fields(client.get("/settings/calendar/ksju").text, "calform"))
    i = data["st_key"].index("KSJU") if "KSJU" in data["st_key"] else 0
    data["st_bg"][i], data["title"] = "#123456", ["Upravený kalendář"]
    p = client.post("/settings/calendar/ksju/preview", data=data).json()
    assert p["ok"] and "#123456" in p["html"].lower() and p["events"] > 0
    assert client.post("/settings/calendar/ksju/preview.pdf", data=data).content[:4] == b"%PDF"
    assert "Upravený kalendář" not in client.get("/settings").text                     # a preview saves nothing
    assert client.post("/settings/calendar/ksju", data=data).status_code == 303
    assert "#123456" in client.get("/c/ksju/2026").text.lower() and "#123456" in client.get("/c/ksju/2025").text.lower()
    with dbs.session_scope() as s:
        lid = next(c for c in ops.recent_changes(s) if c.object_type == "calendar").id
    client.post(f"/changes/{lid}/undo", data={"csrf": tok})
    assert "Upravený kalendář" not in client.get("/settings").text
    client.post("/settings/calendar/ksju", data=data)
    client.post("/settings/calendar/ksju/reset", data={"csrf": tok})
    with dbs.session_scope() as s:
        assert repo.load_specs(s)["ksju"] == load_all()["ksju"]


def test_mistakes_are_explained_and_what_was_typed_stays(client):
    boot(client, ())
    data = as_data(fields(client.get("/settings/calendar/ksju").text, "calform"))
    data["col_cats"][0], data["title"] = "", ["Rozepsaný název"]
    r = client.post("/settings/calendar/ksju", data=data)
    assert r.status_code == 400 and "Rozepsaný název" in r.text and 'class="error"' in r.text
    data["st_label"].pop()                                                               # a broken form must not shift values between rows
    assert client.post("/settings/calendar/ksju", data=data).status_code == 400


def test_custom_calendar_from_creation_to_import_and_deletion(client):
    tok = boot(client, ())
    r = client.post("/settings/calendars/new", data={"csrf": tok, "source": "csju", "title": "Kalendář Moravy", "short_name": "MOR"})
    key = r.headers["location"].rsplit("/", 1)[1]
    assert f'name="{key}" type="file"' in client.get("/imports/new").text
    sample = client.get(f"/imports/sample/{key}.yaml?year=2027")
    assert sample.status_code == 200 and "attachment" in sample.headers["content-disposition"]
    r = client.post("/imports/check", data={"csrf": tok, "year": "2027", "convert_dates": "1"}, files={key: ("m.yaml", sample.content)})
    assert r.status_code == 303 and "/imports/draft/" in r.headers["location"], r.text[:300]
    assert client.post(r.headers["location"] + "/commit", data={"csrf": tok}).status_code == 303
    assert client.get(f"/c/{key}/2027").status_code == 200
    assert client.post(f"/c/{key}/2027/versions", data={"csrf": tok, "label": "v1"}).status_code == 303
    assert client.get(f"/c/{key}/2027/pdf").content[:4] == b"%PDF"
    r = client.post(f"/settings/calendar/{key}/delete", data={"csrf": tok})
    assert "má uložené verze" in client.get(r.headers["location"]).text                  # saved versions are never lost with the calendar
    with dbs.session_scope() as s:
        s.query(VersionRow).filter_by(calendar_key=key).delete()
    client.post(f"/settings/calendar/{key}/delete", data={"csrf": tok})
    assert "Kalendář Moravy" not in client.get("/settings").text
    with dbs.session_scope() as s:
        assert s.get(CalendarRow, key) is None and s.query(EventRow).count() > 0
        lid = next(c for c in ops.recent_changes(s) if c.object_type == "calendar").id
    client.post(f"/changes/{lid}/undo", data={"csrf": tok})
    assert client.get(f"/c/{key}/2027").status_code == 200


def test_original_calendars_cannot_be_deleted(client):
    tok = boot(client, ())
    client.post("/settings/calendar/csju/delete", data={"csrf": tok})
    with dbs.session_scope() as s:
        assert s.get(CalendarRow, "csju") is not None


@pytest.mark.parametrize("key", ["ksju", "csju", "jcpl"])
def test_every_sample_imports_without_edits(client, key):
    tok = boot(client, ())
    body = client.get(f"/imports/sample/{key}.yaml?year=2027").content
    r = client.post("/imports/check", data={"csrf": tok, "year": "2027", "convert_dates": "1"}, files={key: ("s.yaml", body)})
    assert not re.search(r"Neznámé druhy soutěží[^<]*<span class=\"count[^\"]*\">[1-9]", client.get(r.headers["location"]).text)
    client.post(r.headers["location"] + "/commit", data={"csrf": tok})
    with dbs.session_scope() as s:
        assert s.query(EventRow).count() >= 5


# ------------------------------------------------------------------ competition types
def test_own_type_shows_in_the_chosen_calendar_and_can_be_deleted_only_when_unused(client):
    tok = boot(client, ())
    r = client.post("/settings/kind/new", data={"csrf": tok, "label": "Školní liga", "color": "#8e7cc3", "style_ksju": "new", "style_csju": "", "style_jcpl": ""})
    assert r.status_code == 303, r.text
    with dbs.session_scope() as s:
        key = next(k for k, x in repo.load_kinds(s).items() if x.label == "Školní liga")
        specs = repo.load_specs(s)
        assert specs["ksju"].kind_rules[key].visible and not (specs["csju"].kind_rules.get(key) and specs["csju"].kind_rules[key].visible)
    f = as_data(fields(client.get("/events/new?year=2027").text))
    f |= {"name": ["ŠL Praha"], "date": ["2027-03-06"], "kind": [key], "cats": ["MU12"]}
    assert client.post("/events/new", data=f).status_code == 303
    page = client.get("/events?year=2027&group=kind").text
    assert "Školní liga" in page and "--k:#8e7cc3" in page.lower() and "ŠL Praha" in client.get("/c/ksju/2027").text
    client.post(f"/settings/kind/{key}/delete", data={"csrf": tok})
    with dbs.session_scope() as s:
        assert s.get(KindRow, key) is not None
        s.query(EventRow).delete()
    client.post(f"/settings/kind/{key}/delete", data={"csrf": tok})
    with dbs.session_scope() as s:
        assert s.get(KindRow, key) is None


# ------------------------------------------------------------------ permissions
def test_viewer_sees_no_settings_and_cannot_change_series(client):
    boot(client); client.cookies.clear()
    login(client, "viewer", "viewer-password-1")
    tok = csrf_of(client, "/events?year=2026")
    assert "/settings" not in client.get("/series").text
    for url in ("/settings", "/settings/calendar/ksju", "/settings/kind/PK", "/series/check"):
        assert client.get(url).status_code == 403, url
    for url in ("/settings/calendar/ksju", "/settings/calendar/ksju/preview", "/settings/calendar/ksju/reset", "/settings/calendars/new", "/settings/kind/PK",
                "/settings/kind/PK/delete", "/series/merge", "/series/check", "/series/1/move", "/series/1/delete"):
        assert client.post(url, data={"csrf": tok}).status_code == 403, url
    assert client.get("/imports/sample/ksju.yaml").status_code == 200


def test_changes_need_the_csrf_token(client):
    boot(client, ())
    for url in ("/settings/calendar/ksju", "/settings/calendars/new", "/settings/kind/new", "/series/merge", "/series/check"):
        assert client.post(url, data={"csrf": "wrong"}).status_code in (400, 403), url


# ------------------------------------------------------------------ series pages
def test_check_page_applies_only_what_is_ticked(client):
    tok = boot(client)
    page = client.get("/series/check").text
    ids = re.findall(r'name="group" value="([\d,]+)"', page)
    assert ids and "checked" not in "".join(re.findall(r'<input type="checkbox"[^>]*>', page))
    with dbs.session_scope() as s:
        before = s.query(SeriesRow).count()
    r = client.post("/series/check", data={"csrf": tok, "group": ids[:1]})
    assert r.status_code == 303
    with dbs.session_scope() as s:
        assert s.query(SeriesRow).count() == before + 1
    assert "už mezitím sérii má" in client.get(client.post("/series/check", data={"csrf": tok, "group": ids[:1]}).headers["location"]).text


def test_split_and_merge_on_the_pages(client):
    tok = boot(client)
    with dbs.session_scope() as s:
        sid = next(r.id for r in s.query(SeriesRow) if s.query(EventRow).filter_by(series_id=r.id).count() == 2)
        eids = [e.id for e in s.query(EventRow).filter_by(series_id=sid)]
    client.post(f"/series/{sid}/move", data={"csrf": tok, "eid": eids[0], "to": "new"})
    with dbs.session_scope() as s:
        new = s.get(EventRow, eids[0]).series_id
        assert new != sid
    assert f"/events/{eids[0]}" in client.get(f"/series/{new}").text
    client.post("/series/merge", data={"csrf": tok, "sid": [sid, new]})
    with dbs.session_scope() as s:
        assert s.get(EventRow, eids[0]).series_id == s.get(EventRow, eids[1]).series_id


# ------------------------------------------------------------------ lists
def test_lists_are_grouped_filtered_and_coloured(client):
    boot(client)
    month = client.get("/events?year=2026").text
    assert month.count('<tbody class="grp"') >= 10 and "Leden" in month and "--k:" in month
    by_kind = client.get("/events?year=2026&group=kind").text
    heads = re.findall(r'data-grp="events:([^"]+)"', by_kind)
    assert "MCR" in heads and len(heads) == len(set(heads))
    only = client.get("/events?year=2026&kind=MCR").text
    n = int(re.search(r">(\d+) soutěží</p>", only)[1])
    assert 0 < n < int(re.search(r">(\d+) soutěží</p>", month)[1])
    assert client.get("/plan?year=2026").status_code == client.get("/series?kind=MCR").status_code == 200


# ------------------------------------------------------------------ versions
def test_version_summary_on_the_list_and_on_the_shared_page(client):
    tok = boot(client)
    save = lambda label: client.post("/c/ksju/2026/versions", data={"csrf": tok, "label": label})
    save("1")
    with dbs.session_scope() as s:
        s.query(EventRow).filter(EventRow.name == "KL ML", EventRow.season == 2026).first().name = "KL <b>Nová</b>"
    save("2")
    page = client.get("/versions").text
    assert "první verze" in page and "proti 1" in page
    with dbs.session_scope() as s:
        v = s.query(VersionRow).filter_by(label="2").one()
        tok2, lines = repo.set_share(s, v.id, True), v.changes["lines"]
    assert lines
    shared = client.get(f"/share/{tok2}")
    assert "Změny proti verzi 1" in shared.text and "<b>Nová</b>" not in shared.text and "&lt;b&gt;Nová" in shared.text


def test_version_saved_before_the_upgrade_has_nothing_to_compare(client):
    tok = boot(client)
    client.post("/c/ksju/2026/versions", data={"csrf": tok, "label": "stará"})
    with dbs.session_scope() as s:
        s.query(VersionRow).update({"snapshot": sa.null()})
    client.post("/c/ksju/2026/versions", data={"csrf": tok, "label": "nová"})
    assert "není s čím porovnat" in client.get("/versions").text


# ------------------------------------------------------------------ rollover page
def test_ending_a_competition_counts_without_ticking_the_row(client):
    tok = boot(client)
    page = client.get("/rollover?src=2026&dst=2027").text
    a, b = re.findall(r'name="retire_(\d+)"', page)[:2]
    assert "data-anchor=" in page or "same_as_series" not in page
    r = client.post("/rollover/check", data={"csrf": tok, "src": "2026", "dst": "2027", f"retire_{a}": "skip", f"retire_{b}": "1"})
    draft = client.get(r.headers["location"]).text
    assert "V roce 2027 se nekoná" in draft and "Ukončené série" in draft
    client.post(r.headers["location"] + "/commit", data={"csrf": tok})
    left = re.findall(r'name="retire_(\d+)"', client.get("/rollover?src=2026&dst=2027").text)
    assert a not in left and b not in left


# ------------------------------------------------------------------ migration
def test_migration_keeps_live_calendars_and_adds_types(pg_url):
    import os
    from alembic import command
    from alembic.config import Config
    root = os.path.dirname(os.path.dirname(__file__))
    admin = sa.create_engine(pg_url, isolation_level="AUTOCOMMIT")
    base = sa.engine.make_url(pg_url)
    name = f"{base.database}_mig"
    with admin.connect() as c:
        c.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}"')); c.execute(sa.text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name).render_as_string(hide_password=False)
    old, cwd = os.environ.get("DATABASE_URL"), os.getcwd()
    os.environ["DATABASE_URL"] = url; os.chdir(root)
    try:
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "0002")
        e = sa.create_engine(url)
        with e.begin() as c:
            c.execute(sa.text("INSERT INTO calendars(key,title,short_name,position,config) VALUES ('ksju','K','K',0,'{}')"))
        command.upgrade(cfg, "head")
        with e.connect() as c:
            assert c.execute(sa.text("select builtin, accent from calendars")).one()[0] is True
        dbs.reset(url)
        with dbs.session_scope() as s:
            repo.seed_calendars(s)
            assert set(KINDS) <= set(repo.load_kinds(s))
        dbs.reset()
        command.downgrade(cfg, "0002")
        e.dispose()
    finally:
        os.chdir(cwd)
        if old: os.environ["DATABASE_URL"] = old
        dbs.reset()
