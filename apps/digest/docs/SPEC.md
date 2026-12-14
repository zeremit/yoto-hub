# Digest (Day Digest) — Specification

- **Status:** Active, deployed on Synology
- **Owner:** parents · **Listener:** Tima, 6, Warsaw, Russian-speaking family, Polish kindergarten

## Goal
A Yoto card "Дайджест дня" that acts as a **live digest for the moment it is tapped**:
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
| S7 | Parent edits config / previews | Changes affecting the current episode apply within ~30 s via `digest.yaml` or `/digest/admin` (`ConfigStore`), while future-only or UI-only edits do not trigger an immediate re-render; `episode.txt`, `refresh`, `state`, and `/admin` available |

## Functional requirements
| ID | Block / Feature | Requirement | Acceptance criteria |
|---|---|---|---|
| FR-1 | `daypart` | Classify `now` into `morning` (05:00), `day` (12:00), `evening` (17:00), `night` (20:00); compute `target_date` (tomorrow for 20:00–23:59, today for 00:00–04:59) | `20:30` -> `night`, tomorrow; `01:00` -> `night`, today |
| FR-2 | `greeting` / `goodbye` | Adapt RU & PL greetings/goodbyes to `daypart`; weekday/weekend remarks on daytime modes | `evening` -> `Miłego wieczoru!`; `night` -> `Dobranoc!` |
| FR-3 | `weather` | Open-Meteo `forecast_days: 2` (`current` + `daily` + `hourly`: `weather_code`, `precipitation_probability`, `wind_gusts_10m`); today's current/max in `morning`/`day`/`evening`, tomorrow's min/max in `night`; inspect active waking hours (`07:00–21:00`, and `>= now.hour` for today) to announce expected phenomena (rain, snow, thunderstorm, fog, strong wind gusts >= 45 km/h) with hour-based timing in Russian words (falling back gracefully if `hourly` is absent); clothing & snow/rain/wind tips (`has_kindergarten`; rubber boots/raincoat only when `temp > 4°C`, otherwise umbrella & waterproof shoes); `LLMWriter` prompt preserves timing & phenomena | Temperatures & hours always in words (no digits); night-only rain (00:00–06:59 / 22:00–23:59) ignored; morning/day digests mention exact upcoming start/end hour for rain/snow/storm/fog/wind; freezing/near-freezing rain never suggests rubber boots |
| FR-4 | `schedule` | Distinguish **all-day** (`all_day: true` or omitted `time`) from **timed** (`HH:MM`) events; in `morning`/`day`/`evening`, keep all-day items and items with `time > now.time()`; in `night`, show `target_date` (tomorrow) items; dated items with `notify_days > 0` emit advance reminders `N` days ahead (`Через N дней / Послезавтра / Завтра`, speaking time if timed, skipped when `event_date == target_date`); enabled catalog `schedule.holidays` entries act on the holiday date itself (`day_off: true` replaces regular schedule & suppresses kindergarten, optional custom `title` & `note`) | At 18:05, 18:00 chess is omitted while all-day events stay; at 20:10, tomorrow's plan is read; `notify_days: 5` reminds `Через N дней / Послезавтра / Завтра [в …] — ...`; enabled `catholic:boze_cialo` with `day_off: true` replaces Thursday kindergarten automatically |
| FR-5 | `countdown` | Yearly (`MM-DD` / `dd/MM`), one-off (`YYYY-MM-DD` / `dd/MM/yyyy`), catalog/movable (`<tradition>:<slug>`, `easter[±N]`, `orthodox_easter[±N]`) events from `countdown.events`, **plus** enabled `schedule.holidays` entries with `countdown_days > 0` (`1..countdown_days` days before the holiday, using `HolidayDef.name`/`name_gen`, deduplicated with `countdown.events` and not repeated on day `0` when already spoken in `schedule`); sorted soonest-first, max 2 | "До Рождества осталось одиннадцать дней." / "До Пасхи осталось три дня." / custom `today_text`; a holiday configured with `day_off: true` and `countdown_days: 10` both cancels kindergarten on the day and counts down 10 days ahead without duplicate phrases |
| FR-6 | `polish_word` | 6+ bilingual-level Polish idiom, school/science word, or RU/PL false friend from `data/polish_words.yaml` in the morning, with short recap in `day`/`evening` (`recap_in`), skipped at `night` | `lang="pl"` segments; morning includes example, day/evening recaps without example, night omitted |
| FR-7 | `riddle` | One riddle per day from `data/riddles_ru.yaml`, pause to think, answer; morning only (`dayparts: [morning]`) | Pause = `think_seconds` (default 4); omitted in `day`, `evening`, `night` |
| FR-8 | `music` | Random song from mounted folder; **skipped during `night`** unless `play_at_night: true` | Missing folder or `night` -> `[]` |
| FR-9 | blocks | Configurable order via `blocks:`; optional `dayparts: [...]` filter per block; failing block skipped and logged | Blocks outside their `dayparts` are skipped cleanly |
| FR-10 | phrasing | Phrase variants chosen deterministically per `(date, daypart)` | Consistent within the same daypart |
| FR-11 | `writer` | Pluggable text writer (`local` default, or `llm`). `llm` rewrites `main` and `weather` separately, each cached on disk and falling back to templates on error | Weather change does not re-call LLM for `main` |
| FR-12 | `admin` auth | Protect `/admin*` via Google OAuth2 (`ADMIN_GOOGLE_CLIENT_ID`/`SECRET`, verified email in `ADMIN_ALLOWED_EMAILS`, `ADMIN_PUBLIC_URL` for Caddy prefix) or optional `ADMIN_DEV_PASSWORD`, issuing a 30-day HMAC-signed `HttpOnly` cookie; fail-closed (`503`) if unconfigured | Unauthenticated `/admin` -> `302 /admin/login`; API -> `401`; non-whitelisted Gmail -> `403` |
| FR-13 | `ConfigStore` | Overlay SQLite section overrides (`data/digest.db`: `config_overrides`, `store_meta.config_version`) onto `:ro` `digest.yaml` (preserving `${ENV_VAR}` secrets, stripping `api_key` on write; supports `holidays` provider settings too); expose section reset to YAML defaults | Saving a section bumps `config_version` and kicks `render_due`, which re-renders only if the active `config_digest` changed; never leaks or stores `.env` keys |
| FR-14 | `admin` UI | Four-tab web UI (`Control` / `AI, models & voice` / `Schedule & countdowns` / `DB`) with URL-hash tab persistence (`#control`, `#ai`, `#schedule`, `#db`), automatic live status/transcript refresh when switching back to `Control` (without resetting unsaved form edits on other tabs), and uniform **`dd/MM/yyyy`** (`dd/MM/yyyy HH:mm:ss` for render & error timestamps) date formatting across all UI fields and badges (replacing OS-locale-dependent date widgets): status/errors, `episode.txt` + audio player, `refresh` / `?no-cache=true`, editable model presets (`admin.models`), structured forms for weekly (`All day`/`At time`), dated (`dd/MM/yyyy`, `notify_days`, `replace`), a dedicated **Holidays** checklist grouped by tradition (`schedule.holidays` with next computed date in `dd/MM/yyyy`, `enabled`, `day_off`, `title`, `note`, and `countdown_days`), and `countdown` (`window_days` default + per-event override, `date` `dd/MM` / `dd/MM/yyyy` / `MM-DD` / `YYYY-MM-DD` / `<tradition>:<slug>`, `name`, `name_gen`, optional `today_text`), raw SQLite table viewer | All displayed dates/timestamps use `dd/MM/yyyy` (`HH:mm:ss`); all saves validate inputs (`HH:MM`, `dd/MM/yyyy`/`YYYY-MM-DD` dates, holiday IDs, and `countdown` specs -> `422` on invalid); reloading `/admin#schedule` opens directly on `Schedule & countdowns`; switching back to `Control` shows latest status/transcript without page reload |
| FR-15 | `admin` i18n | `RU \| EN` UI-only switcher persisted in `localStorage` (browser language fallback on first visit) across both `/admin/login` and `/admin`, preserving digest content, loaded transcript/DB tables, and unsaved form edits on toggle | Switching `RU ↔ EN` translates labels, weekdays, placeholders, and toasts without reloading the page or overwriting loaded transcript/DB content |
| FR-16 | `holidays` catalog | Pluggable `yoto_common.holidays` registry exporting structured holiday definitions (`HolidayDef`: `id`, `tradition`, RU/EN tradition labels, `name`, `name_gen`, `default_day_off`, `rule`, pure `resolver(year)`). Built-in traditions: `catholic` (`tlusty_czwartek`, `easter`, `lany_poniedzialek`, `boze_cialo`, `wigilia`, `boze_narodzenie`), `orthodox` (`easter`, `christmas`), and `polish` (`nowy_rok`, `trzech_kroli`, `swieto_pracy`, `konstytucja_3_maja`, `wniebowziecie`, `wszystkich_swietych`, `niepodleglosci`, `sylwester`). Additional religions/traditions can be registered via `holidays.providers` (`module:Class`) | Every built-in holiday resolves purely in Python with zero network calls; `/admin/api/state` exposes the live exported catalog with each holiday's next date |
| FR-17 | Prometheus metrics | Expose shared hub & digest metrics via `yoto_common.metrics` on a separate internal HTTP port (`METRICS_PORT`, `9108` in Docker, `0` = disabled) never routed through `gateway`; covers Yoto playback requests (`episode`/`fallback`/`503`), render counts/duration/errors, live episode freshness & cache disk usage (`StateCollector`), LLM calls/cache/fallbacks, uncached TTS segment syntheses & character counts, Open-Meteo status, and normalized HTTP status counts (never leaking `SECRET_TOKEN` in labels) | Scraping `:{METRICS_PORT}/metrics` returns Prometheus text `0.0.4` with live `yoto_episode_fresh`, `yoto_playback_requests_total`, `yoto_tts_chars_total`, etc.; public gateway returns `404` on `/digest/metrics`; `SECRET_TOKEN` never appears in metric output |
| FR-18 | `block_offsets` | Record cumulative `[start, end]` timestamps per content block during `render_mp3` (`yoto_common.audio`) and persist them in `meta.json` / `last_render.block_offsets` in `/{token}/state` (supporting both `local` and `llm` writers) | After rendering an episode, `/{token}/state` includes ordered `block_offsets` covering `weather`, `polish_word`, `riddle`, `music`, etc. |

