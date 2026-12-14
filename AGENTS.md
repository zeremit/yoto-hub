# AGENTS.md — yoto-hub

Rules for AI agents (and humans) working in this repository.
App folders have their own `AGENTS.md` with additional, app-specific rules.

## What this is
A monorepo of small self-hosted apps for a **Yoto Player** (kids' audio player).
Apps run as Docker containers on a Synology NAS behind a Caddy gateway and Nginx Proxy
Manager (TLS); images are built by GitHub Actions and pulled from GHCR. The
player streams audio from them via Yoto "Make Your Own" cards with `stream` tracks.
Start with `docs/VISION.md` and `docs/ARCHITECTURE.md`.

## Where things live
| Path | Purpose |
|---|---|
| `docs/` | Hub-level specs: vision, shared architecture, roadmap of apps, ADRs |
| `apps/<name>/` | One app = one container. Own `AGENTS.md`, `docs/`, `Dockerfile`, tests |
| `libs/` | Shared code: one installable project (`pyproject.toml`, `tests/`); package `yoto_common/` = TTS providers, audio rendering, Russian text, Yoto API client |
| `tools/` | CLI helpers run on a laptop (e.g. `yoto_card.py`) |
| `gateway/` | Caddy image: path routing `/<app>/*` -> `<app>:8080` |
| `deploy/` | Production compose + `.env.example` for the NAS (pre-built images) |
| `.github/workflows/` | CI: tests, then build & push images to GHCR |

**Docs live next to the code they describe.** Cross-app concerns go to `docs/`;
app-only concerns go to `apps/<name>/docs/`.

## Workflow (spec-first gate)
For any new feature or behaviour change, work in **two separate phases** (never edit code and `SPEC.md` in the same step unless the user explicitly asks to skip approval; small bugfixes/typos that don't change behaviour are exempt):
1. New idea -> add to the relevant `ROADMAP.md` (hub for new apps, app for features).
2. **Phase 1 — Spec only (STOP for approval):** update `SPEC.md` (scenarios, FR, acceptance criteria) and, if choosing between architectural alternatives, write a short ADR in `decisions/` (`NNNN-title.md`: Context / Decision / Consequences). Never rewrite accepted ADRs; supersede them with a new one. **Do NOT edit code yet** — show the spec changes and wait for the user's "ok / proceed".
3. **Phase 2 — Implement + tests:** only after spec approval, write code and tests.
4. Update `ARCHITECTURE.md`, `README.md`, `config.example.yaml`, and the `ROADMAP.md` status.
5. Run `make test` (`.venv/bin/pytest`) — it must pass before you call the task done.
6. Commit locally, and **do not `git push`** unless the user explicitly asks to push.

## Conventions
- **Language:** Python 3.12 in containers (code must stay 3.9-compatible for local dev on macOS).
- **English** for code, comments, docs, commit messages. User-facing phrases (what the child
  hears) are Russian/Polish and live in config/data files or block templates.
- Apps never import each other. Shared code goes to `libs/yoto_common` (tests in `libs/tests`).
- `libs/yoto_common/yoto/` must stay **standard-library only** (tools run on bare `python3`).
- Secrets only via `.env` (never committed). Stream URLs contain a secret token.
- Stream endpoints must respond immediately — **never render audio on request**
  (the player times out). Pre-render in the background.
- New app checklist: `apps/<name>/` with `AGENTS.md`, `docs/SPEC.md`, `Dockerfile`, tests;
  route in `gateway/Caddyfile`; service in **both** `docker-compose.yml` (local build) and
  `deploy/docker-compose.yml` (image); matrix entry in `.github/workflows/build.yml`;
  paths in `pytest.ini`; entry in `docs/VISION.md` app list.

## Commands
```
make venv     # create .venv
make test     # all tests
make text     # print today's digest transcript (DATE=YYYY-MM-DD)
make dev      # run digest app locally (SECRET_TOKEN=... make dev)
make up       # local docker compose up -d --build
```
Deploy = push to `main` (CI publishes images), then on the NAS: `docker compose pull && docker compose up -d`.
