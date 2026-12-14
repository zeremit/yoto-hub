# Morning (Day Digest) — Specification

- **Status:** Active, deployed on Synology
- **Owner:** parents · **Listener:** Tima, 6, Warsaw, Russian-speaking family, Polish kindergarten

## Goal
A Yoto card "Доброе утро" that acts as a **live digest for the moment it is tapped**:
greeting adapted to the time of day, relevant weather and clothing advice, only upcoming
events (or tomorrow's plan after 20:00), countdowns, a Polish word of the day, a riddle,
and a song (skipped at bedtime).

## Scenarios
| ID | Scenario | Expected |
|---|---|---|
| S1 | Morning (05:00–11:59) | "Доброе утро", today's weather, upcoming events today, Polish word, riddle, `Miłego dnia!`, song |
| S2 | Afternoon / evening (12:00–19:59) | "Добрый день / вечер", current weather, only events whose `time > now`; short recap of today's Polish phrase, no riddle |
| S3 | Bedtime / night (20:00–04:59) | Calm greeting, tomorrow's weather forecast, tomorrow's schedule ("Завтра…"), `Dobranoc!`; no riddle, no Polish word, no music |
| S4 | Weekend / holiday | "Ура, выходной!" (morning/day), no kindergarten mentions anywhere |
| S5 | NAS was off / cold start | Tap plays the short fallback immediately; fresh episode is ready within a minute |
| S6 | Internet / LLM down | Weather omitted if API fails; LLM writer falls back to templates without breaking playback |
| S7 | Parent edits config / previews | Changes apply within ~30 s via `digest.yaml` or `/digest/admin` (`ConfigStore`); `episode.txt`, `refresh`, `state`, and `/admin` available |

## Functional requirements
| ID | Block / Feature | Requirement | Acceptance criteria |
|---|---|---|---|
| FR-1 | `daypart` | Classify `now` into `morning` (05:00), `day` (12:00), `evening` (17:00), `night` (20:00); compute `target_date` (tomorrow for 20:00–23:59, today for 00:00–04:59) | `20:30` -> `night`, tomorrow; `01:00` -> `night`, today |
| FR-2 | `greeting` / `goodbye` | Adapt RU & PL greetings/goodbyes to `daypart`; weekday/weekend remarks on daytime modes | `evening` -> `Miłego wieczoru!`; `night` -> `Dobranoc!` |
| FR-3 | `weather` | Open-Meteo `forecast_days: 2`; today's current/max in `morning`/`day`/`evening`, tomorrow's min/max in `night`; clothing & snow/rain tips (`has_kindergarten`) | Temperatures in words; snow tip skips kindergarten on weekends/holidays/day/evening |
| FR-4 | `schedule` | In `morning`/`day`/`evening`, show only items with `time > now.time()` (plus untimed items); in `night`, show `target_date` (tomorrow) items; dated items with `notify_days > 0` emit advance reminders `N` days ahead (default `0`, skipped when `event_date == target_date`); handle "no items" vs "all done for today" | At 18:05, 18:00 chess is omitted; at 20:10, tomorrow's plan is read; `notify_days: 5` reminds `Через N дней / Послезавтра / Завтра — ...` |
| FR-5 | `countdown` | Yearly (`MM-DD`) or one-off (`YYYY-MM-DD`) events within `window_days`; max 2 | "До Рождества осталось одиннадцать дней." / "Завтра …!" / custom `today_text` |
| FR-6 | `polish_word` | 6+ bilingual-level Polish idiom, school/science word, or RU/PL false friend from `data/polish_words.yaml` in the morning, with short recap in `day`/`evening` (`recap_in`), skipped at `night` | `lang="pl"` segments; morning includes example, day/evening recaps without example, night omitted |
| FR-7 | `riddle` | One riddle per day from `data/riddles_ru.yaml`, pause to think, answer; morning only (`dayparts: [morning]`) | Pause = `think_seconds` (default 4); omitted in `day`, `evening`, `night` |
| FR-8 | `music` | Random song from mounted folder; **skipped during `night`** unless `play_at_night: true` | Missing folder or `night` -> `[]` |
| FR-9 | blocks | Configurable order via `blocks:`; optional `dayparts: [...]` filter per block; failing block skipped and logged | Blocks outside their `dayparts` are skipped cleanly |
| FR-10 | phrasing | Phrase variants chosen deterministically per `(date, daypart)` | Consistent within the same daypart |
| FR-11 | `writer` | Pluggable text writer (`local` default, or `llm`). `llm` rewrites `main` and `weather` separately, each cached on disk and falling back to templates on error | Weather change does not re-call LLM for `main` |

## Rendering & serving (see ADR 0003 & 0005)
| ID | Requirement |
|---|---|
| R-1 | Re-render on: missing file, new day, config edit, daypart change, remaining-schedule change (an event just passed), or weather check interval |
| R-2 | Weather check interval: configurable inside morning window (default 20 min, 06:00–10:00) and daytime interval (default 60 min, 10:00–22:00) |
| R-3 | Serving (`episode.mp3`) never renders; stale/missing -> `fallback.mp3` + background kick |
| R-4 | Render state persisted in `data/out/meta.json` (includes `daypart`, `schedule_key`, and `config_version`) |
| R-5 | `ConfigStore` overlays SQLite overrides (`data/digest.db`) onto read-only YAML without storing `.env` secrets |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-1 | Time to first byte of `episode.mp3` ≤ 300 ms on the NAS (target < 50 ms) |
| NFR-2 | Episode length 1.5–3 min (without song) |
| NFR-3 | Works without cloud keys (`local` writer + `piper` TTS, Open-Meteo keyless) |
| NFR-4 | URL contains a secret token (≥ 16 chars); wrong token -> 404 |
| NFR-5 | `Cache-Control: no-store`; HTTP Range supported |
| NFR-6 | Config changes apply without restart |

## Endpoints (behind gateway prefix `/digest`)
| Method | Path | Purpose |
|---|---|---|
| GET/HEAD | `/{token}/episode.mp3` | Stream for the Yoto card |
| GET | `/{token}/episode.txt` | Transcript of the current episode |
| GET | `/{token}/state` | Current JSON state: `serving`, `daypart`, `target_date`, `last_render` (`rendered_at`, `writer` incl. `fallback`, `tts`), `weather`, `schedule` |
| GET | `/{token}/refresh` | Re-render now (waits; `?no-cache=true` bypasses `text-cache`), returns transcript |
| GET | `/health` | Render status: `fresh`, `daypart`, `rendered_at`, `render_seconds`, `next_render`, … |
| GET | `/admin`, `/admin/login`, `/admin/auth/*` | Parent admin UI & Google OAuth login (fail-closed if auth env vars are unset) |
| GET/POST | `/admin/api/state`, `/admin/api/config`, `/admin/api/config/reset`, `/admin/api/refresh`, `/admin/api/episode.mp3` | Cookie-authenticated parent API for models, settings, schedule, manual refresh & audio preview |
