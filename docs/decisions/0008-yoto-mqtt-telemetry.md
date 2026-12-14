# 0008. Yoto MQTT Telemetry Findings (Observed on Real Hardware)

- **Status:** accepted (empirical verification notes)
- **Date:** 2026-12-14

## Context
To support playback progress tracking in `digest` (knowing whether the child heard the Polish word, riddle, or finished the episode) and future remote control/monitoring (`remote`), we verified Yoto's real-time MQTT telemetry against a physical player (`productType: "v3e"`, `fwVersion: "v2.23.5"`) streaming a `type: "stream"` MYO card.

## Findings
1. **OAuth & Broker Connection:**
   - App must be a **Public client** on `yoto.dev` (PKCE without `client_secret`) with redirect URI `http://127.0.0.1:8787/callback`.
   - Listing devices via `GET https://api.yotoplay.com/device-v2/devices/mine` requires `family:devices:view` (using `User-Agent: yoto-hub/1.0`, as bare `Python-urllib` received `403`).
   - Connecting to `wss://aqrphjqbp3u2z-ats.iot.eu-west-2.amazonaws.com/mqtt` (`443`) requires `family:devices:control`, username `{deviceId}?x-amz-customauthorizer-name=PublicJWTAuthorizer`, password = JWT `access_token`, and `clientId = DASH{deviceId}`.
2. **Observed Payloads (`device/{deviceId}/data/status` & `data/events`):**
   - `data/status` reports `batteryLevel`, `charging`, `activeCard`, `cardInserted`, `volume`, `nightlightMode`, `fwVersion`, `productType` immediately on connect.
   - `data/events` pushes events with ~1 s latency:
     - Card start: `playbackStatus: "playing"`, `cardId`, `source: "card"`, `eventUtc`.
     - Stream identification: `trackTitle` contains the exact stream URL (`https://.../episode.mp3`), alongside `chapterKey`, `trackKey`.
     - Volume knob: immediate `volume` / `volumeMax` updates with `eventUtc`.
     - Pause / stop / card removal: `playbackStatus: "paused"` or `"stopped"` (`cardId: "none"` on card removal) with `eventUtc`.
3. **Critical Limitation on Streaming Cards (`type: "stream"`):**
   - Unlike uploaded `type: "audio"` tracks, **`position` and `trackLength` were not emitted** during streaming MP3 playback.
   - However, active listening duration **can be measured accurately to the second** by summing `eventUtc` deltas across `playing -> paused` / `playing -> stopped` transitions (`eventUtc_end - eventUtc_start`) for sessions whose `trackTitle` matches our `digest` stream URL.

## Implications for Design
- Keep `type: "stream"` (ADR 0004): dynamic updates stay instant, and `trackTitle` lets an MQTT listener identify our stream cleanly.
- To determine which digest blocks (weather, `polish_word`, `riddle`, `music`) were actually heard, `digest` only needs to record cumulative block timestamp offsets during `render_mp3` and compare them against the MQTT-derived active listening duration (`sum(playing -> paused/stopped)`).
- A dedicated lightweight worker / `remote` service (Python or Go) should maintain the persistent MQTT session and write listening sessions + battery/status metrics to SQLite/Prometheus without blocking `digest`'s `:8080` HTTP path.
