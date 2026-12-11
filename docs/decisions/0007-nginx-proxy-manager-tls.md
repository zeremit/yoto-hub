# 0007. TLS via Nginx Proxy Manager in front of the gateway

- **Status:** accepted (amends [0002](0002-caddy-gateway.md): TLS terminator)
- **Date:** 2026-12-11

## Context
The NAS already runs **Nginx Proxy Manager** (NPM), which issues Let's Encrypt certificates.
ADR 0002 assumed the Synology built-in reverse proxy for TLS.

## Decision
NPM terminates TLS for `yoto.<domain>` with a single proxy host pointing to the Caddy gateway
(`http://<nas-ip>:8085`, or `http://yoto-gateway:80` if NPM shares a Docker network).
Path routing to apps stays in Caddy (ADR 0002).

## Consequences
- One NPM entry for the whole hub; new apps only change `gateway/Caddyfile` (in git).
- NPM settings: scheme `http`, "Block Common Exploits" on, SSL "Force SSL" + "HTTP/2".
  Websockets not needed.
- The Synology DSM reverse proxy is not used for yoto-hub.
