# 0009. `apps/remote` Go Service for Yoto MQTT, Telemetry & Playback History

- **Status:** accepted
- **Date:** 2026-12-15

## Context
Empirical verification on real Yoto hardware (`v3e` / `v2.23.5`, ADR 0008) showed that:
- Yoto pushes playback transitions (`playing` -> `paused` / `stopped`), hardware telemetry (`batteryLevel`, `volume`, `online`, `nightlightMode`), and active stream URLs (`trackTitle`) in real time over AWS IoT Core MQTT (`wss://...`);
- streaming cards omit `position`/`trackLength`, so active listening progress must be reconstructed by accumulating `eventUtc` intervals and comparing them against block boundaries emitted by `digest`.

Running a persistent MQTT loop alongside `digest`'s Python rendering/serving loop would mix unrelated lifecycles and risk blocking audio/render threads. At the same time, parents need an easy way to authorize Yoto OAuth from a browser on the NAS without copying token files over SSH, while keeping all endpoints secured.

## Decision
1. **Separate Go microservice (`apps/remote`):**
   - Built with pure-Go SQLite (`modernc.org/sqlite`, `CGO_ENABLED=0`), `paho.mqtt.golang` (WSS), and `prometheus/client_golang`, producing a single static binary and tiny `alpine` image (~20–30 MB) alongside `digest`.
   - Follows all monorepo app conventions (`gateway/Caddyfile` prefix `/remote/*`, dedicated internal `METRICS_PORT=9109`, independent SQLite `/data/remote.db`).
2. **Cross-app SSO via shared `yoto_admin` cookie:**
   - Reuses the exact `yoto_admin` HMAC-SHA256 cookie format (`ADMIN_SESSION_SECRET` + `ADMIN_ALLOWED_EMAILS`, `Path=/`) already issued by `digest` (`libs/yoto_common/web_auth.py`), redirecting unauthenticated browsers to `/digest/admin/login` without needing another Google Cloud OAuth redirect URI.
3. **Browser-based Yoto OAuth setup + persistent refresh:**
   - `/remote/auth/yoto` handles Yoto PKCE login directly from the NAS web UI (storing rotated tokens in SQLite `yoto_oauth`), plus optional import from `/data/tokens.json`.
4. **Telemetry-first integration (`block_offsets` + `/internal/playback`):**
   - `yoto_common.audio.render_mp3` computes cumulative per-block `[start, end]` seconds and `digest` exposes `last_render.block_offsets` in `/{token}/state`.
   - `remote` computes `blocks_heard` in SQLite and exposes `/internal/playback` (blocked at `gateway` with `404`), leaving `digest` episode text unchanged in v1 while validating live telemetry in SQLite and Grafana.

## Consequences
- Clean separation of concerns: Go handles persistent MQTT + hardware metrics, Python handles bilingual TTS/LLM rendering.
- Requires `ADMIN_SESSION_SECRET` to be explicitly configured in `.env` so both containers validate the shared session cookie, plus adding `https://<domain>/remote/auth/yoto/callback` to the Yoto Developer Portal.
- Sets the foundation for future `remote` controls (volume/nightlight schedules, wake-up auto-play) and adaptive `digest` playback reactions.
