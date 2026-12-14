# Remote (Yoto Telemetry & Playback Tracker) — Specification

- **Status:** Active (v1 — Go service)
- **Language:** Go (`CGO_ENABLED=0`, static binary) · **Storage:** SQLite (`/data/remote.db`)

## Goal
Provide reliable, lightweight Yoto Player hardware telemetry and listening-history tracking for `yoto-hub`:
- maintain a persistent MQTT over WebSockets connection to Yoto AWS IoT Core;
- store live device status (`batteryLevel`, `online`, `volume`, `activeCard`, `nightlightMode`) and active listening sessions (using `eventUtc` deltas mapped against `digest`'s `block_offsets`) in SQLite;
- export player and daemon Prometheus metrics on a dedicated internal port (`METRICS_PORT=9109`);
- allow parents to authorize Yoto OAuth via browser (`/remote/auth/yoto`) behind shared `yoto_admin` SSO and inspect player status and recent listening history.

## Scenarios
| ID | Scenario | Expected |
|---|---|---|
| S1 | Parent opens `/remote` unauthenticated | Browser redirects (`302`) to `/digest/admin/login`; API returns `401` (or `503` if both `ADMIN_SESSION_SECRET` and `DIGEST_SECRET_TOKEN` are unset) |
| S2 | Parent logs in once via Google on `/digest/admin/login`, then opens `/remote` | Shared `yoto_admin` cookie authenticates `/remote` automatically with zero extra login or Google Console redirect URI |
| S3 | Parent connects Yoto via `/remote/auth/yoto` | PKCE flow with `login.yotoplay.com` saves `access_token` + `refresh_token` in `/data/remote.db`; MQTT watcher connects within seconds and tracks devices |
| S4 | Child plays, pauses, resumes, and stops a card | `device/{id}/data/events` updates active listening seconds (`t_end - t_start`); if `trackTitle` matches `digest`, maps elapsed seconds to `blocks_heard`; `METRICS_PORT=9109` exposes live battery/online/listened metrics |

## Functional requirements
| ID | Feature | Requirement | Acceptance criteria |
|---|---|---|---|
| FR-1 | Shared SSO auth | Verify the `yoto_admin` cookie (`base64url(payload).hex(hmac_sha256(body, secret))`, `exp`, `ADMIN_ALLOWED_EMAILS`) matching `yoto_common.web_auth` (`ADMIN_SESSION_SECRET`, or `sha256("yoto-admin:" + DIGEST_SECRET_TOKEN)` fallback if unset); fail-closed (`503`) if both are unset; redirect unauthenticated browser requests to `ADMIN_LOGIN_URL` (`/digest/admin/login` default) and return `401` on `/api/*` | Token signed by Python `web_auth.sign_payload` validates in Go both with explicit `ADMIN_SESSION_SECRET` and with `DIGEST_SECRET_TOKEN` fallback; expired/tampered/disallowed email returns `302`/`401`; both empty returns `503` |
| FR-2 | Yoto OAuth PKCE & refresh | Web OAuth PKCE flow at `/auth/yoto` & `/auth/yoto/callback` requesting `user:content:manage family:devices:view family:devices:control offline_access`, storing `client_id`, `access_token`, `refresh_token`, `expires_at` in SQLite `yoto_oauth`; optional one-time import from `/data/tokens.json` or `YOTO_REFRESH_TOKEN`; auto-refresh before expiry and persist rotated `refresh_token` | Re-authorizing in browser updates `yoto_oauth`; background refresh rotates `refresh_token` atomically in SQLite |
| FR-3 | Yoto MQTT watcher | Discover devices via `GET /device-v2/devices/mine` (`User-Agent: yoto-hub/1.0`); connect via WSS to `aqrphjqbp3u2z-ats.iot.eu-west-2.amazonaws.com:443/mqtt` with `PublicJWTAuthorizer` username and JWT password; subscribe to `device/{id}/data/events`, `data/status`, `response`; reconnect with exponential backoff + fresh token | Real `v3e` status/event payloads update `device_state` and `mqtt_events_log` (pruned after `RETENTION_DAYS`, default 7) |
| FR-4 | Playback sessions & block mapping | State machine per device tracking `playing` -> `paused` -> `playing` -> `stopped` (`cardId: "none"` or track end) using `eventUtc` deltas (no reliance on `position`); identify `digest` stream URLs via `DIGEST_STREAM_MATCH` (default `/digest/`), fetch `http://digest:8080/{DIGEST_SECRET_TOKEN}/state` (`last_render.block_offsets`), and record `blocks_heard` | `playing` (56s) -> `paused` -> `playing` (65s) -> `stopped` records one or cumulative session accurately and marks blocks reached by `active_seconds` |
| FR-5 | Prometheus metrics | Separate internal HTTP server on `METRICS_PORT` (`9109` in Docker, `0` = disabled) exporting `yoto_player_online`, `yoto_player_battery_level`, `yoto_player_charging`, `yoto_player_volume`, `yoto_player_card_inserted`, `yoto_player_playing`, `yoto_player_listened_seconds_total`, `yoto_remote_mqtt_connected`, `yoto_remote_mqtt_events_total`, `yoto_remote_oauth_valid` | `:{METRICS_PORT}/metrics` returns Prometheus format `0.0.4`; main `:8080` never serves `/metrics` |
| FR-6 | Parent Web UI & API | Clean dark-themed status page (`GET /`, `/api/state`) behind `yoto_admin` showing Yoto OAuth connection status + «Connect / Reconnect Yoto» button, live device cards (battery, online, volume, active card), and recent playback sessions with heard blocks | Authenticated `/remote` renders live state; `/remote/api/state` returns JSON `devices`, `sessions`, `oauth` without exposing raw OAuth tokens |
| FR-7 | Internal API for `digest` | Expose `GET /internal/playback?date=YYYY-MM-DD` returning today's `digest` listening summary (`total_seconds`, `completed`, `blocks_heard`, `sessions`); route blocked (`404`) by `gateway/Caddyfile` | Internal callers receive JSON summary; external `/remote/internal/*` through `gateway` returns `404` |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-1 | Pure-Go static binary (`CGO_ENABLED=0`), minimal Alpine container (`< 35 MB` image) |
| NFR-2 | MQTT disconnect/reconnect never crashes or blocks HTTP handlers |
| NFR-3 | Raw OAuth `access_token` / `refresh_token` never returned in `/api/state`, `/metrics`, or HTML |
| NFR-4 | Graceful shutdown flushes open SQLite writes on `SIGTERM` |

## Endpoints (behind gateway prefix `/remote`)
| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/`, `/api/state` | `yoto_admin` SSO | Parent player status UI & JSON state |
| GET | `/auth/yoto`, `/auth/yoto/callback` | `yoto_admin` SSO | Web OAuth PKCE setup/refresh for Yoto account |
| GET | `/health` | Public / internal | Daemon status (`mqtt_connected`, `oauth_configured`, `devices`) |
| GET | `/internal/playback` | Docker network only (`404` at gateway) | Playback summary & heard blocks for `digest` |
| GET | `:{METRICS_PORT}/metrics` | Internal port `9109` only | Prometheus text `0.0.4` telemetry |
