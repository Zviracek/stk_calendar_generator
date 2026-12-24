"""DB tests run against a REAL PostgreSQL 16 (embedded via pgserver) unless TEST_DATABASE_URL points elsewhere."""
import os
import re
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session")
def pg_url():
    url = os.environ.get("TEST_DATABASE_URL")
    srv = None
    if not url:
        import pgserver
        srv = pgserver.get_server(tempfile.mkdtemp(prefix="judo_pg_"))
        url = srv.get_uri()
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    yield url
    if srv:
        srv.cleanup()


@pytest.fixture(scope="session")
def migrated(pg_url):
    from alembic import command
    from alembic.config import Config
    os.environ["DATABASE_URL"] = pg_url
    cwd = os.getcwd(); os.chdir(ROOT)
    try:
        command.upgrade(Config(os.path.join(ROOT, "alembic.ini")), "head")
    finally:
        os.chdir(cwd)
    return pg_url


@pytest.fixture()
def db(migrated):
    """Clean database with calendars seeded and two users: admin / viewer."""
    from sqlalchemy import text
    from db import repo, session as dbs
    from db.auth import hash_password
    from db.models import User
    dbs.reset(migrated)
    with dbs.session_scope() as s:
        s.execute(text("TRUNCATE users, calendars, event_kinds, series, change_log, events, placements, imports, import_drafts, calendar_versions RESTART IDENTITY CASCADE"))
        repo.seed_calendars(s)
        s.add(User(username="admin", password_hash=hash_password("admin-password-1"), is_admin=True))
        s.add(User(username="viewer", password_hash=hash_password("viewer-password-1"), is_admin=False))
    yield migrated
    dbs.reset()


@pytest.fixture()
def app(db):
    from web.app import create_app
    from web.config import Settings
    return create_app(Settings(secret_key="t" * 40, base_url="https://kalendar.test", cookie_secure="0"))


@pytest.fixture()
def client(app):
    from fastapi.testclient import TestClient
    with TestClient(app, follow_redirects=False, base_url="http://testserver") as c:
        yield c


def csrf_of(client, url="/login") -> str:
    html = client.get(url).text
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, f"no csrf field on {url}"
    return m.group(1)


def login(client, user="admin", password="admin-password-1"):
    tok = csrf_of(client, "/login")
    r = client.post("/login", data={"username": user, "password": password, "csrf": tok})
    assert r.status_code == 303, r.text[:200]
    return r
