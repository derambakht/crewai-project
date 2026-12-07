"""Login of the public deployment (api/auth.py): landing page, form login, session cookie, brute force."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api import auth

PASSWORD = "correct horse battery staple"


def _app() -> FastAPI:
    app = FastAPI()
    auth.install(app, lambda request: request.client.host if request.client else "x")

    @app.get("/api/ping")
    def ping() -> dict:
        return {"pong": True}

    @app.post("/api/chat")
    def chat() -> dict:
        return {"ok": True}

    @app.get("/{path:path}")
    def spa(path: str, request: Request) -> dict:
        return {"spa": path}

    return app


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.delenv("APP_AUTH_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("APP_AUTH_USER", "admin")
    monkeypatch.setenv("APP_AUTH_SECRET", "s" * 40)
    auth._failures.clear()
    yield
    auth._failures.clear()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("APP_AUTH_PASSWORD_HASH", auth.hash_password(PASSWORD, iterations=1000))


def _login(client: TestClient, password: str = PASSWORD, next_path: str = "/"):
    return client.post("/auth/login", data={"username": "admin", "password": password, "next": next_path},
                       follow_redirects=False)


def test_off_without_password_hash():
    client = TestClient(_app())
    assert client.get("/api/ping").json() == {"pong": True}
    assert client.get("/").json() == {"spa": ""}
    assert client.get("/auth/me").json() == {"enabled": False, "user": None}


def test_password_hash_roundtrip():
    stored = auth.hash_password("سلام-123", iterations=1000)
    assert stored.startswith("pbkdf2_sha256:1000:") and "$" not in stored
    assert auth.verify_password("سلام-123", stored)
    assert not auth.verify_password("wrong", stored)
    assert not auth.verify_password("x", "garbage")


def test_public_landing_page_and_locked_api(on):
    client = TestClient(_app())
    page = client.get("/")
    assert page.status_code == 200
    assert 'action="/auth/login"' in page.text and "ورود به سامانه" in page.text
    assert page.headers["cache-control"] == "no-store"
    api = client.get("/api/ping")
    assert api.status_code == 401 and api.json()["detail"]["reason"] == "login_required"
    assert client.post("/api/chat").status_code == 401
    assert client.get("/auth/me").json() == {"enabled": True, "user": None}


def test_login_sets_session_and_unlocks(on):
    client = TestClient(_app())
    wrong = _login(client, "nope")
    assert wrong.status_code == 401 and "درست نیست" in wrong.text and auth.COOKIE not in wrong.cookies
    ok = _login(client, next_path="/#/kb")
    assert ok.status_code == 303 and ok.headers["location"] == "/#/kb"
    cookie = ok.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.get("/api/ping").json() == {"pong": True}
    assert client.get("/").json() == {"spa": ""}
    assert client.get("/auth/me").json() == {"enabled": True, "user": "admin"}
    out = client.get("/auth/logout", follow_redirects=False)
    assert out.status_code == 303
    client.cookies.clear()
    assert client.get("/api/ping").status_code == 401


def test_secure_cookie_behind_https_proxy(on):
    client = TestClient(_app())
    r = client.post("/auth/login", data={"username": "admin", "password": PASSWORD},
                    headers={"x-forwarded-proto": "https"}, follow_redirects=False)
    assert "Secure" in r.headers["set-cookie"]


def test_tampered_or_expired_session_is_rejected(on):
    good = auth.make_session("admin")
    assert auth.session_user(good) == "admin"
    user, expires, sig = good.split("|")
    assert auth.session_user(f"{user}|{int(expires) + 999999}|{sig}") is None   # extended expiry
    assert auth.session_user(f"root|{expires}|{sig}") is None                    # other user
    assert auth.session_user(good, now=int(expires) + 1) is None                # expired
    assert auth.session_user("garbage") is None


def test_open_redirect_is_blocked(on):
    client = TestClient(_app())
    for evil in ("//evil.example", "https://evil.example", "/\\evil.example", "/auth/logout"):
        r = _login(TestClient(_app()), next_path=evil)
        assert r.headers["location"] == "/", evil
    page = client.get('/x"><script>alert(1)</script>')
    assert "<script>alert(1)</script>" not in page.text


def test_brute_force_is_limited(on):
    client = TestClient(_app())
    for _ in range(auth.MAX_FAILURES):
        assert _login(client, "wrong").status_code == 401
    blocked = _login(client)  # even the right password waits
    assert blocked.status_code == 429


def test_container_healthcheck_skips_login(on, monkeypatch):
    class _Client:
        host = "127.0.0.1"

    request = type("R", (), {"client": _Client(), "headers": {}})()
    assert auth._is_local(request)
    proxied = type("R", (), {"client": _Client(), "headers": {"x-forwarded-for": "1.2.3.4"}})()
    assert not auth._is_local(proxied)
