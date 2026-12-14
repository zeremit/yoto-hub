# 0008. Prometheus Metrics on a Dedicated Internal Port

- **Status:** accepted
- **Date:** 2026-12-14

## Context
Running `digest` in production surfaces operational questions that `/state` and logs alone only answer pointwise:
- how often the Yoto card actually requests `episode.mp3` (and whether it receives the fresh episode, `fallback`, or `503`);
- whether daily renders complete on time and stay fresh without drifting across daypart boundaries;
- how often LLM calls hit `text-cache` vs API quota/timeout fallbacks, how many uncached characters go to paid Google Cloud TTS, and how much disk space caches occupy on the Synology NAS.

At the same time, `digest` sits behind Caddy (`yoto-gateway`) and Nginx Proxy Manager on a public domain, so Prometheus metrics must not leak over the public internet or expose `SECRET_TOKEN` in HTTP route labels.

## Decision
1. **Shared metrics module (`libs/yoto_common/metrics.py` using `prometheus-client`):**
   - Defines hub-wide metrics keyed by `app` (`"digest"`), covering HTTP requests, Yoto playback (`episode` / `fallback` / `none`), render counts/durations, LLM outcomes/latencies, uncached TTS segment counts & character volume, Open-Meteo outcomes, and a scrape-time `StateCollector` for live freshness (`yoto_episode_fresh`, `yoto_episode_age_seconds`, `yoto_render_last_error`) and cache disk usage (`yoto_cache_files`, `yoto_cache_bytes`).
   - Normalizes FastAPI `route.path` in HTTP middleware so raw `SECRET_TOKEN` values never appear in Prometheus labels.
   - Keeps `libs/yoto_common/__init__.py` stdlib-only.
2. **Dedicated internal port (`METRICS_PORT`, default `9108` in Docker, `0` disabled locally/in tests):**
   - Starts `prometheus_client.start_http_server` inside the single-worker `uvicorn` lifespan when `METRICS_PORT > 0`.
   - Uses `9108` instead of `9090` to avoid port collisions with Prometheus itself when hosted on the same NAS.
   - `yoto-gateway` only proxies `:8080`, so `:9108` remains internal to the NAS / Prometheus Docker network.

## Consequences
- Prometheus on the NAS scrapes `yoto-digest:9108/metrics` (or an explicit host port binding) with zero changes to `gateway/Caddyfile`.
- Scrape-time `StateCollector` guarantees freshness reflects daypart transitions immediately even before the 30 s background loop wakes up.
- Future hub apps can import `yoto_common.metrics` and feed into the same Grafana dashboards cleanly.
