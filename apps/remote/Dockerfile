FROM golang:1.25-alpine AS builder
WORKDIR /src

COPY apps/remote/go.mod apps/remote/go.sum ./
RUN go mod download

COPY apps/remote/ ./
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-s -w" -o /out/remote ./cmd/remote

FROM alpine:3.21
RUN apk add --no-cache ca-certificates tzdata
WORKDIR /app

COPY --from=builder /out/remote /usr/local/bin/remote

ENV DATA_DIR=/data
ENV HTTP_PORT=8080
ENV METRICS_PORT=9109

EXPOSE 8080 9109

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/health >/dev/null || exit 1

CMD ["remote"]
