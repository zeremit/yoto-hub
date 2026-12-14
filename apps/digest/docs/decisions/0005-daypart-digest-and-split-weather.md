# 0005. Daypart-aware digest and independent weather rewriting

- **Status:** accepted (amends [0003](0003-prerender-schedule.md) and [0004](0004-pluggable-text-writer.md))
- **Date:** 2026-12-14

## Context
A morning-only digest sounds stale if Tima taps the card in the afternoon or before bed:
it still says "Доброе утро", mentions events that already started (e.g. 08:30 kindergarten
at 16:00), and does not tell him about tomorrow in the evening. Also, checking weather
frequently throughout the day shouldn't re-run the LLM for the entire episode.

## Decision
1. **Four dayparts** (local time, configurable):
   - `morning` (05:00–11:59): morning greeting, remaining today's schedule, today's weather, `Miłego dnia!`.
   - `day` (12:00–16:59): daytime greeting, remaining today's schedule, current weather, `Miłego dnia!`.
   - `evening` (17:00–19:59): evening greeting, remaining today's schedule, current weather, `Miłego wieczoru!`.
   - `night` (20:00–04:59): bedtime greeting, **tomorrow's** schedule and **tomorrow's** weather, `Dobranoc!`, music skipped.
   Events whose start `time` is `<= now.time()` are treated as already started/passed and omitted.
2. **Pre-render triggers** (`scheduler.py`):
   - Crossing a daypart boundary (`05:00`, `12:00`, `17:00`, `20:00`);
   - Change in the remaining schedule (as soon as an event's start time passes);
   - Weather refresh interval (every 20 min in 06:00–10:00, every 60 min in 10:00–22:00);
   - New day, config edit, or missing file.
3. **Split LLM rewriting (`morning/writer/llm.py`):**
   - `main` segments (greeting, schedule, countdown, Polish word, riddle, goodbye) are cached by
     `(date, daypart, style, model, main_facts)` -> at most ~4–5 LLM calls/day.
   - `weather` segments are rewritten in a separate short LLM call cached by
     `(target_date, daypart, model, weather_facts)` -> 0 extra LLM calls if weather didn't change,
     and no full-episode rewrite when it does. Both fall back independently to templates.
4. Keep the existing `/morning/{token}/episode.mp3` URL so existing cards keep working.

## Consequences
- Every tap plays an up-to-date digest for that exact time of day in milliseconds.
- Fits comfortably inside Gemini Free Tier daily request limits.
- Night mode prepares Tima calmly for tomorrow without bedtime music.
