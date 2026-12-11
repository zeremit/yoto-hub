# Build context: repository root (see docker-compose.yml)
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY apps/morning/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY libs/yoto_common /tmp/yoto_common
RUN pip install --no-cache-dir "/tmp/yoto_common[piper]" && rm -rf /tmp/yoto_common

COPY apps/morning/morning ./morning

ENV CONFIG_PATH=/config/config.yaml \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1

VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)"
CMD ["uvicorn", "morning.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8080"]