## Rendering & serving (see ADR 0003 & 0005)
| ID | Requirement |
|---|---|
| R-1 | Re-render on: missing file, new day, change in active `config_digest(config, now)` (covers only inputs affecting the current episode: active `daypart`/`target_date` schedule & holidays matching `target_date` or within their `countdown_days`/`notify_days` window, in-window `countdown`, active `blocks`, `child`/`location`/`fallback`, active `writer`/`llm`/`tts`/`audio`/`music`), daypart change, remaining-schedule change (an event just passed), or weather check interval. Edits to future days/future `dates`, out-of-window holidays, inactive providers, `admin.models`, or `render.*` timing do **not** trigger an immediate re-render |
| R-2 | Weather check interval: configurable inside morning window (default 20 min, 06:00–10:00) and daytime interval (default 60 min, 10:00–22:00) |
| R-3 | Serving (`episode.mp3`) never renders; stale/missing -> `fallback.mp3` + background kick |
| R-4 | Render state persisted in `data/out/meta.json` (includes `daypart`, `schedule_key`, `config_version`, `config_digest`, and `block_offsets`) |
| R-5 | `ConfigStore` overlays SQLite overrides (`data/digest.db`) onto read-only YAML without storing `.env` secrets |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-1 | Time to first byte of `episode.mp3` ≤ 300 ms on the NAS (target < 50 ms) |
| NFR-2 | Episode length 1.5–3 min (without song) |
| NFR-3 | Works without cloud keys (`local` writer + `piper` TTS, Open-Meteo keyless) |
| NFR-4 | URL contains a secret token (≥ 16 chars); wrong token -> 404 |
| NFR-5 | Fresh `episode.mp3` uses `Cache-Control: no-cache, must-revalidate` (with `ETag` + HTTP `Range` support); `fallback.mp3` and `episode.txt` use `Cache-Control: no-store` |
| NFR-6 | Config changes apply without restart |

