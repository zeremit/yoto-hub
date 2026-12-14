# 0004. Pluggable text writer with automatic fallback to local templates

- **Status:** accepted (amends [0001](0001-templates-no-llm.md)); extended by [0005](0005-daypart-digest-and-split-weather.md) (split weather rewriting)
- **Date:** 2026-12-12

## Context
Templates from ADR 0001 are free and deterministic, but episodes sound repetitive day to
day. A Synology DS718+ (Celeron J3455, no GPU) cannot run a decent local LLM, whereas a
cloud LLM API (e.g. Gemini Flash or OpenAI-compatible) costs cents per month for one call
a day.

## Decision
Extract text generation into a pluggable `TextWriter` module (`morning/writer/`), backed by
shared `yoto_common.llm` providers (`gemini`, `openai`, or `"module:Class"`):
- `writer.provider: local` (default) uses template segments as-is — works offline with no keys.
- `writer.provider: llm` runs the deterministic blocks first to collect verified facts
  (date, weather, schedule, countdowns, Polish word, riddle), then asks the LLM to rewrite
  the spoken script in a fresh daily style as structured `ru`/`pl` segments.
- Music (`audio_file`) segments bypass the writer.
- LLM responses are cached on disk keyed by `(date, writer_config, facts_hash)`, so 20-minute
  weather checks only re-call the LLM if weather/facts actually changed.
- **Automatic fallback:** on any error (missing key, network/API error, invalid JSON, missing
  Polish segment, implausible length), log a warning and serve the local template segments.

## Consequences
- Zero-config offline default stays intact.
- Upgrading to lively LLM scripts is a config change + API key.
- Episodes never fail because of an LLM outage.
- Switching LLM providers (or pointing at Ollama on a Mac via `openai` `base_url`) needs no
  code changes.
