# Hub architecture

## Overview

```mermaid
flowchart LR
    Y["Yoto Player"] -->|"HTTPS GET at play time"| SP["Nginx Proxy Manager<br/>yoto.DOMAIN · Let's Encrypt"]
    SP -->|"http://NAS:8085"| GW["gateway (Caddy)"]
    GW -->|"/digest/*"| M["digest :8080"]
    GW -->|"/remote/*"| R["remote :8080 (Go)"]
    M --- L["libs/yoto_common"]
    T["tools/yoto_card.py (laptop)"] -->|"REST /content"| YC["Yoto cloud"]
    YC -->|"card -> stream URL"| Y
```

- **Nginx Proxy Manager** (already on the NAS) terminates TLS for `yoto.<domain>` (one proxy host). See ADR 0007.
- **Gateway** (Caddy, `gateway/Caddyfile`) routes by path prefix and strips it:
  `/digest/<token>/episode.mp3` -> `digest:8080/<token>/episode.mp3`. See ADR 0002.
- **Apps** are independent containers listening on `:8080`, not exposed directly.
- **Yoto cloud** stores the card -> playlist -> `trackUrl`; the **player itself** fetches the URL.

## Yoto integration
- Cards are MYO playlists with one chapter and one track of `type: "stream"`, `format: "mp3"`,
  `trackUrl: <public HTTPS URL>`. Created with `tools/yoto_card.py` (ADR 0004).
- Auth: OAuth Authorization Code + PKCE via a loopback redirect `http://127.0.0.1:8787/callback`
  (Public client on `yoto.dev`, no `client_secret`);
  scopes `user:content:manage offline_access` (cards), plus `family:devices:view family:devices:control` (devices list & MQTT).
  Tokens stored in `.yoto_tokens.json` (git-ignored).
- Device discovery & MQTT (see ADR 0008):
  - `GET https://api.yotoplay.com/device-v2/devices/mine` returns `devices[].deviceId` (requires `family:devices:view`).
  - MQTT broker (AWS IoT Core, `eu-west-2`): `wss://aqrphjqbp3u2z-ats.iot.eu-west-2.amazonaws.com/mqtt` (port `443`,
    username `{deviceId}?x-amz-customauthorizer-name=PublicJWTAuthorizer`, password = OAuth JWT `access_token`, `clientId = DASH{deviceId}`).
  - Topics: `device/{deviceId}/data/events`, `device/{deviceId}/data/status`, `device/{deviceId}/response`.

## Shared library `libs/` (package `yoto_common`)
| Module | Responsibility |
|---|---|
| `tts/` | `TTSProvider` base with on-disk cache keyed by (provider, voice, lang, text, settings). Built-ins: `piper` (local, default), `google`. Custom: `"module:Class"` (ADR 0005) |
| `llm/` | `LLMProvider` base (`gemini`, `openai`-compatible, or `"module:Class"`) |
| `audio.py` | `Segment` (text or audio file + pause), `render_mp3()` via one ffmpeg call, silence cache |
| `ru_text.py` | Russian numerals, plural forms, dates, times, temperatures — TTS-safe spelled-out text |
| `yoto/` | Stdlib-only Yoto client: PKCE auth, token refresh, `streaming_playlist()`, `POST /content` |

## Configuration & secrets
- Each app: `config.example.yaml` in git; the real config lives on the NAS as
  `config/<app>.yaml`, mounted read-only and re-read at runtime. `${ENV_VAR}` interpolation supported.
- Secrets: `.env` next to the compose file (git-ignored).
- Persistent state: `data/<app>/` (voices, TTS cache, rendered output).

## Build & deployment (ADR 0006)
```
laptop: git push -> GitHub Actions: pytest -> build linux/amd64 images -> ghcr.io (private)
NAS:    docker compose pull && docker compose up -d      (deploy/docker-compose.yml)
```
- Images: `ghcr.io/zeremit/yoto-hub-<app>` and `ghcr.io/zeremit/yoto-hub-gateway`;
  tags `latest`, `sha-<short>` (pin/rollback via `IMAGE_TAG` in `.env`).
- NAS folder: `docker-compose.yml`, `.env`, `config/<app>.yaml`, `data/`. No git, no builds.
- Root `docker-compose.yml` builds locally (development).

## Testing
`make test` runs `pytest` over `libs/tests` and `apps/*/tests` (see `pytest.ini`).
Tests never hit the network: HTTP is mocked with `httpx.MockTransport`, TTS with a fake provider.
