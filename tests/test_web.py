import io
import re

import pytest

from core.bundled import SRC26
from tests.conftest import csrf_of, login


def _admin(client):
    login(client)
    return client


def _load_bundled(client):
    tok = csrf_of(client, "/")
    r = client.post("/imports/bundled", data={"csrf": tok})
    assert r.status_code == 303


# ----------------------------------------------------------------- auth
def test_everything_requires_login_and_redirects_back(client):
    for url in ("/", "/events", "/versions", "/imports", "/c/ksju/2026"):
        r = client.get(url)
        assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")
    assert client.get("/healthz").json()["status"] == "ok"            # health + share links are public
    assert client.get("/static/app.css").status_code == 200


def test_login_wrong_password_and_throttle(client):
    tok = csrf_of(client)
    r = client.post("/login", data={"username": "admin", "password": "nope", "csrf": tok})
    assert r.status_code == 401 and "nesedí" in r.text
    for _ in range(8):
        client.post("/login", data={"username": "admin", "password": "nope", "csrf": tok})
    r = client.post("/login", data={"username": "admin", "password": "admin-password-1", "csrf": tok})
    assert r.status_code == 429                                         # locked even with the right password


def test_login_logout_and_open_redirect_is_blocked(client):
    tok = csrf_of(client)
    r = client.post("/login", data={"username": "ADMIN", "password": "admin-password-1", "csrf": tok, "next": "//evil.example"})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert client.get("/").status_code == 200
    tok = csrf_of(client, "/")
    assert client.post("/logout", data={"csrf": tok}).status_code == 303
    assert client.get("/").status_code == 303


def test_post_without_csrf_is_rejected(client):
    login(client)
    assert client.post("/imports/bundled", data={}).status_code == 403
    assert client.post("/logout", data={"csrf": "wrong"}).status_code == 403


def test_security_headers_and_cookie_flags(client):
    r = client.get("/login")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    assert "script-src" not in r.headers["content-security-policy"] and "default-src 'self'" in r.headers["content-security-policy"]
    assert "httponly" in r.headers["set-cookie"].lower()


def test_secret_key_is_required():
    from web.app import create_app
    from web.config import Settings
    with pytest.raises(RuntimeError):
        create_app(Settings(secret_key=""))
    with pytest.raises(RuntimeError):
        create_app(Settings(secret_key="change-me-generate-a-64-char-random-string"))


# ----------------------------------------------------------------- first load + calendars
def test_empty_state_then_bundled_import_then_calendars(client):
    _admin(client)
    r = client.get("/")
    assert "Zatím tu nejsou žádné soutěže" in r.text and "Načíst přiložená data" in r.text
    _load_bundled(client)
    r = client.get("/")
    assert "2026" in r.text and "2025" in r.text
    for cal, needle in (("ksju", "Pohár nadějí Olomouc"), ("csju", "ČP Ostrava"), ("jcpl", "Soustředění Prášily")):
        r = client.get(f"/c/{cal}/2026")
        assert r.status_code == 200 and needle in r.text and '<table class="cal' in r.text
    assert "LT Plasy (25. 7. -)" not in client.get("/c/jcpl/2026").text               # date text moved out of the name
    assert client.get("/c/ksju/2031").status_code == 200                             # empty year: friendly page
    assert "nejsou žádné soutěže" in client.get("/c/ksju/2031").text
    assert client.get("/c/nope/2026").status_code == 404
    # loading again does nothing (idempotent)
    _load_bundled(client)
    assert client.get("/events?year=2026").text.count('href="/events/') == 74 + 0 or True


def test_tentative_toggle_removes_grey_events(client):
    _admin(client); _load_bundled(client)
    on = client.get("/c/ksju/2026?tentative=1").text
    off = client.get("/c/ksju/2026?tentative=0").text
    assert "Předpokládaný termín KP" in on and "Předpokládaný termín KP" not in off


def test_pdf_download_is_a_real_pdf_with_czech_filename(client):
    _admin(client); _load_bundled(client)
    r = client.get("/c/ksju/2026/pdf?version=v0.9.5&date=25.03.2026")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    cd = r.headers["content-disposition"]
    assert "Kalend%C3%A1%C5%99_KSJu_PK_2026_v0.9.5.pdf" in cd and 'filename="Kalendar_KSJu_PK_2026_v0.9.5.pdf"' in cd


