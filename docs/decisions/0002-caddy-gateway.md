# 0002. Caddy gateway with path-based routing

- **Status:** accepted; TLS part amended by [0007](0007-nginx-proxy-manager-tls.md)
- **Date:** 2026-12-11

## Context
Several apps must be reachable over HTTPS from the player. The Synology built-in reverse
proxy routes by hostname only; one subdomain per app means one DNS record and one
certificate per app (Synology Let's Encrypt has no wildcard for custom domains).

## Decision
One Synology reverse-proxy rule `https://yoto.<domain>` -> `http://localhost:8085`, where a
Caddy container routes by path prefix: `/morning/*` -> `morning:8080` (prefix stripped).
TLS stays on Synology; Caddy runs plain HTTP with `auto_https off`.

## Consequences
- Adding an app = one `handle_path` block + one compose service. No DSM changes.
- Apps are not exposed on host ports.
- Apps must not rely on absolute URLs that include their prefix.
