# Morning — Roadmap

## Done
- [x] Blocks: greeting, weather, schedule, countdown, polish_word, riddle, goodbye, music
- [x] Pluggable TTS (Piper default, Google optional)
- [x] Pre-render scheduling + instant serving + fallback (ADR 0003)
- [x] Pluggable text writer (`local` templates default, optional `llm` with automatic fallback; ADR 0004)
- [x] Tests: blocks, scheduler, writer, API

## Next
- [ ] Verify streaming on the 1st-gen player; tune `length_scale` and pauses by ear
- [ ] Replace the example schedule with the real one; fill countdown dates
- [ ] Add a few kids' songs to the music folder
- [ ] **Token optimisation for `llm` writer** (keep 1 LLM call/day instead of per-block calls, which repeat the system prompt and cost more):
  - exclude `weather` (or keep it template-based) from LLM rewriting so 20-minute morning weather checks do not re-trigger the LLM;
  - pre-generate richer phrase variants and mini-stories for words of the day directly into static YAML/templates (0 runtime tokens).
- [ ] **Expand word & riddle lists** (`polish_words.yaml`, `riddles_ru.yaml` — larger pool, seasonal/themed sets).

## Later
- [ ] **Additional language support** (e.g. English `en` word of the day / greeting alongside `ru` + `pl`):
  - generalise `polish_word` into a configurable `word_of_the_day` block per language;
  - derive `tts.warm_up(langs)` from config instead of hardcoded `["ru", "pl"]`;
  - allow configured `lang` tags in `LLMWriter` validation + add `en` voice defaults for Piper/Google.
- [ ] **Current day state (`/{token}/state` & daytime mode):**
  - expose JSON/UI state for parents & Home Assistant: current weather/clothing tips and today's schedule split into completed vs remaining activities;
  - optionally adapt audio greeting & schedule to the time of day (e.g. only mention remaining activities if card is tapped in the afternoon, with extended refresh window).
- [ ] Calendar source for one-off events (iCal URL: Google / Synology / iCloud)
- [ ] Auto-play at wake-up time without a card (Yoto MQTT command) — may live in `remote`
- [ ] Custom 16×16 card icon
- [ ] Periodic cleanup of old files in `data/morning/tts-cache/` and `text-cache/`
