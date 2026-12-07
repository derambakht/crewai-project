"""Login for a public deployment: a public landing page with a login form, then a session cookie.

Off unless APP_AUTH_PASSWORD_HASH is set (local development needs no login). When on:

    GET  /  (or any page)     no session -> public landing page with the login form (api/landing.html)
    POST /auth/login          form: username, password, next -> session cookie, 303 to `next`
    GET  /auth/logout         clears the cookie -> landing page
    GET  /auth/me             {"enabled": true, "user": "admin" | null}
    /api/*                    no session -> 401 {"detail": {"reason": "login_required", ...}}

Requests from the container itself (127.0.0.1: Docker healthcheck, scripts) are not asked to log in.

Settings (crewai-core/backend/.env or the compose environment):
    APP_AUTH_USER            default admin
    APP_AUTH_PASSWORD_HASH   pbkdf2_sha256:<iterations>:<salt hex>:<hash hex>
                             make one: python -m api.auth hash   (asks for the password)
    APP_AUTH_SECRET          signs the session cookie (random, >= 32 chars; changing it logs everyone out)
    APP_AUTH_SESSION_HOURS   default 12

Wrong passwords: at most 5 per client IP in 5 minutes (then 429). The cookie is HttpOnly,
SameSite=Lax and Secure behind HTTPS (X-Forwarded-Proto from Caddy).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

COOKIE = "crewai_session"
LANDING = Path(__file__).with_name("landing.html")
PUBLIC_PATHS = {"/auth/login", "/auth/logout", "/auth/me", "/favicon.svg", "/robots.txt"}
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
MAX_FAILURES, FAILURE_WINDOW = 5, 300  # seconds

_failures: dict[str, deque[float]] = defaultdict(deque)
_failures_lock = threading.Lock()


# ---------------------------------------------------------------- settings
def enabled() -> bool:
    return bool(os.getenv("APP_AUTH_PASSWORD_HASH", "").strip())


def _user() -> str:
    return os.getenv("APP_AUTH_USER", "admin").strip() or "admin"


def _secret() -> bytes:
    secret = os.getenv("APP_AUTH_SECRET", "").strip()
    if len(secret) < 32:
        # still safe, but sessions do not survive a restart
        global _ephemeral
        if not _ephemeral:
            _ephemeral = secrets.token_hex(32)
        secret = _ephemeral
    return secret.encode()


_ephemeral = ""


def _session_seconds() -> int:
    try:
        return max(1, int(float(os.getenv("APP_AUTH_SESSION_HOURS", "12")) * 3600))
    except ValueError:
        return 12 * 3600


# ---------------------------------------------------------------- passwords
def hash_password(password: str, iterations: int = 600_000) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256:{iterations}:{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, expected = stored.strip().split(":")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def check_credentials(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username.strip().encode(), _user().encode())
    password_ok = verify_password(password, os.getenv("APP_AUTH_PASSWORD_HASH", ""))
    return user_ok and password_ok


# ---------------------------------------------------------------- sessions
def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def make_session(user: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + _session_seconds())
    payload = f"{user}|{expires}"
    return f"{payload}|{_sign(payload)}"


def session_user(token: str | None, now: float | None = None) -> str | None:
    if not token or token.count("|") != 2:
        return None
    user, expires, signature = token.split("|")
    if not hmac.compare_digest(signature, _sign(f"{user}|{expires}")):
        return None
    try:
        if int(expires) < (now or time.time()):
            return None
    except ValueError:
        return None
    return user if user == _user() else None


# ---------------------------------------------------------------- brute force
def _blocked(client: str) -> bool:
    now = time.time()
    with _failures_lock:
        q = _failures[client]
        while q and q[0] < now - FAILURE_WINDOW:
            q.popleft()
        return len(q) >= MAX_FAILURES


def _failed(client: str) -> None:
    with _failures_lock:
        _failures[client].append(time.time())


def _succeeded(client: str) -> None:
    with _failures_lock:
        _failures.pop(client, None)


# ---------------------------------------------------------------- pages
def _safe_next(value: str | None) -> str:
    value = (value or "/").strip()
    if not value.startswith("/") or value.startswith("//") or "\\" in value or value.startswith("/auth/"):
        return "/"
    return value[:500]


def landing_page(next_path: str = "/", error: str = "", username: str = "", status: int = 200) -> HTMLResponse:
    page = LANDING.read_text(encoding="utf-8")
    page = (page.replace("{{NEXT}}", html.escape(_safe_next(next_path), quote=True))
                .replace("{{USERNAME}}", html.escape(username, quote=True))
                .replace("{{ERROR}}", f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""))
    return HTMLResponse(page, status_code=status, headers={"Cache-Control": "no-store"})


def _https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


def _is_local(request: Request) -> bool:
    # Caddy forwards from another container: only the container itself is 127.0.0.1
    return request.client is not None and request.client.host in LOCAL_HOSTS and \
        "x-forwarded-for" not in request.headers


# ---------------------------------------------------------------- wiring
def install(app: FastAPI, client_id: Callable[[Request], str]) -> None:
    """Add the login middleware and routes (no-op routes when the login is off)."""

    @app.middleware("http")
    async def require_login(request: Request, call_next):  # noqa: ANN202
        if not enabled() or request.url.path in PUBLIC_PATHS or _is_local(request):
            return await call_next(request)
        if session_user(request.cookies.get(COOKIE)):
            return await call_next(request)
        if request.url.path.startswith("/api/") or request.method not in ("GET", "HEAD"):
            return JSONResponse(
                {"detail": {"reason": "login_required", "message": "برای استفاده از سامانه وارد شوید."}},
                status_code=401,
            )
        query = f"?{request.url.query}" if request.url.query else ""
        return landing_page(next_path=request.url.path + query)

    @app.post("/auth/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        if not enabled():
            return RedirectResponse("/", status_code=303)
        form = await request.form()
        username = str(form.get("username", ""))[:100]
        password = str(form.get("password", ""))[:200]
        next_path = _safe_next(str(form.get("next", "/")))
        client = client_id(request)
        if _blocked(client):
            return landing_page(next_path, "تعداد تلاش‌های ناموفق زیاد بود. چند دقیقه بعد دوباره تلاش کنید.",
                                username, status=429)
        if not check_credentials(username, password):
            _failed(client)
            return landing_page(next_path, "نام کاربری یا رمز عبور درست نیست.", username, status=401)
        _succeeded(client)
        response = RedirectResponse(next_path, status_code=303)
        response.set_cookie(COOKIE, make_session(_user()), max_age=_session_seconds(), httponly=True,
                            secure=_https(request), samesite="lax", path="/")
        return response

    @app.get("/auth/logout", include_in_schema=False)
    def logout() -> Response:
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.get("/auth/me", include_in_schema=False)
    def me(request: Request) -> dict[str, Any]:
        return {"enabled": enabled(), "user": session_user(request.cookies.get(COOKIE)) if enabled() else None}


if __name__ == "__main__":  # python -m api.auth hash
    import getpass
    import sys

    if sys.argv[1:] == ["hash"]:
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Repeat: "):
            sys.exit("passwords differ")
        print(hash_password(pw))
    else:
        print(__doc__)
