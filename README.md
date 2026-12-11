# yoto-hub

Self-hosted apps for a **Yoto Player**, running on a Synology NAS behind our own domain.
The player streams audio from these apps via Yoto "Make Your Own" cards.

| App | What it does |
|---|---|
| [`apps/morning`](apps/morning/docs/SPEC.md) | "Доброе утро" card: greeting, weather, today's plan, countdowns, Polish word of the day, riddle, song |

Specs: [VISION](docs/VISION.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [ROADMAP](docs/ROADMAP.md) ·
[decisions](docs/decisions/) · agent rules in [AGENTS.md](AGENTS.md).

```
MYO card -> Yoto Player -> https://yoto.<domain>/morning/<SECRET>/episode.mp3
             -> Nginx Proxy Manager (TLS) -> gateway (Caddy) :8085 -> morning :8080
```

## Repository layout
```
apps/<name>/          one app = one container (own AGENTS.md, docs/, tests)
libs/                 shared code (pyproject.toml, tests/) — package yoto_common: TTS, audio, Russian text, Yoto API
gateway/              Caddy image: /<app>/* -> <app>:8080
deploy/               production docker-compose.yml + .env.example for the NAS
.github/workflows/    CI: tests -> build & push images to ghcr.io (private)
tools/                yoto_card.py — create a streaming card
docs/                 hub-level specs and ADRs
```

## Local development (macOS)
```bash
make venv                       # .venv with all dependencies
make test                       # all tests
make text                       # today's morning transcript
make text DATE=2026-12-24       # ...for another date
SECRET_TOKEN=$(openssl rand -hex 16) make dev   # run morning on :8080 (needs ffmpeg in PATH)
```

## How rendering works
Episodes are **pre-rendered** in the background (05:30 full render, every 20 min 06:00–10:00,
plus on new day / config change). Tapping the card just downloads the ready file.
If today's episode is not ready yet, a short fallback plays. Details: [ADR 0003](apps/morning/docs/decisions/0003-prerender-schedule.md).

## Build
Every push to `main` runs the tests and publishes private images (ADR 0006):
- `ghcr.io/zeremit/yoto-hub-morning:latest` / `:sha-<short>`
- `ghcr.io/zeremit/yoto-hub-gateway:latest` / `:sha-<short>`

Check progress in the repo's **Actions** tab; images appear under **Packages**.

## Deploy to the DS718+

### 1. One-time: allow the NAS to pull private images
Create a GitHub **Personal access token (classic)** with only `read:packages`
(GitHub -> Settings -> Developer settings -> Personal access tokens). Then on the NAS (SSH):
```bash
sudo docker login ghcr.io -u zeremit      # paste the token as the password
```

### 2. One-time: project folder
```bash
mkdir -p /volume1/docker/yoto-hub/config && cd /volume1/docker/yoto-hub
# copy from this repo:
#   deploy/docker-compose.yml          -> ./docker-compose.yml
#   deploy/.env.example                -> ./.env            (set MORNING_SECRET_TOKEN=$(openssl rand -hex 16))
#   apps/morning/config.example.yaml   -> ./config/morning.yaml   (edit schedule, countdowns, ...)
sudo docker compose up -d
```
(`docker-compose` with a dash on older DSM.) Container Manager -> **Project -> Create** with this
folder works too.

Check on the LAN:
- `http://<nas-ip>:8085/health` -> `ok`
- `http://<nas-ip>:8085/morning/health` -> render status (`fresh`, `render_seconds`, ...)
- `http://<nas-ip>:8085/morning/<SECRET>/episode.txt` -> transcript
- `http://<nas-ip>:8085/morning/<SECRET>/episode.mp3` -> listen

The first start downloads Piper voices (~60 MB each); until then requests get `503` or the fallback.

### 3. HTTPS in Nginx Proxy Manager
**Hosts -> Proxy Hosts -> Add Proxy Host**
- Domain: `yoto.<domain>` (DNS `A`/`CNAME` must point to your public IP; ports 80/443 forwarded to NPM)
- Scheme `http`, Forward Hostname/IP `<nas-ip>`, Port `8085`
  (or `yoto-gateway` / `80` if NPM and the gateway share a Docker network — see comments in `deploy/docker-compose.yml`)
- Block Common Exploits: on
- **SSL** tab: Request a new Let's Encrypt certificate, Force SSL, HTTP/2

Verify from a phone on mobile data: `https://yoto.<domain>/morning/<SECRET>/episode.mp3`.

### 4. Create the Yoto card (on the Mac, once)
1. https://yoto.dev -> create an app -> copy the **Client ID**; allow redirect URL `http://127.0.0.1:8787/callback`.
2. ```bash
   python3 tools/yoto_card.py --client-id <CLIENT_ID> --app morning \
       --url https://yoto.<domain>/morning/<SECRET>/episode.mp3
   ```
3. Yoto app -> Library -> playlist **«Доброе утро»** -> link to a blank MYO card. Tap it on the player.

### Updating
```bash
cd /volume1/docker/yoto-hub && sudo docker compose pull && sudo docker compose up -d
```
Roll back: set `IMAGE_TAG=sha-xxxxxxx` in `.env` and run the same command.

Config edits (`config/morning.yaml`) need no restart — they apply on the next render
(within ~30 s), or force it: `https://yoto.<domain>/morning/<SECRET>/refresh`.
