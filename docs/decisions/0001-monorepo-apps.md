# 0001. Monorepo with one container per app

- **Status:** accepted
- **Date:** 2026-12-11

## Context
The morning card is the first of several planned Yoto apps (remote, evening, voices).
They share code (TTS, audio, Yoto API) and deployment (one NAS, one domain).

## Decision
A single repository `yoto-hub`:
- `apps/<name>/` — each app is its own Docker container with its own `AGENTS.md`, `docs/`, tests.
- `libs/yoto_common/` — shared Python package, installed into each app image.
- `docs/` — hub-level specs; app specs live inside the app folder ("docs next to code").
- Apps never import each other.

Folder named `apps/`, not `plugins/`, because "plugin" already means a pluggable
module inside an app (e.g. TTS providers).

## Consequences
- One clone, one `docker compose up`, one test run.
- A shared-lib change can affect all apps -> the lib has its own tests.
- Docker build context is the repo root (Dockerfiles copy `libs/` + their app).