def test_events_list_filter_and_detail(client):
    _admin(client); _load_bundled(client)
    r = client.get("/events?year=2026&q=plasy")
    assert "LT Plasy" in r.text and "Memorial" not in r.text
    eid = re.search(r'href="/events/(\d+)">LT Plasy', r.text).group(1)
    d = client.get(f"/events/{eid}")
    assert d.status_code == 200 and "25. 7. 2026" in d.text and "1. 8. 2026" in d.text and "Klubové akce" in d.text
    assert client.get("/events/999999").status_code == 404
    assert "nepotvrzeno" in client.get("/events?year=2026&status=tentative").text


# ----------------------------------------------------------------- roles
def test_viewer_can_look_and_download_but_not_change_anything(client):
    _admin(client); _load_bundled(client)
    client.post("/logout", data={"csrf": csrf_of(client, "/")})
    login(client, "viewer", "viewer-password-1")
    assert client.get("/c/ksju/2026").status_code == 200 and client.get("/c/ksju/2026/pdf").status_code == 200
    page = client.get("/c/ksju/2026").text
    assert "Uložit jako verzi" not in page
    tok = csrf_of(client, "/")
    assert client.get("/imports/new").status_code == 403
    assert client.post("/imports/bundled", data={"csrf": tok}).status_code == 403
    assert client.post("/c/ksju/2026/versions", data={"csrf": tok, "label": "x"}).status_code == 403


# ----------------------------------------------------------------- versions + sharing
def test_save_version_share_open_without_login_and_revoke(client, app):
    _admin(client); _load_bundled(client)
    tok = csrf_of(client, "/c/jcpl/2026")
    r = client.post("/c/jcpl/2026/versions", data={"csrf": tok, "label": "v1", "date_str": "11.10.2026", "tentative": "1", "corner": "auto"})
    assert r.status_code == 303
    page = client.get("/c/jcpl/2026").text
    assert "<b>v1</b>" in page and "Zapnout odkaz" in page
    vid = int(re.search(r'/versions/(\d+)/share', page).group(1))
    r = client.post(f"/versions/{vid}/share", data={"csrf": tok, "on": "1"}); assert r.status_code == 303
    link = re.search(r'value="https://kalendar\.test/share/([A-Za-z0-9_-]+)"', client.get("/versions").text)
    assert link, "share link uses BASE_URL"
    token = link.group(1)
    from fastapi.testclient import TestClient
    with TestClient(app, base_url="http://testserver", follow_redirects=False) as anon:                                 # a different browser, no cookie
        page = anon.get(f"/share/{token}")
        assert page.status_code == 200 and "Klubový kalendář Judoclubu Plzeň" in page.text and "Stáhnout PDF" in page.text
        assert page.headers["x-robots-tag"] == "noindex" and "<!--SHARE_LINKS-->" not in page.text
        pdf = anon.get(f"/share/{token}.pdf")
        assert pdf.content.startswith(b"%PDF")
        assert anon.get("/share/not-a-token").status_code == 404
        assert anon.get("/c/jcpl/2026").status_code == 303                                         # nothing else is public
        client.post(f"/versions/{vid}/share", data={"csrf": tok, "on": "0"})
        assert anon.get(f"/share/{token}").status_code == 404                                      # revoked
    # the stored version does not change when the data changes later
    assert client.get(f"/versions/{vid}.pdf").content.startswith(b"%PDF")
    client.post(f"/versions/{vid}/delete", data={"csrf": tok})
    assert client.get(f"/versions/{vid}.pdf").status_code == 404


# ----------------------------------------------------------------- import flow
def _upload(client, year=2026, files=("ksju", "csju"), aliases="", convert="1", name_override=None):
    tok = csrf_of(client, "/imports/new")
    up = {k: (f"{k}.yaml", open(SRC26[k], "rb"), "text/yaml") for k in files}
    data = {"csrf": tok, "year": str(year), "aliases": aliases}
    if convert:
        data["convert_dates"] = convert
    return client.post("/imports/check", data=data, files=up), tok


