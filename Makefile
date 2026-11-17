# ZeroTrace run commands. No Docker required (see docs/DEVIATIONS.md).
PY ?= /opt/homebrew/bin/python3.12
VENV = backend/.venv
BIN = $(VENV)/bin

.PHONY: setup test lint seed generate api web accept clean-data

setup:
	test -d $(VENV) || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q -r backend/requirements.txt
	$(BIN)/pip install -q -e backend

test:
	cd backend && .venv/bin/pytest -q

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
	cd backend && .venv/bin/pytest -q tests/acceptance

clean-data:
	rm -rf data/synthetic data/zerotrace.db*
