# AGENTS.md — apps/remote

App-specific rules for the Go Yoto remote/telemetry service. Hub rules in `../../AGENTS.md` apply too.

## Read first
- `docs/SPEC.md` — functional requirements, MQTT/HTTP endpoints, SQLite schema, and acceptance criteria (**two-phase spec gate**: update `SPEC.md` first before changing behaviour).

## Rules
- **Static zero-CGO build:** Use pure-Go dependencies (`modernc.org/sqlite`) so `CGO_ENABLED=0` builds cleanly on macOS and in `alpine` / `linux/amd64` Docker images.
- **Persistent MQTT resilience:** Reconnect with exponential backoff on broker drops and automatically refresh Yoto OAuth JWT tokens before expiry; never block HTTP serving paths on MQTT network I/O.
- **Shared SSO + internal isolation:** Verify the `yoto_admin` HMAC-SHA256 cookie compatible with `libs/yoto_common/web_auth.py` on parent routes (`/`, `/api/*`, `/auth/*`), fail closed (`503`) if `ADMIN_SESSION_SECRET` is unset, and keep `/internal/*` and `:{METRICS_PORT}/metrics` strictly off the public gateway (`Caddyfile`).
- **Tests:** Run `go test ./...` inside `apps/remote` without hitting external Yoto/Google networks (mock HTTP servers and in-memory/temp SQLite).
