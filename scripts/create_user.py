"""python -m scripts.create_user NAME [--admin]   (asks for the password; --reset changes an existing user's password)"""
import argparse
import getpass
import sys

from db import repo
from db.auth import hash_password
from db.models import User
from db.session import session_scope


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("username")
    ap.add_argument("--admin", action="store_true", help="may import, save versions and share")
    ap.add_argument("--reset", action="store_true", help="change the password of an existing user")
    ap.add_argument("--password", help="(avoid: ends up in shell history) otherwise asked interactively")
    a = ap.parse_args()
    pw = a.password or getpass.getpass("Heslo (min. 10 znaků): ")
    if len(pw) < 10:
        print("Heslo je příliš krátké (min. 10 znaků).", file=sys.stderr)
        return 1
    with session_scope() as s:
        u = repo.get_user(s, a.username)
        if u and not a.reset:
            print("Uživatel už existuje (použijte --reset pro změnu hesla).", file=sys.stderr)
            return 1
        if u:
            u.password_hash = hash_password(pw)
            print("Heslo změněno.")
        else:
            s.add(User(username=a.username, password_hash=hash_password(pw), is_admin=a.admin))
            print(f"Uživatel {a.username} vytvořen ({'správce' if a.admin else 'jen čtení a stahování'}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