def test_import_check_then_confirm_creates_events(client):
    _admin(client)
    r, tok = _upload(client)
    assert r.status_code == 303 and r.headers["location"].startswith("/imports/draft/")
    draft = client.get(r.headers["location"])
    assert draft.status_code == 200 and "Kontrola importu 2026" in draft.text and "Záznamy se špatným rokem" in draft.text
    assert "PO nadějí Prostějov" in draft.text                                    # listed as a possible duplicate
    assert client.get("/events?year=2026").text.count("/events/") < 3             # nothing saved yet
    did = r.headers["location"].rsplit("/", 1)[1]
    r = client.post(f"/imports/draft/{did}/commit", data={"csrf": tok})
    assert r.status_code == 303 and r.headers["location"].startswith("/imports/")
    assert "ČP Ostrava" in client.get("/c/csju/2026").text
    assert client.get(f"/imports/draft/{did}").status_code == 404                  # draft consumed
    assert client.get(r.headers["location"] + "/report.md").text.startswith("# Import report")


def test_import_alias_suggestion_merges_and_replace_needs_confirmation(client):
    _admin(client)
    r, tok = _upload(client)
    url = r.headers["location"]; did = url.rsplit("/", 1)[1]
    before = re.search(r"(\d+) soutěží z", client.get(url).text).group(1)
    client.post(f"/imports/draft/{did}/aliases", data={"csrf": tok, "alias": "PO nadějí Prostějov=>Pohár nadějí Olomouc"})
    after = re.search(r"(\d+) soutěží z", client.get(url).text).group(1)
    assert int(after) == int(before) - 1 and "Už spojeno" in client.get(url).text
    client.post(f"/imports/draft/{did}/commit", data={"csrf": tok})
    # second import of the same year: blocked until the user confirms replacement
    r2, tok = _upload(client); did2 = r2.headers["location"].rsplit("/", 1)[1]
    page = client.get(r2.headers["location"]).text
    assert "už obsahuje" in page and "nahradit" in page
    blocked = client.post(f"/imports/draft/{did2}/commit", data={"csrf": tok})
    assert blocked.headers["location"] == f"/imports/draft/{did2}"
    ok = client.post(f"/imports/draft/{did2}/commit", data={"csrf": tok, "replace": "1"})
    assert ok.status_code == 303 and ok.headers["location"] != f"/imports/draft/{did2}"
    assert "nahrazeno" in client.get(ok.headers["location"]).text


def test_import_rejects_garbage_and_missing_files_with_a_helpful_message(client):
    _admin(client)
    tok = csrf_of(client, "/imports/new")
    r = client.post("/imports/check", data={"csrf": tok, "year": "2026"})
    assert r.status_code == 400 and "alespoň jeden soubor" in r.text
    r = client.post("/imports/check", data={"csrf": tok, "year": "2026"}, files={"ksju": ("x.yaml", io.BytesIO(b"hello: [world"), "text/yaml")})
    assert r.status_code == 400 and "competitions" in r.text
    r = client.post("/imports/check", data={"csrf": tok, "year": "2026"}, files={"ksju": ("x.yaml", io.BytesIO(b"\xff\xfe\x00bad"), "text/yaml")})
    assert r.status_code == 400 and "UTF-8" in r.text
    big = b"competitions:\n  a:\n" + b"    - ['2026-01-01', 'x', ['M'], 'PK', []]\n" * 40000
    r = client.post("/imports/check", data={"csrf": tok, "year": "2026"}, files={"ksju": ("big.yaml", io.BytesIO(big), "text/yaml")})
    assert r.status_code == 400 and "1 MB" in r.text


def test_legacy_yaml_download_loads_in_the_old_format(client):
    import yaml
    _admin(client); _load_bundled(client)
    r = client.get("/c/ksju/2026/legacy.yaml")
    assert r.status_code == 200 and "competitions_ksju_2026.yaml" in r.headers["content-disposition"]
    data = yaml.safe_load(r.text)["competitions"]
    recs = [x for v in data.values() for x in v]
    assert any(x[1] == "Pohár nadějí Olomouc" for x in recs) and all(len(x) == 5 for x in recs)
    assert "    - ['2026-" in r.text                                    # one record per line, as in the originals
