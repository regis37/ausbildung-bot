import os
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import RedirectResponse, Response

from .. import storage
from ..services.access import Access
from ..services.users import User, Users

COOKIE = "session"
COOKIE_MAX_AGE = 14 * 24 * 3600


class NotLoggedIn(Exception):
    pass


class NotActive(Exception):
    pass


class Forbidden(Exception):
    pass


class RateLimiter:
    def __init__(self, limit: int = 10, window_seconds: int = 900):
        self.limit = limit
        self.window = window_seconds
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = self.hits[key]
        while hits and hits[0] < now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


def connection():
    return storage.current().connection


def users() -> Users:
    return Users(connection())


def access() -> Access:
    return Access(connection())


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def current_user(request: Request) -> User | None:
    user, csrf = users().session(request.cookies.get(COOKIE))
    request.state.csrf = csrf
    request.state.user = user
    return user


def require_user(request: Request) -> User:
    user = current_user(request)
    if user is None:
        raise NotLoggedIn
    if not user.active:
        raise NotActive
    return user


def require_admin(request: Request) -> User:
    user = require_user(request)
    if not user.is_admin:
        raise Forbidden
    return user


def check_csrf(request: Request, token: str) -> None:
    expected = getattr(request.state, "csrf", "")
    if not expected or token != expected:
        raise Forbidden


def secure_cookies() -> bool:
    return os.environ.get("WEB_HTTPS", "") == "1"


def start_session(response: Response, user: User) -> None:
    token = users().open_session(user.id)
    response.set_cookie(COOKIE, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="lax", secure=secure_cookies())


def end_session(request: Request) -> RedirectResponse:
    users().close_session(request.cookies.get(COOKIE))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
