# Roadmap (hub)

App-level backlogs live in `apps/<name>/docs/ROADMAP.md`.

## Now
- [x] Monorepo structure, shared lib, gateway
- [x] **digest** (formerly `morning`) active (see [apps/digest/docs/ROADMAP.md](../apps/digest/docs/ROADMAP.md))
- [x] CI: tests + private images on GHCR (ADR 0006)
- [x] First deploy to the DS718+ with `deploy/docker-compose.yml`
- [x] Nginx Proxy Manager host `yoto.<domain>` -> gateway (ADR 0007)
- [x] Register app on yoto.dev, create the morning card, verify streaming & MQTT on real player (ADR 0008)
- [x] **remote** v1 (Go, ADR 0009) — Yoto MQTT telemetry & SQLite playback tracker (`apps/remote`)

## Next
- [ ] **remote** v2 — controls & alerts:
  volume/night-light schedules, "bedtime" rules, low-battery alerts,
  plus current day state view (weather + remaining activities from `digest`).
  Yoto REST + MQTT commands.
- [ ] Auto-play the morning episode at a set time without a card (Yoto API / MQTT command).

## Later
- [ ] **evening** — "tomorrow you have…" card (reuses morning schedule data).
- [ ] **voices** — Telegram bot: voice messages from relatives appear on a card.
- [ ] Calendar source (Google / Synology / iCloud via iCal URL) shared by morning & evening.
- [ ] Multi-language support beyond `ru` + `pl` (e.g. `en` voices & word-of-the-day blocks).
- [ ] Shared **SQLite** persistence & parent web-auth helpers in `libs/yoto_common` (for admin UIs, `remote` listening stats, `voices` queue).
- [ ] Custom 16×16 pixel icons for cards.
