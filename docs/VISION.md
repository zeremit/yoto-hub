# Vision

## Why
Our son Tima (6) has a **Yoto Player** (1st gen). Official content is mostly English;
we speak Russian at home and live in Warsaw (kindergarten and friends are Polish).
Yoto's "Make Your Own" cards can **stream audio from any HTTPS URL**, so we can build
our own personalised, bilingual content and host it on our Synology NAS under our domain.

`yoto-hub` is the home for all such apps.

## Users
- **Listener:** Tima, 6 — taps a card, hears something useful and fun. No screens, no setup.
- **Operators:** parents — edit YAML configs, occasionally deploy. Low maintenance is key.

## Principles
1. **Instant playback.** The player fetches the stream at play time; respond in milliseconds.
2. **Local first.** Default to on-NAS processing (Piper TTS, no cloud keys). Cloud is opt-in.
3. **Russian first, Polish woven in.** Primary language Russian; practical Polish for daily life.
4. **Config over code** for anything parents may want to change (schedule, phrases, voices).
5. **Small, independent apps.** One container per app; shared code in `libs/`.
6. **Spec-first.** Every app has a SPEC with acceptance criteria; decisions are recorded as ADRs.

## Apps
| App | Status | Description |
|---|---|---|
| [digest](../apps/digest/docs/SPEC.md) | Active | All-day digest card: daypart greeting, weather, remaining plan, countdowns, Polish word, riddle, song + `/digest/admin` |
| [remote](../apps/remote/docs/SPEC.md) | Active | Go Yoto telemetry daemon: persistent MQTT status & listening sessions, Prometheus player metrics, `/remote` web status & Yoto OAuth |
| evening | idea | Evening card: "tomorrow you have…" |
| voices | idea | Telegram bot: voice messages from grandparents land on a card |

See [ROADMAP.md](ROADMAP.md).

## Non-goals
- Custom player firmware or on-device code (not possible on Yoto).
- Public/multi-family hosting. This is for one family.
