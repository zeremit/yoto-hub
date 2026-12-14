PY := .venv/bin/python
DIGEST_CFG ?= config.example.yaml

.PHONY: help venv test text audio dev up logs card-dry-run

help:  ## list commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

venv:  ## create .venv with all dev dependencies
	python3 -m venv .venv
	.venv/bin/pip install -q --upgrade pip
	.venv/bin/pip install -q -r requirements-dev.txt

test:  ## run all tests (libs + apps)
	.venv/bin/pytest
	cd apps/remote && CGO_ENABLED=0 go test ./...

text:  ## print today's digest transcript (DATE=YYYY-MM-DD optional)
	cd apps/digest && ../../$(PY) -m digest.cli --config $(DIGEST_CFG) --text $(if $(DATE),--date $(DATE),)

audio:  ## render today's digest episode to data/digest/preview.mp3 (needs ffmpeg)
	cd apps/digest && ../../$(PY) -m digest.cli --config $(DIGEST_CFG) --out ../../data/digest/preview.mp3

dev:  ## run the digest app locally on :8080 (SECRET_TOKEN=... required)
	cd apps/digest && CONFIG_PATH=$(DIGEST_CFG) DATA_DIR=../../data/digest \
		../../.venv/bin/uvicorn digest.main:app_factory --factory --port 8080

up:  ## build & start everything with docker compose
	docker compose up -d --build

logs:  ## follow container logs
	docker compose logs -f --tail=100

card-dry-run:  ## print the Yoto card payload for the digest app
	python3 tools/yoto_card.py --client-id dummy --app digest --url https://yoto.example.com/digest/TOKEN/episode.mp3 --dry-run
