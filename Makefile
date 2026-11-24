# ZeroTrace run commands. No Docker required (see docs/DEVIATIONS.md).
PY ?= /opt/homebrew/bin/python3.12
VENV = backend/.venv
BIN = $(VENV)/bin

.PHONY: heldout setup test lint seed generate api web accept clean-data web-setup web-test prepare demo demo-loop demo-once replay screenshots verify-live stop

setup:
	test -d $(VENV) || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q -r backend/requirements.txt
	$(BIN)/pip install -q -e backend

test:
	cd backend && .venv/bin/pytest

heldout:
	cd backend && .venv/bin/pytest -m slow tests/acceptance/test_heldout.py -v
lint:
	$(BIN)/ruff check backend

generate:
	$(BIN)/zerotrace-cli generate --seed 42

seed:
	$(BIN)/zerotrace-cli seed --scenario all --reset

api:
	cd backend && .venv/bin/uvicorn zerotrace.api.main:app --port 8000

web:
	cd frontend && npm run dev

accept:
	cd backend && .venv/bin/pytest tests/acceptance

clean-data:
	rm -rf data/synthetic data/zerotrace.db*
web-setup:
	cd frontend && npm install
web-test:
	cd frontend && npm run build && npm test
# Fresh database with the 24,000-complaint history, trained models and demo users.
prepare:
	$(BIN)/zerotrace-cli generate --seed 42
	$(BIN)/zerotrace-cli seed --scenario all --reset --no-complaints
	$(BIN)/zerotrace-cli import --file data/synthetic/complaints.csv --profile synthetic
	$(BIN)/zerotrace-cli train-models
	$(BIN)/zerotrace-cli seed-users
# Start API and UI in the background, then replay both scenarios through the API.
demo: prepare
	bash scripts/services.sh start
	sleep 8
	$(BIN)/python scripts/demo_replay.py --scenario all
# Endless demo: reset to a clean database, replay both scenarios slowly, hold, repeat. Ctrl-C to stop.
demo-loop:
	bash scripts/demo_loop.sh
demo-once:
	bash scripts/demo_loop.sh --once
stop:
	bash scripts/services.sh stop
verify-live:
	$(BIN)/python scripts/verify_live.py
screenshots:
	cd frontend && node scripts/screenshots.mjs ../docs/screenshots
