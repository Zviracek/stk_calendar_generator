"""Test server for the browser tests: embedded PostgreSQL + migrated schema + the bundled 2025/2026 data + the real app on :8780.
   Login: admin / admin-password-1.   python e2e/serve.py   (needs requirements-dev.txt)"""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
import pgserver, uvicorn
srv = pgserver.get_server(tempfile.mkdtemp(prefix="e2e_pg_"))
os.environ["DATABASE_URL"] = srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
os.environ.update(SECRET_KEY="e2e-secret-key-0123456789abcdef0123456789abcdef", BASE_URL="http://127.0.0.1:8780", COOKIE_SECURE="0")
from alembic import command
from alembic.config import Config
command.upgrade(Config("alembic.ini"), "head")
from db import imports, repo, session as dbs
from db.auth import hash_password
from db.models import User
from core.bundled import BUNDLED
from core.importer import import_season
with dbs.session_scope() as s:
    repo.seed_calendars(s)
    s.add(User(username="admin", password_hash=hash_password("admin-password-1"), is_admin=True))
    specs = repo.load_specs(s)
    for year, src, al in BUNDLED:
        imports.save_import(s, import_season(year, src, specs, aliases=al), created_by="e2e", options={}, replace=False)
from web.app import create_app
print("READY", flush=True)
uvicorn.run(create_app(), host="127.0.0.1", port=8780, log_level="warning")
