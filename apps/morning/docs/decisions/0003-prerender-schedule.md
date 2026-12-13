# 0003. Pre-render on a schedule; never render on request

- **Status:** accepted; extended by [0005](0005-daypart-digest-and-split-weather.md) (daypart & event transitions)
- **Date:** 2026-12-11

## Context
The player fetches the stream URL at play time and expects audio promptly. Rendering takes
~0.6 s on a Mac with a warm TTS cache, but an estimated 3–15 s on a Synology Celeron with
a cold cache — long enough for buffering errors. Options:

| | Render on tap | Cron once a day | **Hybrid** |
|---|---|---|---|
| Tap latency | 3–15 s | ~0 | ~0 |
| Fresh weather | yes | no | every 20 min in the morning |
| Config edits | instant | next day | ~30 s |
| NAS was off | ok | stale | fallback + background render |

## Decision
Hybrid, scheduled in-process (no external cron):
- full render at `daily_at` (05:30), re-render every 20 min within 06:00–10:00,
  plus on new day / config change / missing file;
- the endpoint serves the ready file; if stale, serves a short fallback and kicks a render;
- render state persisted in `meta.json`.

## Consequences
- Tap latency is file-serving latency (milliseconds).
- During the first minutes after a cold start the child may hear the fallback.
- Weather may be up to 20 min old — acceptable.
- Scheduling logic is a pure function -> fully unit-tested.
