# 0006. Pre-built images on GHCR, NAS runs docker compose

- **Status:** accepted (supersedes [0003](0003-deploy-git-pull.md))
- **Date:** 2026-12-11

## Context
ADR 0003 planned `git pull` + `docker compose up --build` on the NAS. That needs git, a deploy
key and a full image build on a DS718+ (Celeron J3455) — slow and more moving parts on the NAS.

## Decision
- **GitHub Actions** (`.github/workflows/build.yml`) runs tests, then builds and pushes images
  on every push to `main`:
  `ghcr.io/zeremit/yoto-hub-morning` and `ghcr.io/zeremit/yoto-hub-gateway`,
  tags `latest` + `sha-<short>` (+ semver on `v*` tags). Platform: `linux/amd64` only (DS718+).
- Images are **private** (linked to the private repo). The NAS logs in once:
  `sudo docker login ghcr.io` with a PAT that has `read:packages`.
- The NAS keeps only `deploy/docker-compose.yml`, `.env`, `config/<app>.yaml`, `data/`.
  Update: `docker compose pull && docker compose up -d`. Roll back: `IMAGE_TAG=sha-xxxxxxx`.
- The gateway's `Caddyfile` is baked into its image, so routing changes ship via CI too.
- The root `docker-compose.yml` remains for local builds.

## Consequences
- No git, no builds on the NAS; deploys take seconds.
- Configs/secrets never enter images (mounted at runtime).
- Adding arm64 later is one line (`platforms`).
- If images are ever made public, the NAS login step disappears.
