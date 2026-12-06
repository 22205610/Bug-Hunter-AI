.PHONY: help install lint typecheck test docs check up down logs

PY_PACKAGES := db backend agent worker demo-site
VENV := .venv
BIN := $(VENV)/bin

help:  ## Show available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-10s %s\n", $$1, $$2}'

install:  ## Create venv, install all packages, frontend deps and git hooks
	python3.12 -m venv $(VENV)
	$(BIN)/pip install --upgrade pip pre-commit pyyaml types-PyYAML
	for p in $(PY_PACKAGES); do $(BIN)/pip install -e "./$$p[dev]"; done
	$(BIN)/pip install -r scripts/requirements.txt
	cd frontend && npm install
	cd scripts && PUPPETEER_SKIP_DOWNLOAD=1 npm install
	$(BIN)/pre-commit install

lint:  ## ruff + eslint
	$(BIN)/ruff check $(PY_PACKAGES) scripts
	$(BIN)/ruff format --check $(PY_PACKAGES) scripts
	cd frontend && npm run lint

typecheck:  ## mypy + tsc
	for p in $(PY_PACKAGES); do $(BIN)/mypy --config-file mypy.ini $$p || exit 1; done
	cd frontend && npm run typecheck

test:  ## All test suites with coverage gates
	for p in $(PY_PACKAGES); do (cd $$p && ../$(BIN)/pytest) || exit 1; done
	cd frontend && npm run test:coverage

docs:  ## Docs + design checks, script tests, render all diagrams
	$(BIN)/python scripts/check_docs.py
	$(BIN)/python scripts/check_design.py
	$(BIN)/mypy --config-file scripts/mypy.ini scripts/check_docs.py scripts/check_compose.py scripts/check_design.py
	cd scripts && ../$(BIN)/pytest -q --no-cov
	cd scripts && npm run -s diagrams && npm test

check: lint typecheck test docs  ## Everything CI runs (except Docker)
	$(BIN)/python scripts/check_compose.py

up:  ## Start the full stack
	docker compose up --build

down:  ## Stop the stack
	docker compose down

logs:  ## Follow logs
	docker compose logs -f
