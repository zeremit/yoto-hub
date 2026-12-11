"""Yoto OAuth: Authorization Code + PKCE with a loopback redirect, plus refresh tokens.

Register an app at https://yoto.dev and allow the redirect URI
http://127.0.0.1:8787/callback. Docs: https://yoto.dev
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, Optional

AUTH_BASE = "https://login.yotoplay.com"
API_BASE = "https://api.yotoplay.com"
REDIRECT_URI = "http://127.0.0.1:8787/callback"
DEFAULT_SCOPES = "user:content:manage offline_access"


def post_form(url: str, data: dict) -> dict:
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class YotoAuth:
    def __init__(self, client_id: str, tokens_file: Path, scopes: str = DEFAULT_SCOPES,
                 redirect_uri: str = REDIRECT_URI, say: Callable[[str], None] = print):
        self.client_id = client_id
        self.tokens_file = tokens_file
        self.scopes = scopes
        self.redirect_uri = redirect_uri
        self.say = say

    def authorize_url(self, challenge: str, state: str) -> str:
        return f"{AUTH_BASE}/authorize?" + urllib.parse.urlencode({
            "client_id": self.client_id,
            "audience": API_BASE,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "scope": self.scopes,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        })

    def _wait_for_code(self) -> dict:
        result: dict = {}
        parsed = urllib.parse.urlparse(self.redirect_uri)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                result.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<h2>Done, you can close this tab.</h2>")
                threading.Thread(target=self.server.shutdown, daemon=True).start()

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer((parsed.hostname, parsed.port), Handler)
        server.serve_forever()
        return result

    def login(self) -> dict:
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(16)
        url = self.authorize_url(challenge, state)
        self.say("Opening the browser to sign in to Yoto...\nIf it did not open, visit:\n" + url)
        webbrowser.open(url)
        result = self._wait_for_code()
        if result.get("state") != state or "code" not in result:
            raise RuntimeError(f"Authorization failed: {result}")
        return post_form(f"{AUTH_BASE}/oauth/token", {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "code": result["code"],
            "code_verifier": verifier,
            "redirect_uri": self.redirect_uri,
        })

    def _save(self, tokens: dict) -> None:
        self.tokens_file.write_text(json.dumps(tokens))
        self.tokens_file.chmod(0o600)

    def _refresh(self, refresh_token: str) -> Optional[dict]:
        try:
            tokens = post_form(f"{AUTH_BASE}/oauth/token", {
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "refresh_token": refresh_token,
            })
        except urllib.error.URLError as e:
            self.say(f"Token refresh failed ({e}), signing in again...")
            return None
        tokens.setdefault("refresh_token", refresh_token)
        return tokens

    def access_token(self) -> str:
        tokens = None
        if self.tokens_file.exists():
            saved = json.loads(self.tokens_file.read_text())
            if saved.get("refresh_token"):
                tokens = self._refresh(saved["refresh_token"])
        if tokens is None:
            tokens = self.login()
        self._save(tokens)
        return tokens["access_token"]
