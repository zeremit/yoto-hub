# Morning — Roadmap

## Done
- [x] Blocks: greeting, weather, schedule, countdown, polish_word, riddle, goodbye, music
- [x] Pluggable TTS (Piper default, Google optional)
- [x] Pre-render scheduling + instant serving + fallback (ADR 0003)
- [x] Pluggable text writer (`local` templates default, optional `llm` with automatic fallback; ADR 0004)
- [x] Daypart-aware digest (`morning` / `day` / `evening` / `night` tomorrow-plan mode, `/{token}/state`, independent weather LLM cache; ADR 0005)
- [x] Automatic daily cleanup of unused `tts-cache/` and `text-cache/` files (`render.cache_days`, refreshes `mtime` on cache hits)
- [x] Tests: blocks, scheduler, writer, API

## Next
- [ ] Verify streaming on the 1st-gen player; tune `length_scale` and pauses by ear
- [ ] Replace the example schedule with the real one; fill countdown dates
- [ ] Add a few kids' songs to the music folder
- [ ] Pre-generate richer phrase variants and mini-stories for words of the day directly into static YAML/templates (0 runtime tokens).
- [x] Expand `polish_words.yaml` (6+ bilingual idioms, science/school words, false friends) & `riddles_ru.yaml` (100+ riddles)

## Later
- [ ] **New digest content blocks** (kept short & varied by daypart/weekday so runtime stays 1.5–3 min):
  - **Fact of the day / "True or false"** (`day`/`evening`, when there is no riddle);
  - **Secret mission (`morning`) & Bedtime gratitude (`night`)** ("remember the best thing that happened today");
  - **Parent note / audio snippet** for a specific date (text in config/UI or audio file in folder);
  - optional weekday specials: **RU/PL tongue twister** (speech-therapist days), **chess minute** (Mondays), **full-moon / sky watch** (`night`).
- [ ] **Additional language support** (e.g. English `en` word of the day / greeting alongside `ru` + `pl`):
  - generalise `polish_word` into a configurable `word_of_the_day` block per language;
  - derive `tts.warm_up(langs)` from config instead of hardcoded `["ru", "pl"]`;
  - allow configured `lang` tags in `LLMWriter` validation + add `en` voice defaults for Piper/Google.
- [ ] Calendar source for one-off events (iCal URL: Google / Synology / iCloud)
- [ ] **Admin UI with auth & pluggable `ConfigStore` (YAML + SQLite):**
  - extract `ConfigStore` (`load()`, `version()`, `save()`) from `service.py` / `scheduler.py` (replacing raw `config_mtime`) so schedule, countdowns, and words/riddles can move to SQLite (or a hybrid YAML + SQLite store) while secrets stay in `.env`;
  - mobile-friendly parents' web UI (`/morning/admin`) protected by login + signed cookie (or separate subdomain with NPM Access List).
- [ ] **Listening history & playback progress in SQLite (HTTP + Yoto MQTT `device/{deviceId}/data/events`):**
  - combine HTTP stream fetches (`GET /{token}/episode.mp3`, separate from `/{token}/preview.mp3`) with live Yoto MQTT `playbackStatus`, `position`, and `trackLength` (verify 1st-gen player support and disable card resume so new renders start from `0s`);
  - record per-block timestamp offsets during `render_mp3` to know which blocks (weather, word, riddle) were actually heard vs cut short;
  - only skip/advance the riddle and switch `polish_word` to recap once those blocks were actually heard (so partial listens keep unheard blocks for next time);
  - when a digest is finished, optionally pre-render an immediate "repeat / no new news yet" variant (e.g. offer replay or bonus riddle/music instead of repeating the same news);
  - track render history (provider, fallback status, duration) for diagnostics.
- [ ] Auto-play at wake-up time without a card (Yoto MQTT command) — may live in `remote`
- [ ] **Dynamic 16×16 weather & temperature icon on the player screen:**
  - generate 16×16 RGBA PNG (`iconUrl16x16`) or short 2–8 frame animated GIFs (sun, rain, snow, moon + 3×5 pixel temperature alternating frames) and test compatibility on the 1st-gen player;
  - support uploading icons via Yoto API (`autoConvert=false` for GIFs) and/or serving live `/{token}/icon.png`.
