# 0006. Admin UI, ConfigStore (YAML + SQLite), and Google OAuth

- **Status:** accepted
- **Date:** 2026-12-14

## Context
Tuning LLM models, `thinking_level`, `extra_instructions`, TTS speed, and weekly/dated schedules by editing `:ro`-mounted YAML on the Synology NAS and jumping between SSH, `/state`, `/refresh`, and an audio player was slow and error-prone. At the same time, `digest` is exposed on a public domain behind Nginx Proxy Manager and Caddy (`handle_path /digest/*`), so any admin surface must stay locked down without needing a separate auth container.

## Decision
1. **Google OAuth2 / OIDC in `libs/yoto_common/web_auth.py` (zero new dependencies):**
   - Uses `httpx` + Python stdlib HMAC-SHA256 `HttpOnly` session cookies (`30d` TTL) signed from `ADMIN_SESSION_SECRET` or `SECRET_TOKEN`.
   - Enforces `email_verified` + comma-separated `ADMIN_ALLOWED_EMAILS` whitelist, with `ADMIN_PUBLIC_URL` (`https://yoto.kharevich.com/digest`) supplying the external `/digest` prefix behind Caddy.
   - Fails closed (`503`) if neither Google OAuth nor optional `ADMIN_DEV_PASSWORD` is configured.
2. **Layered `ConfigStore` (`digest/store.py`):**
   - Keeps `/config/config.yaml` read-only (`:ro`) with `${ENV_VAR}` secrets untouched.
   - Stores parent edits in `/data/digest.db` (`config_overrides` + monotonic `store_meta.config_version`), deep-merging option sections (`llm`, `writer`, `tts`, `render`, `dayparts`, `admin`) while stripping any secret keys, and replacing list/event sections (`schedule`, `countdown`) so deletions work cleanly.
   - Bumping `config_version` triggers `render_due` immediately via `Renderer.kick()`.
3. **Zero-build mobile-friendly UI (`digest/admin.py` + `digest/admin.html`):**
   - Four tabs: `Control` (status, timestamped errors, transcript, audio player, normal + `no-cache` refresh), `AI, models & voice` (saved model chips + writer/TTS tuning), `Schedule & countdowns` (weekly & dated forms with `All day` / `At time`, `notify_days`, `replace`), and `DB` (read-only raw SQLite table viewer via `/admin/api/db`).
   - Browser-side `RU | EN` UI localization stored in `localStorage` (`yoto_admin_lang`), auto-detected from `navigator.language` on first open.

## Consequences
- No container restarts or NAS file edits required to test models, prompts, or schedule changes.
- Secrets (`GEMINI_API_KEY`, `GOOGLE_TTS_API_KEY`, `SECRET_TOKEN`, OAuth secrets) remain strictly in `.env` and are never persisted in SQLite or sent to the browser.
- Future hub apps can reuse `yoto_common.web_auth` directly.
