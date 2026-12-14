# AGENTS.md — apps/digest

App-specific rules. Hub rules in `../../AGENTS.md` apply too.

## Read first
- `docs/SPEC.md` — requirements and acceptance criteria (**two-phase spec gate**: for new features/behaviour changes, update `SPEC.md` first and wait for user approval before touching code; see `../../AGENTS.md`).
- `docs/ARCHITECTURE.md` — blocks, rendering lifecycle, endpoints.

## Rules
- **`/{token}/episode.mp3` must never render synchronously.** It only picks a ready file
  (`scheduler.choose_file`) and may `kick()` the background loop. See ADR 0003.
- Scheduling logic lives in `digest/scheduler.py` as **pure functions** (no clock, no I/O) —
  keep it that way and cover changes with `tests/test_scheduler.py`.
- New content block:
  1. `digest/blocks/<name>.py` with `@block("<name>")` returning `list[Segment]`;
  2. import it in `digest/blocks/__init__.py`;
  3. add it to `config.example.yaml` (`blocks:` + its config section);
  4. describe it in `docs/SPEC.md` (FR + acceptance criteria);
  5. tests in `tests/test_blocks.py` (mock HTTP with `httpx.MockTransport`).
- Blocks must be **deterministic per day** — use `ctx.rng` / `ctx.pick()`, never `random` directly.
- Blocks must **fail soft**: on external errors return `[]` (the episode still plays).
- Text writers (`digest/writer/`) must **always fall back to local template segments**
  on any error or invalid output (ADR 0004).
- Russian numbers/dates/times: use `yoto_common.ru_text` — never put digits into TTS text.
- Phrases are for a 6-year-old: short sentences, warm tone, no sarcasm.
- Polish text must be marked `lang="pl"` so the Polish voice reads it.
