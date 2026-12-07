.PHONY: help install lint typecheck test docs security audit-images check up down logs

PY_PACKAGES := db backend agent worker demo-site
VENV := .venv
BIN := $(VENV)/bin

# WeasyPrint (PDF reports) loads Pango at run time. On macOS, Homebrew's libraries are not on
# the default search path (brew install pango); Linux and the Docker image need nothing.
# Set on the command itself: macOS strips DYLD_* variables when make starts /bin/sh.
ifeq ($(shell uname -s),Darwin)
LIBS := DYLD_FALLBACK_LIBRARY_PATH=$(shell brew --prefix 2>/dev/null)/lib
endif

help:  ## Show available targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-10s %s\n", $$1, $$2}'

install:  ## Create venv, install all packages, frontend deps and git hooks
	python3.12 -m venv $(VENV)
	$(BIN)/pip install --upgrade pip pre-commit pyyaml types-PyYAML
	for p in $(PY_PACKAGES); do $(BIN)/pip install -e "./$$p[dev]"; done
	$(BIN)/pip install -r scripts/requirements.txt -r scripts/requirements-security.txt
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
	for p in $(PY_PACKAGES); do (cd $$p && $(LIBS) ../$(BIN)/python -m pytest) || exit 1; done
	cd frontend && npm run test:coverage

docs:  ## Docs + design checks, script tests, render all diagrams
	$(BIN)/python scripts/check_docs.py
	$(BIN)/python scripts/check_design.py
	$(BIN)/mypy --config-file scripts/mypy.ini scripts/check_docs.py scripts/check_compose.py scripts/check_design.py scripts/smoke_run.py scripts/fake_ollama.py scripts/measure_latency.py
	cd scripts && ../$(BIN)/pytest -q --no-cov
	cd scripts && npm run -s diagrams && npm test

# bandit fails on medium or high severity; low findings are reviewed in docs/security.md.
SCANNED := db/bughunter_db backend/bughunter_api agent/bughunter_agent worker/bughunter_worker demo-site/bughunter_demo scripts

security:  ## bandit, pip-audit and npm audit (NFR-10)
	$(BIN)/bandit -q -r $(SCANNED) -x scripts/node_modules,scripts/tests --severity-level medium
	$(BIN)/pip-audit --skip-editable --progress-spinner off
	cd frontend && npm audit --audit-level=high
	cd scripts && npm audit --audit-level=high

check: lint typecheck test docs security  ## Everything CI runs (except Docker)
	$(BIN)/python scripts/check_compose.py

# What ships: the exact packages inside the running images (start them with `make up` first).
IMAGES := backend worker demo-site

audit-images:  ## pip-audit the packages inside the running Python images
	for s in $(IMAGES); do \
	  echo "== $$s"; \
	  docker compose exec -T $$s python -m pip freeze --exclude-editable \
	    | $(BIN)/pip-audit -r /dev/stdin --no-deps --disable-pip --progress-spinner off || exit 1; \
	done

up:  ## Start the full stack
	docker compose up --build

down:  ## Stop the stack
	docker compose down

logs:  ## Follow logs
	docker compose logs -f
