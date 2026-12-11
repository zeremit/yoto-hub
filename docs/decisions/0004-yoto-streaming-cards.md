# 0004. Deliver content as Yoto MYO cards with streaming tracks

- **Status:** accepted
- **Date:** 2026-12-11

## Context
Ways to get our audio onto the player: (a) upload static audio files to Yoto via API,
(b) MYO playlist with a `stream` track pointing at our URL.

## Decision
Use (b): `type: "stream"`, `format: "mp3"`, `trackUrl: https://yoto.<domain>/<app>/<secret>/...`.

- The player fetches the URL **itself, at play time** — content can change daily without
  touching Yoto.
- No upload size limits, no re-sync of cards.

## Consequences
- The URL must be **public HTTPS** and respond **immediately**; slow responses cause
  buffering errors on the player. -> Apps pre-render; endpoints only serve files.
- A secret token in the URL prevents casual access (it is visible to Yoto and the player).
- Responses use `Cache-Control: no-store` and support HTTP Range.
- To verify: streaming works on the 1st-gen player with current firmware.
