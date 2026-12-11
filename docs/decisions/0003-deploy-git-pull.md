# 0003. Deploy via private GitHub repo and `git pull` on the NAS

- **Status:** superseded by [0006](0006-prebuilt-images-ghcr.md)
- **Date:** 2026-12-11

## Context
Code is written on a Mac; it runs on a Synology NAS (Container Manager / docker compose).

## Decision
Private GitHub repository. On the NAS (SSH):
```
cd /volume1/docker/yoto-hub && git pull && sudo docker compose up -d --build
```
Configs (`apps/*/config.yaml`), `.env` and `data/` are git-ignored and live only on the NAS.

## Consequences
- Simple, auditable deploys; easy rollback with `git checkout`.
- NAS needs `git` (Synology package "Git Server" or Entware) and a deploy key / token.
- CI (build + test on push) can be added later with GitHub Actions.
