"""Google OAuth2 (OIDC) session auth for yoto-hub web admin UIs.

Zero external dependencies beyond `httpx` and Python stdlib.
Fail-closed: if neither Google OAuth (`ADMIN_GOOGLE_CLIENT_ID`,
`ADMIN_GOOGLE_CLIENT_SECRET`, `ADMIN_ALLOWED_EMAILS`) nor `ADMIN_DEV_PASSWORD`
is configured, `/admin*` routes refuse access.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

SESSION_COOKIE = "yoto_admin"
STATE_COOKIE = "yoto_oauth_state"
SESSION_TTL_SECONDS = 30 * 86400
STATE_TTL_SECONDS = 600
ASSETS_DIR = Path(__file__).with_name("assets")
_ASSET_MIME = {
    "favicon.svg": "image/svg+xml",
    "favicon.ico": "image/x-icon",
    "apple-touch-icon.png": "image/png",
}


@dataclass(frozen=True)
class AdminAuthConfig:
    google_client_id: str = ""
    google_client_secret: str = ""
    allowed_emails: frozenset[str] = frozenset()
    public_url: str = ""  # e.g. https://yoto.example.com/digest
    session_secret: str = ""
    dev_password: str = ""

    @classmethod
    def from_env(cls, fallback_secret: str = "") -> "AdminAuthConfig":
        raw_emails = os.environ.get("ADMIN_ALLOWED_EMAILS", "")
        emails = frozenset(e.strip().lower() for e in raw_emails.split(",") if e.strip())
        secret = os.environ.get("ADMIN_SESSION_SECRET", "").strip()
        if not secret and fallback_secret:
            secret = hashlib.sha256(f"yoto-admin:{fallback_secret}".encode()).hexdigest()
        return cls(
            google_client_id=os.environ.get("ADMIN_GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=os.environ.get("ADMIN_GOOGLE_CLIENT_SECRET", "").strip(),
            allowed_emails=emails,
            public_url=os.environ.get("ADMIN_PUBLIC_URL", "").strip().rstrip("/"),
            session_secret=secret,
            dev_password=os.environ.get("ADMIN_DEV_PASSWORD", "").strip(),
        )

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.allowed_emails)

    @property
    def enabled(self) -> bool:
        return bool(self.session_secret and (self.google_enabled or self.dev_password))

    @property
    def base_path(self) -> str:
        if not self.public_url:
            return ""
        return urlparse(self.public_url).path.rstrip("/")

    def is_secure(self, request: Request) -> bool:
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        return self.public_url.startswith("https://") or request.url.scheme == "https" or proto == "https"

    def full_url(self, request: Request, path: str) -> str:
        if self.public_url:
            return f"{self.public_url}{path}"
        return str(request.base_url).rstrip("/") + path

    def path_for(self, path: str) -> str:
        return f"{self.base_path}{path}"


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64d(raw: str) -> bytes:
    pad = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(raw + pad)


def sign_payload(payload: dict[str, Any], secret: str) -> str:
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_payload(token: str, secret: str) -> Optional[dict[str, Any]]:
    if not token or not secret or "." not in token:
        return None
    body, _, sig = token.partition(".")
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_b64d(body))
    except Exception:
        return None
    if not isinstance(data, dict) or int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def read_session(request: Request, cfg: AdminAuthConfig) -> Optional[dict[str, Any]]:
    if not cfg.enabled:
        return None
    raw = request.cookies.get(SESSION_COOKIE, "")
    data = verify_payload(raw, cfg.session_secret)
    if not data or not data.get("email"):
        return None
    if cfg.allowed_emails and data.get("provider") == "google":
        if str(data["email"]).lower() not in cfg.allowed_emails:
            return None
    return data


def require_session(request: Request, cfg: AdminAuthConfig) -> dict[str, Any]:
    if not cfg.enabled:
        raise HTTPException(status_code=503, detail="Admin auth is not configured")
    session = read_session(request, cfg)
    if session is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return session


def _login_html(cfg: AdminAuthConfig, error: str = "") -> str:
    err_html = f'<p class="err">{html.escape(error)}</p>' if error else ""
    google_btn = ""
    if cfg.google_enabled:
        google_btn = (
            f'<a class="btn google" data-i18n="google" href="{html.escape(cfg.path_for("/admin/auth/google"))}">'
            "Войти через Google</a>"
        )
    dev_form = ""
    if cfg.dev_password:
        dev_form = (
            f'<form method="post" action="{html.escape(cfg.path_for("/admin/auth/dev"))}">'
            '<input type="password" name="password" data-i18n-ph="pw_ph" placeholder="Пароль (dev)" required>'
            '<button class="btn secondary" data-i18n="dev_btn" type="submit">Войти по паролю</button>'
            "</form>"
        )
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>yoto-hub · Sign in</title>
<link rel="icon" type="image/svg+xml" href="{cfg.path_for('/admin/favicon.svg')}">
<link rel="alternate icon" href="{cfg.path_for('/admin/favicon.ico')}">
<link rel="apple-touch-icon" sizes="180x180" href="{cfg.path_for('/admin/apple-touch-icon.png')}">
<style>
  body{{font-family:-apple-system,system-ui,sans-serif;background:#0f172a;color:#e2e8f0;
       display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:16px}}
  .card{{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:28px;
        width:100%;max-width:360px;text-align:center;box-shadow:0 12px 32px rgba(0,0,0,.35);position:relative}}
  .lang{{display:inline-flex;border:1px solid #334155;border-radius:8px;overflow:hidden;margin-bottom:14px}}
  .lang button{{background:transparent;border:0;color:#94a3b8;padding:4px 10px;cursor:pointer;font-size:12px;font-weight:600}}
  .lang button.active{{background:#38bdf8;color:#0f172a}}
  h1{{font-size:20px;margin:0 0 8px}}
  p{{color:#94a3b8;font-size:14px;margin:0 0 20px}}
  .err{{background:#7f1d1d;color:#fecaca;padding:10px 12px;border-radius:8px;font-size:13px}}
  .btn{{display:block;width:100%;box-sizing:border-box;padding:12px 16px;border-radius:10px;
       border:0;font-size:15px;font-weight:600;text-decoration:none;cursor:pointer;margin-top:10px}}
  .google{{background:#f8fafc;color:#0f172a}}
  .secondary{{background:#334155;color:#f8fafc}}
  input{{width:100%;box-sizing:border-box;padding:10px 12px;border-radius:8px;border:1px solid #475569;
        background:#0f172a;color:#f8fafc;margin-top:14px;font-size:14px}}
</style>
</head>
<body>
  <div class="card">
    <div class="lang"><button type="button" data-lang="ru">RU</button><button type="button" data-lang="en">EN</button></div>
    <h1>yoto-hub · Digest</h1>
    <p data-i18n="sub">Панель управления для родителей</p>
    {err_html}
    {google_btn}
    {dev_form}
  </div>
<script>
const L={{
  ru:{{sub:"Панель управления для родителей",google:"Войти через Google",pw_ph:"Пароль (dev)",dev_btn:"Войти по паролю"}},
  en:{{sub:"Parents control panel",google:"Sign in with Google",pw_ph:"Password (dev)",dev_btn:"Sign in with password"}}
}};
function setL(k){{
  const c=L[k]?k:"ru";localStorage.setItem("yoto_admin_lang",c);document.documentElement.lang=c;
  document.querySelectorAll(".lang button").forEach(b=>b.classList.toggle("active",b.dataset.lang===c));
  document.querySelectorAll("[data-i18n]").forEach(e=>e.textContent=L[c][e.dataset.i18n]);
  document.querySelectorAll("[data-i18n-ph]").forEach(e=>e.placeholder=L[c][e.dataset.i18nPh]);
}}
document.querySelectorAll(".lang button").forEach(b=>b.onclick=()=>setL(b.dataset.lang));
setL(localStorage.getItem("yoto_admin_lang")||((navigator.language||"").toLowerCase().startsWith("ru")?"ru":"en"));
</script>
</body>
</html>"""


