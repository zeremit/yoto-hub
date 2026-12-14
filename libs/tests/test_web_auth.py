from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from yoto_common.web_auth import (
    AdminAuthConfig,
    create_auth_router,
    require_session,
)


def _make_app(cfg: AdminAuthConfig, transport: httpx.MockTransport | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(
        create_auth_router(
            lambda: cfg,
            http_factory=(lambda: httpx.Client(transport=transport)) if transport else None,
        )
    )

    @app.get("/admin/protected")
    def protected(request: Request):
        return require_session(request, cfg)

    return app


def test_fail_closed_when_auth_not_configured():
    client = TestClient(_make_app(AdminAuthConfig()))
    assert client.get("/admin/login").status_code == 503
    assert client.get("/admin/protected").status_code == 503


def test_google_oauth_happy_path_and_whitelist():
    def handler(req: httpx.Request) -> httpx.Response:
        if "oauth2.googleapis.com/token" in str(req.url):
            body = parse_qs(req.content.decode())
            assert body["redirect_uri"] == ["https://yoto.example.com/morning/admin/auth/callback"]
            return httpx.Response(200, json={"access_token": "tok-1"})
        if "openidconnect.googleapis.com/v1/userinfo" in str(req.url):
            assert req.headers["authorization"] == "Bearer tok-1"
            return httpx.Response(200, json={
                "email": "Papa@gmail.com",
                "email_verified": True,
                "name": "Papa",
            })
        raise AssertionError(f"Unexpected URL: {req.url}")

    cfg = AdminAuthConfig(
        google_client_id="cid",
        google_client_secret="csec",
        allowed_emails=frozenset({"papa@gmail.com"}),
        public_url="https://yoto.example.com/morning",
        session_secret="sec-123",
    )
    client = TestClient(_make_app(cfg, httpx.MockTransport(handler)),
                        base_url="https://yoto.example.com")

    assert client.get("/admin/protected").status_code == 401

    auth_resp = client.get("/admin/auth/google", follow_redirects=False)
    assert auth_resp.status_code == 302
    loc = urlparse(auth_resp.headers["location"])
    qs = parse_qs(loc.query)
    assert qs["redirect_uri"] == ["https://yoto.example.com/morning/admin/auth/callback"]
    state = qs["state"][0]

    cb = client.get(f"/admin/auth/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    assert cb.headers["location"] == "/morning/admin"

    me = client.get("/admin/protected")
    assert me.status_code == 200
    assert me.json()["email"] == "papa@gmail.com"

    out = client.post("/admin/logout", follow_redirects=False)
    assert out.status_code == 302 and out.headers["location"] == "/morning/admin/login"
    assert client.get("/admin/protected").status_code == 401


def test_google_oauth_rejects_unlisted_email_and_bad_state():
    def handler(req: httpx.Request) -> httpx.Response:
        if "token" in str(req.url):
            return httpx.Response(200, json={"access_token": "tok"})
        return httpx.Response(200, json={"email": "stranger@gmail.com", "email_verified": True})

    cfg = AdminAuthConfig(
        google_client_id="cid",
        google_client_secret="csec",
        allowed_emails=frozenset({"papa@gmail.com"}),
        session_secret="sec-123",
    )
    client = TestClient(_make_app(cfg, httpx.MockTransport(handler)),
                        base_url="https://yoto.example.com")

    # Bad CSRF state
    bad = client.get("/admin/auth/callback?code=x&state=wrong", follow_redirects=False)
    assert bad.status_code == 302 and "error=" in bad.headers["location"]

    # Valid state, but unlisted email -> 403
    r = client.get("/admin/auth/google", follow_redirects=False)
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    denied = client.get(f"/admin/auth/callback?code=x&state={state}", follow_redirects=False)
    assert denied.status_code == 403
    assert client.get("/admin/protected").status_code == 401


def test_dev_password_login_when_configured():
    cfg = AdminAuthConfig(session_secret="sec", dev_password="secret")
    client = TestClient(_make_app(cfg))
    bad = client.post("/admin/auth/dev", data={"password": "nope"}, follow_redirects=False)
    assert bad.status_code == 302 and "error=" in bad.headers["location"]
    ok = client.post("/admin/auth/dev", data={"password": "secret"}, follow_redirects=False)
    assert ok.status_code == 302 and ok.headers["location"] == "/admin"
    assert client.get("/admin/protected").json()["email"] == "dev@local"
