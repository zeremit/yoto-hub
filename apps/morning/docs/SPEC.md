# Morning — Specification

- **Status:** MVP implemented, not yet deployed
- **Owner:** parents · **Listener:** Tima, 6, Warsaw, Russian-speaking family, Polish kindergarten

## Goal
A Yoto card "Доброе утро": when Tima taps it in the morning he hears a 1.5–3 minute
personalised show in Russian with Polish bits — what day it is, what to wear, what's on
today, what's coming up, one useful Polish word, a riddle and a song.

## Scenarios
| ID | Scenario | Expected |
|---|---|---|
| S1 | Weekday morning, NAS up | Full episode: greeting, weather, kindergarten + activities, countdown, Polish word, riddle, goodbye, song |
| S2 | Weekend | "Ура, выходной!", no kindergarten mentions anywhere (weather, polish word, schedule) |
| S3 | Holiday / special date | One-off items from `schedule.dates`; countdown says "Завтра…" / "Сегодня…!" |
| S4 | NAS was off overnight / first start | Tap plays the short fallback immediately; fresh episode is ready within a minute |
| S5 | Internet down | Episode without the weather block; everything else plays |
| S6 | Parent edits config | Next render (within ~30 s) reflects the change, no restart |
| S7 | Parent wants a preview | `/{token}/episode.txt` shows the transcript; `/{token}/refresh` re-renders |

## Functional requirements
| ID | Block | Requirement | Acceptance criteria |
|---|---|---|---|
| FR-1 | `greeting` | Greet by name, say weekday and date in words; Monday/Friday/weekend remarks; Polish "Dzień dobry, {name_pl}!" | "Сегодня пятница, одиннадцатое декабря." — date as ordinal neuter + month genitive |
| FR-2 | `weather` | Open-Meteo current + daily max for configured location; plain description; clothing advice by temperature; rain/snow advice (kindergarten-aware) | Temperatures spelled out with correct plural ("плюс три градуса"); snow tip doesn't mention kindergarten on weekends/holidays; API error -> block omitted |
| FR-3 | `schedule` | Weekly items + one-off dates (`list` adds, `{replace: true}` replaces); sorted by time; time in child-friendly words; who / what to bring / note | "В четыре часа дня — логопед, Анна Сергеевна. Не забудь взять тетрадку…" ; empty day -> "свободный день" line |
| FR-4 | `countdown` | Yearly (`MM-DD`) or one-off (`YYYY-MM-DD`) events within `window_days`; max 2 | "До Нового года остался двадцать один день." / "Завтра …!" / custom `today_text` |
| FR-5 | `polish_word` | One word/phrase per day from `data/polish_words.yaml`: Polish -> Russian meaning -> Polish again -> example sentence | Polish segments use the Polish voice; same word all day; cycles through list |
| FR-6 | `riddle` | One riddle per day from `data/riddles_ru.yaml`, pause to think, answer | Pause = `think_seconds` (default 4) |
| FR-7 | `goodbye` | Warm goodbye + optional `extra` line + "Miłego dnia!" | — |
| FR-8 | `music` | Random song (per day) from the mounted music folder; optional trim with fade-out and volume | Missing/empty folder -> block omitted |
| FR-9 | blocks | Order and options configurable via `blocks:`; unknown/failing block is skipped and logged | Episode still renders |
| FR-10 | phrasing | Phrase variants chosen deterministically per day | Same text for re-renders within a day (except weather values) |
| FR-11 | `writer` | Pluggable text writer (`local` default, or `llm` via `gemini`/`openai`/custom) rewrites template facts into varied daily scripts while preserving `pl` segments and music | `local` needs no keys; `llm` caches by `(date, facts)` and falls back to `local` on any API/validation error |

## Rendering & serving (see ADR 0003)
| ID | Requirement |
|---|---|
| R-1 | Full render daily at `render.daily_at` (default 05:30) |
| R-2 | Re-render every `window.every_minutes` (20) inside `window` (06:00–10:00) |
| R-3 | Render on new day, config change, or missing episode |
| R-4 | Serving never renders. Stale or missing episode -> serve `fallback.mp3` and trigger a background render. `stale_behavior: yesterday` serves the old episode instead |
| R-5 | Nothing ready at all (very first start) -> `503` + `Retry-After: 60` |
| R-6 | Render state persisted in `data/out/meta.json`; survives restarts |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-1 | Time to first byte of `episode.mp3` ≤ 300 ms on the NAS (target < 50 ms) |
| NFR-2 | Episode length 1.5–3 min (without song) |
| NFR-3 | Works without any cloud keys (Piper local TTS, Open-Meteo keyless) |
| NFR-4 | URL contains a secret token (≥ 16 chars); wrong token -> 404 |
| NFR-5 | `Cache-Control: no-store`; HTTP Range supported |
| NFR-6 | Config changes apply without restart |

## Endpoints (behind gateway prefix `/morning`)
| Method | Path | Purpose |
|---|---|---|
| GET/HEAD | `/{token}/episode.mp3` | Stream for the Yoto card |
| GET | `/{token}/episode.txt` | Transcript of the current episode |
| GET | `/{token}/refresh` | Re-render now (waits), returns transcript |
| GET | `/health` | Render status: `fresh`, `rendered_at`, `render_seconds`, `next_render`, … |

## Non-goals (v1)
- Running a local LLM on the DS718+ CPU (too slow; cloud/LAN API is supported via `writer`).
- Calendar integration (planned, see ROADMAP).
- Evening card (separate app).
- Per-request personalisation.
