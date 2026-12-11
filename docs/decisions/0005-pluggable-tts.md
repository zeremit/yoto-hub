# 0005. Pluggable TTS, local Piper by default

- **Status:** accepted
- **Date:** 2026-12-11

## Context
Spoken text is synthesized. Options: local Piper (free, offline, slightly robotic) or cloud
(Google/Azure: near-natural, needs an API key, tiny cost). Parents want local by default
with the option to switch.

## Decision
`yoto_common.tts.TTSProvider` interface + registry. Config `tts.provider`:
`piper` (default) | `google` | `"module:Class"` for custom providers.
Voices are per language (`ru`, `pl`). Piper voices auto-download from Hugging Face on first use.

## Consequences
- Switching voice/provider is a config change.
- Synthesized phrases are cached on disk by (provider, voice, lang, text, settings), so
  re-renders only synthesize changed text (e.g. the weather line).
- Piper models (~60 MB each) live in `data/<app>/voices`.