def _set_cookie(resp: RedirectResponse, name: str, value: str, max_age: int, secure: bool) -> None:
    resp.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def create_auth_router(
    cfg_fn: Callable[[], AdminAuthConfig],
    http_factory: Optional[Callable[[], httpx.Client]] = None,
) -> APIRouter:
    """Routes for `/admin/login`, `/admin/auth/google`, `/admin/auth/callback`, `/admin/logout`."""
    router = APIRouter()

    def _client() -> httpx.Client:
        return http_factory() if http_factory else httpx.Client(timeout=15)

    @router.get("/admin/login", response_class=HTMLResponse)
    def login_page(request: Request, error: str = ""):
        cfg = cfg_fn()
        if not cfg.enabled:
            raise HTTPException(status_code=503, detail="Admin auth is not configured")
        if read_session(request, cfg) is not None:
            return RedirectResponse(cfg.path_for("/admin"), status_code=302)
        return HTMLResponse(_login_html(cfg, error), headers={"Cache-Control": "no-store"})

    @router.get("/admin/auth/google")
    def auth_google(request: Request):
        cfg = cfg_fn()
        if not cfg.google_enabled or not cfg.session_secret:
            raise HTTPException(status_code=503, detail="Google OAuth is not configured")
        nonce = secrets.token_urlsafe(24)
        state_tok = sign_payload({"nonce": nonce, "exp": int(time.time()) + STATE_TTL_SECONDS},
                                 cfg.session_secret)
        params = urlencode({
            "client_id": cfg.google_client_id,
            "redirect_uri": cfg.full_url(request, "/admin/auth/callback"),
            "response_type": "code",
            "scope": "openid email profile",
            "prompt": "select_account",
            "state": nonce,
        })
        resp = RedirectResponse(f"{GOOGLE_AUTH_URL}?{params}", status_code=302)
        _set_cookie(resp, STATE_COOKIE, state_tok, STATE_TTL_SECONDS, cfg.is_secure(request))
        return resp

    @router.get("/admin/auth/callback")
    def auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
        cfg = cfg_fn()
        if not cfg.google_enabled or not cfg.session_secret:
            raise HTTPException(status_code=503, detail="Google OAuth is not configured")
        if error:
            return RedirectResponse(f"{cfg.path_for('/admin/login')}?{urlencode({'error': error})}",
                                    status_code=302)
        cookie_state = verify_payload(request.cookies.get(STATE_COOKIE, ""), cfg.session_secret)
        if not cookie_state or not state or not hmac.compare_digest(cookie_state.get("nonce", ""), state):
            return RedirectResponse(
                f"{cfg.path_for('/admin/login')}?{urlencode({'error': 'Недействительный state, попробуйте снова'})}",
                status_code=302,
            )
        if not code:
            raise HTTPException(status_code=400, detail="Missing code")

        with _client() as client:
            tok_resp = client.post(GOOGLE_TOKEN_URL, data={
                "code": code,
                "client_id": cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "redirect_uri": cfg.full_url(request, "/admin/auth/callback"),
                "grant_type": "authorization_code",
            })
            if tok_resp.status_code != 200:
                return RedirectResponse(
                    f"{cfg.path_for('/admin/login')}?{urlencode({'error': 'Ошибка обмена кода Google OAuth'})}",
                    status_code=302,
                )
            access_token = tok_resp.json().get("access_token", "")
            user_resp = client.get(GOOGLE_USERINFO_URL,
                                   headers={"Authorization": f"Bearer {access_token}"})
            if user_resp.status_code != 200:
                return RedirectResponse(
                    f"{cfg.path_for('/admin/login')}?{urlencode({'error': 'Не удалось получить профиль Google'})}",
                    status_code=302,
                )
            user = user_resp.json()

        email = str(user.get("email", "")).strip().lower()
        if not user.get("email_verified") or email not in cfg.allowed_emails:
            return HTMLResponse(_login_html(cfg, f"Доступ запрещён для {email or 'unknown'}"),
                                status_code=403, headers={"Cache-Control": "no-store"})

        session_tok = sign_payload({
            "email": email,
            "name": str(user.get("name", email)),
            "provider": "google",
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }, cfg.session_secret)
        resp = RedirectResponse(cfg.path_for("/admin"), status_code=302)
        resp.delete_cookie(STATE_COOKIE, path="/")
        _set_cookie(resp, SESSION_COOKIE, session_tok, SESSION_TTL_SECONDS, cfg.is_secure(request))
        return resp

    @router.post("/admin/auth/dev")
    async def auth_dev(request: Request):
        cfg = cfg_fn()
        if not cfg.dev_password or not cfg.session_secret:
            raise HTTPException(status_code=404)
        form = parse_qs((await request.body()).decode("utf-8"))
        password = (form.get("password") or [""])[0]
        if not hmac.compare_digest(password, cfg.dev_password):
            return RedirectResponse(
                f"{cfg.path_for('/admin/login')}?{urlencode({'error': 'Неверный пароль'})}",
                status_code=302,
            )
        session_tok = sign_payload({
            "email": "dev@local",
            "name": "Local Dev",
            "provider": "dev",
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }, cfg.session_secret)
        resp = RedirectResponse(cfg.path_for("/admin"), status_code=302)
        _set_cookie(resp, SESSION_COOKIE, session_tok, SESSION_TTL_SECONDS, cfg.is_secure(request))
        return resp

    @router.post("/admin/logout")
    def logout():
        cfg = cfg_fn()
        resp = RedirectResponse(cfg.path_for("/admin/login"), status_code=302)
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    def _serve_asset(filename: str) -> Response:
        path = ASSETS_DIR / filename
        if not path.exists():
            raise HTTPException(status_code=404)
        return Response(
            content=path.read_bytes(),
            media_type=_ASSET_MIME[filename],
            headers={"Cache-Control": "public, max-age=86400"},
        )

    for _fname in _ASSET_MIME:
        def _make_handler(name: str):
            return lambda: _serve_asset(name)

        _fn = _make_handler(_fname)
        router.add_api_route(f"/admin/{_fname}", _fn, methods=["GET"])
        router.add_api_route(f"/{_fname}", _fn, methods=["GET"])

    return router
