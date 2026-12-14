# Build context: repository root (see docker-compose.yml)
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY apps/digest/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY libs /tmp/libs
RUN pip install --no-cache-dir "/tmp/libs[piper]" && rm -rf /tmp/libs

COPY apps/digest/digest ./digest

ENV CONFIG_PATH=/config/config.yaml \
    DATA_DIR=/data \
    METRICS_PORT=9108 \
    PYTHONUNBUFFERED=1

VOLUME ["/data"]
EXPOSE 8080 9108
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)"
CMD ["uvicorn", "digest.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8080"]
