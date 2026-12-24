"""Session helpers, CSRF and a small login throttle (in memory; one worker per container)."""
import hmac
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class LoginRequired(Exception):
    def __init__(self, next_url: str = "/"):
        self.next_url = next_url


def csrf_token(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(24)
    return tok


def verify_csrf(request: Request, token: str) -> None:
    good = request.session.get("csrf", "")
    if not good or not token or not hmac.compare_digest(good, token):
        raise HTTPException(403, "Platnost formuláře vypršela. Načtěte stránku znovu a zkuste to znovu.")


def current_user(request: Request) -> dict:
    uid = request.session.get("uid")
    if not uid:
        raise LoginRequired(request.url.path + (("?" + request.url.query) if request.url.query else ""))
    return {"id": uid, "username": request.session.get("username", ""), "is_admin": bool(request.session.get("is_admin"))}


def admin_user(request: Request) -> dict:
    u = current_user(request)
    if not u["is_admin"]:
        raise HTTPException(403, "Tuto akci může provést jen správce.")
    return u


class Throttle:
    """max `limit` failed logins per `window` seconds per (ip, username)."""
    def __init__(self, limit=8, window=600):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def _prune(self, key):
        q, now = self.hits[key], time.time()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key) -> bool:
        return len(self._prune(key)) >= self.limit

    def fail(self, key):
        self._prune(key).append(time.time())

    def clear(self, key):
        self.hits.pop(key, None)


def safe_next(url: str) -> str:
    return url if url and url.startswith("/") and not url.startswith("//") else "/"
