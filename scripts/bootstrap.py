"""First-start setup, safe to run on every start:  python -m scripts.bootstrap
  1. seed the three calendars if missing   2. create the admin user from ADMIN_USERNAME / ADMIN_PASSWORD if there is no user yet"""
import os
import sys

from db import repo
from db.auth import hash_password
from db.models import User
from db.session import session_scope


def main() -> int:
    with session_scope() as s:
        created = repo.seed_calendars(s)
        if created:
            print(f"bootstrap: calendars created: {', '.join(created)}")
        linked = repo.ensure_series(s)                 # after an upgrade from 1.0.x: give existing events their series
        if linked:
            print(f"bootstrap: {linked} series created for existing events")
        if s.query(User).count() == 0:
            name, pw = os.environ.get("ADMIN_USERNAME", "admin").strip(), os.environ.get("ADMIN_PASSWORD", "")
            if len(pw) < 10 or pw.startswith("change-me"):
                print("bootstrap: no user exists and ADMIN_PASSWORD is missing, too short (<10) or still the example value.", file=sys.stderr)
                print("bootstrap: set ADMIN_PASSWORD in .env, or run: docker compose exec app python -m scripts.create_user NAME --admin", file=sys.stderr)
                return 1
            s.add(User(username=name, password_hash=hash_password(pw), is_admin=True))
            print(f"bootstrap: admin user '{name}' created")
    return 0


if __name__ == "__main__":
    sys.exit(main())