## Endpoints (behind gateway prefix `/digest`)
| Method | Path | Purpose |
|---|---|---|
| GET/HEAD | `/{token}/episode.mp3` | Stream for the Yoto card |
| GET | `/{token}/episode.txt` | Transcript of the current episode |
| GET | `/{token}/state` | Current JSON state: `serving`, `daypart`, `target_date`, `last_render` (`rendered_at`, `block_offsets`, `writer` incl. `fallback`, `tts`), `weather`, `schedule` |
| GET | `/{token}/refresh` | Re-render now (waits; `?no-cache=true` bypasses `text-cache`), returns transcript |
| GET | `/health` | Render status: `fresh`, `daypart`, `rendered_at`, `render_seconds`, `next_render`, … |
| GET | `/admin`, `/admin/login`, `/admin/auth/*` | Parent admin UI & Google OAuth login (fail-closed if auth env vars are unset) |
| GET/POST | `/admin/api/state`, `/admin/api/config`, `/admin/api/config/reset`, `/admin/api/refresh`, `/admin/api/episode.mp3`, `/admin/api/db` | Cookie-authenticated parent API for models, settings, schedule, manual refresh, audio preview & raw SQLite inspection |
| GET | `:{METRICS_PORT}/metrics` (internal port, default `9108` in Docker) | Prometheus text `0.0.4` scrape endpoint (never proxied by `gateway`) |
