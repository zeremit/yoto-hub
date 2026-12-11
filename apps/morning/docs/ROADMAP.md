# Morning — Roadmap

## Done
- [x] Blocks: greeting, weather, schedule, countdown, polish_word, riddle, goodbye, music
- [x] Pluggable TTS (Piper default, Google optional)
- [x] Pre-render scheduling + instant serving + fallback (ADR 0003)
- [x] Tests: blocks, scheduler, API

## Next
- [ ] Deploy and measure real `render_seconds` on the NAS (`/health`)
- [ ] Verify streaming on the 1st-gen player; tune `length_scale` and pauses by ear
- [ ] Replace the example schedule with the real one; fill countdown dates
- [ ] Add a few kids' songs to the music folder

## Later
- [ ] Calendar source for one-off events (iCal URL: Google / Synology / iCloud)
- [ ] Auto-play at wake-up time without a card (Yoto MQTT command) — may live in `remote`
- [x] Pluggable text writer (`local` templates default, optional `llm` with automatic fallback; ADR 0004)
- [ ] Expand `polish_words.yaml` / `riddles_ru.yaml` (seasonal sets)
- [ ] Custom 16×16 card icon
