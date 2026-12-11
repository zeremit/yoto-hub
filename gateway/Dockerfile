# yoto-hub gateway image: Caddy with the routing config baked in.
FROM caddy:2-alpine
COPY Caddyfile /etc/caddy/Caddyfile
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1/health || exit 1
