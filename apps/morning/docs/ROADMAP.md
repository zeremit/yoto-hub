# Morning — Roadmap

## Done
- [x] Blocks: greeting, weather, schedule, countdown, polish_word, riddle, goodbye, music
- [x] Pluggable TTS (Piper default, Google optional)
- [x] Pre-render scheduling + instant serving + fallback (ADR 0003)
- [x] Pluggable text writer (`local` templates default, optional `llm` with automatic fallback; ADR 0004)
- [x] Daypart-aware digest (`morning` / `day` / `evening` / `night` tomorrow-plan mode, `/{token}/state`, independent weather LLM cache; ADR 0005)
- [x] Tests: blocks, scheduler, writer, API

## Next
- [ ] Verify streaming on the 1st-gen player; tune `length_scale` and pauses by ear
- [ ] Replace the example schedule with the real one; fill countdown dates
- [ ] Add a few kids' songs to the music folder
- [ ] Pre-generate richer phrase variants and mini-stories for words of the day directly into static YAML/templates (0 runtime tokens).
- [x] Expand `polish_words.yaml` (6+ bilingual idioms, science/school words, false friends) & `riddles_ru.yaml` (100+ riddles)

## Later
- [ ] **Additional language support** (e.g. English `en` word of the day / greeting alongside `ru` + `pl`):
  - generalise `polish_word` into a configurable `word_of_the_day` block per language;
  - derive `tts.warm_up(langs)` from config instead of hardcoded `["ru", "pl"]`;
  - allow configured `lang` tags in `LLMWriter` validation + add `en` voice defaults for Piper/Google.
- [ ] Calendar source for one-off events (iCal URL: Google / Synology / iCloud)
- [ ] Auto-play at wake-up time without a card (Yoto MQTT command) — may live in `remote`
- [ ] Custom 16×16 card icon
- [ ] Periodic cleanup of old files in `data/morning/tts-cache/` and `text-cache/`
