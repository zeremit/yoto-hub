PY := .venv/bin/python
MORNING_CFG ?= config.example.yaml

.PHONY: help venv test text audio dev up logs card-dry-run

help:  ## list commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

venv:  ## create .venv with all dev dependencies
	python3 -m venv .venv
	.venv/bin/pip install -q --upgrade pip
	.venv/bin/pip install -q -r requirements-dev.txt

test:  ## run all tests (libs + apps)
	.venv/bin/pytest

text:  ## print today's morning transcript (DATE=YYYY-MM-DD optional)
	cd apps/morning && ../../$(PY) -m morning.cli --config $(MORNING_CFG) --text $(if $(DATE),--date $(DATE),)

audio:  ## render today's morning episode to data/morning/preview.mp3 (needs ffmpeg)
	cd apps/morning && ../../$(PY) -m morning.cli --config $(MORNING_CFG) --out ../../data/morning/preview.mp3

dev:  ## run the morning app locally on :8080 (SECRET_TOKEN=... required)
	cd apps/morning && CONFIG_PATH=$(MORNING_CFG) DATA_DIR=../../data/morning \
		../../.venv/bin/uvicorn morning.main:app_factory --factory --port 8080

up:  ## build & start everything with docker compose
	docker compose up -d --build

logs:  ## follow container logs
	docker compose logs -f --tail=100

card-dry-run:  ## print the Yoto card payload for the morning app
	python3 tools/yoto_card.py --client-id dummy --app morning --url https://yoto.example.com/morning/TOKEN/episode.mp3 --dry-run
