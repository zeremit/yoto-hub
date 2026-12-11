# 0000. Python as the primary language

- **Status:** accepted
- **Date:** 2026-12-11

## Context
The player cannot run custom code; everything runs server-side and talks to Yoto via
REST/MQTT and plain HTTPS, so any language works. Candidates: Python, TypeScript, Go,
or a Python + Go mix.

## Decision
Python for all apps for now.

- Piper (local TTS) is a Python library — no glue needed.
- A community Python client for the Yoto API/MQTT exists (`yoto_api`, used by Home Assistant).
- Simple multi-arch Docker images (Synology Intel and ARM).
- Serving a pre-rendered file is equally fast in any language — latency is solved by
  pre-rendering (morning ADR 0003), not by the language.

## Consequences
- One toolchain, one test runner.
- **Go stays an option** for a future separate service (e.g. `remote` with a long-lived
  MQTT connection and web UI). The per-app container boundary (ADR 0001) allows it.
