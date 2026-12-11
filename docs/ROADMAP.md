# Roadmap (hub)

App-level backlogs live in `apps/<name>/docs/ROADMAP.md`.

## Now
- [x] Monorepo structure, shared lib, gateway
- [x] **morning** MVP (see [apps/morning/docs/ROADMAP.md](../apps/morning/docs/ROADMAP.md))
- [ ] First deploy to Synology + HTTPS on `yoto.<domain>`
- [ ] Register app on yoto.dev, create the morning card, verify on the 1st-gen player

## Next
- [ ] **remote** — parents' remote control (candidate for Go, see ADR 0000):
  volume/night-light schedules, "bedtime" rules, listening stats, low-battery alerts.
  Yoto REST + MQTT.
- [ ] Auto-play the morning episode at a set time without a card (Yoto API / MQTT command).

## Later
- [ ] **evening** — "tomorrow you have…" card (reuses morning schedule data).
- [ ] **voices** — Telegram bot: voice messages from relatives appear on a card.
- [ ] Calendar source (Google / Synology / iCloud via iCal URL) shared by morning & evening.
- [ ] Optional LLM for livelier texts (feature flag; cloud API).
- [ ] Custom 16×16 pixel icons for cards.
