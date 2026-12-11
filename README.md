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
                              -> Synology reverse proxy (TLS) -> gateway (Caddy) -> morning
```

## Repository layout
```
apps/<name>/        one app = one container (own AGENTS.md, docs/, tests)
libs/yoto_common/   shared: TTS providers, audio rendering, Russian text, Yoto API client
gateway/            Caddyfile: /<app>/* -> <app>:8080
tools/              yoto_card.py — create a streaming card
docs/               hub-level specs and ADRs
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

## Deploy to Synology

### 1. First-time setup (SSH into the NAS)
```bash
cd /volume1/docker
git clone git@github.com:<you>/yoto-hub.git
cd yoto-hub
cp .env.example .env                                  # set MORNING_SECRET_TOKEN=$(openssl rand -hex 16)
cp apps/morning/config.example.yaml apps/morning/config.yaml   # edit: schedule, countdowns, ...
mkdir -p data/morning data/music
sudo docker compose up -d --build
```
Or with Container Manager: **Project -> Create**, path `/volume1/docker/yoto-hub`, use the existing `docker-compose.yml`.

Check on the LAN:
- `http://<nas-ip>:8085/health` -> `ok`
- `http://<nas-ip>:8085/morning/health` -> render status (`fresh`, `render_seconds`, ...)
- `http://<nas-ip>:8085/morning/<SECRET>/episode.txt` -> transcript
- `http://<nas-ip>:8085/morning/<SECRET>/episode.mp3` -> listen

The first start downloads Piper voices (~60 MB each); until then requests get `503` or the fallback.

### 2. HTTPS on the domain
1. DNS: `A` record `yoto.<domain>` -> external IP (or CNAME to your Synology DDNS). Forward port 443 to the NAS.
2. DSM -> Control Panel -> Login Portal -> Advanced -> **Reverse Proxy** -> Create:
   source `HTTPS yoto.<domain>:443` -> destination `HTTP localhost:8085`.
3. DSM -> Control Panel -> Security -> **Certificate** -> Add -> Let's Encrypt for `yoto.<domain>`,
   then *Settings* -> assign it to the `yoto.<domain>` reverse-proxy entry.

Verify from a phone on mobile data: `https://yoto.<domain>/morning/<SECRET>/episode.mp3`.

### 3. Create the Yoto card (on the Mac, once)
1. https://yoto.dev -> create an app -> copy the **Client ID**; allow redirect URL `http://127.0.0.1:8787/callback`.
2. ```bash
   python3 tools/yoto_card.py --client-id <CLIENT_ID> --app morning \
       --url https://yoto.<domain>/morning/<SECRET>/episode.mp3
   ```
3. Yoto app -> Library -> playlist **«Доброе утро»** -> link to a blank MYO card. Tap it on the player.

### Updating
```bash
cd /volume1/docker/yoto-hub && git pull && sudo docker compose up -d --build
```
Config edits (`apps/morning/config.yaml`) need no rebuild — they apply on the next render
(within ~30 s), or force it: `https://yoto.<domain>/morning/<SECRET>/refresh`.
