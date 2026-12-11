# Hub architecture

## Overview

```mermaid
flowchart LR
    Y["Yoto Player"] -->|"HTTPS GET at play time"| SP["Synology reverse proxy<br/>yoto.DOMAIN · Let's Encrypt"]
    SP -->|"http://localhost:8085"| GW["gateway (Caddy)"]
    GW -->|"/morning/*"| M["morning :8080"]
    GW -.->|"/remote/* (future)"| R["remote"]
    M --- L["libs/yoto_common"]
    T["tools/yoto_card.py (laptop)"] -->|"REST /content"| YC["Yoto cloud"]
    YC -->|"card -> stream URL"| Y
```

- **Synology reverse proxy** terminates TLS for `yoto.<domain>` (one rule, one certificate).
- **Gateway** (Caddy, `gateway/Caddyfile`) routes by path prefix and strips it:
  `/morning/<token>/episode.mp3` -> `morning:8080/<token>/episode.mp3`. See ADR 0002.
- **Apps** are independent containers listening on `:8080`, not exposed directly.
- **Yoto cloud** stores the card -> playlist -> `trackUrl`; the **player itself** fetches the URL.

## Yoto integration
- Cards are MYO playlists with one chapter and one track of `type: "stream"`, `format: "mp3"`,
  `trackUrl: <public HTTPS URL>`. Created with `tools/yoto_card.py` (ADR 0004).
- Auth: OAuth Authorization Code + PKCE via a loopback redirect `http://127.0.0.1:8787/callback`;
  scope `user:content:manage offline_access`. Tokens stored in `.yoto_tokens.json` (git-ignored).
- Future (remote app): device control & events over MQTT (AWS IoT) with scope `family:devices:control`.

## Shared library `libs/yoto_common`
| Module | Responsibility |
|---|---|
| `tts/` | `TTSProvider` base with on-disk cache keyed by (provider, voice, lang, text, settings). Built-ins: `piper` (local, default), `google`. Custom: `"module:Class"` (ADR 0005) |
| `audio.py` | `Segment` (text or audio file + pause), `render_mp3()` via one ffmpeg call, silence cache |
| `ru_text.py` | Russian numerals, plural forms, dates, times, temperatures — TTS-safe spelled-out text |
| `yoto/` | Stdlib-only Yoto client: PKCE auth, token refresh, `streaming_playlist()`, `POST /content` |

## Configuration & secrets
- Each app: `apps/<name>/config.yaml` (git-ignored; template `config.example.yaml`),
  mounted read-only, re-read at runtime. `${ENV_VAR}` interpolation supported.
- Secrets: `.env` at the repo root (git-ignored), passed via `docker-compose.yml`.
- Persistent state: `data/<app>/` (voices, TTS cache, rendered output).

## Deployment (ADR 0003)
```
laptop: git push  ->  GitHub (private)  ->  NAS: git pull && docker compose up -d --build
```

## Testing
`make test` runs `pytest` over `libs/yoto_common/tests` and `apps/*/tests` (see `pytest.ini`).
Tests never hit the network: HTTP is mocked with `httpx.MockTransport`, TTS with a fake provider.
