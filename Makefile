# ════════════════════════════════════════════════════════════════════════════
#  Developer entry points. `make` or `make help` lists them.
#  Every target works from a fresh clone; CI runs the same targets.
# ════════════════════════════════════════════════════════════════════════════

.DEFAULT_GOAL := help
SHELL := /bin/bash

PYTHON        ?= python3.12
VENV          ?= .venv
BIN           := $(VENV)/bin
PY            := $(BIN)/python
MANAGE        := $(PY) manage.py
SETTINGS      ?= config.settings.development
TEST_SETTINGS ?= config.settings.testing
COMPOSE       ?= docker compose
PORT          ?= 8000
GITLAB_URL    ?= https://gitlab.com
EXECUTOR      ?= shell

export DJANGO_SETTINGS_MODULE ?= $(SETTINGS)

# ── Setup ───────────────────────────────────────────────────────────────────
.PHONY: help init venv deps deps-upgrade env

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage: make \033[36m<target>\033[0m\n\n"} \
	     /^[a-zA-Z_-]+:.*?##/ { sub(/ *# module:[a-z]+$$/, "", $$2); printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2 } \
	     /^## / { printf "\n\033[1m%s\033[0m\n", substr($$0, 4) }' $(MAKEFILE_LIST)
	@echo

## Setup
init: venv env ## First run: virtualenv, dependencies, .env, migrate, seed
	$(MAKE) migrate seed
	@echo
	@echo "Ready. Next: 'make run' (API on :$(PORT)) — sign in with DEFAULT_ADMIN_EMAIL / DEFAULT_ADMIN_PASSWORD from .env"

venv: ## Create the virtualenv and install development requirements
	@test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --upgrade pip
	$(BIN)/pip install --quiet --require-hashes -r requirements/development.txt
	$(BIN)/pre-commit install >/dev/null 2>&1 || true

env: ## Write .env from .env.example with fresh keys (never overwrites)
	@test -f .env && echo ".env exists — leaving it alone" || $(PY) scripts/write_env.py

deps: ## Recompile requirements/*.txt (pinned + hashed) from the *.in files
	$(BIN)/uv pip compile --generate-hashes -q requirements/base.in        -o requirements/base.txt
	$(BIN)/uv pip compile --generate-hashes -q requirements/testing.in     -o requirements/testing.txt
	$(BIN)/uv pip compile --generate-hashes -q requirements/production.in  -o requirements/production.txt
	$(BIN)/uv pip compile --generate-hashes -q requirements/development.in -o requirements/development.txt
	$(BIN)/uv pip compile --generate-hashes -q requirements/ldap.in        -o requirements/ldap.txt

deps-upgrade: ## Same as deps, but move every pin to the newest allowed version
	$(BIN)/uv pip compile --generate-hashes --upgrade -q requirements/base.in        -o requirements/base.txt
	$(BIN)/uv pip compile --generate-hashes --upgrade -q requirements/testing.in     -o requirements/testing.txt
	$(BIN)/uv pip compile --generate-hashes --upgrade -q requirements/production.in  -o requirements/production.txt
	$(BIN)/uv pip compile --generate-hashes --upgrade -q requirements/development.in -o requirements/development.txt
	$(BIN)/uv pip compile --generate-hashes --upgrade -q requirements/ldap.in        -o requirements/ldap.txt

# ── Run ─────────────────────────────────────────────────────────────────────
.PHONY: run worker beat shell up down logs

## Run
run: ## Development server on :$(PORT)
	$(MANAGE) runserver 0.0.0.0:$(PORT)

worker: ## Celery worker
	$(BIN)/celery -A config worker --loglevel=info

beat: ## Celery beat (periodic tasks)
	$(BIN)/celery -A config beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler

shell: ## Django shell (IPython when installed)
	$(MANAGE) shell

up: ## Start PostgreSQL, Redis and Mailpit in Docker
	$(COMPOSE) up -d postgres redis mailpit

down: ## Stop the Docker services
	$(COMPOSE) down

logs: ## Follow the Docker services' logs
	$(COMPOSE) logs -f

# ── Database ────────────────────────────────────────────────────────────────
.PHONY: migrate migrations seed schema workflow-docs

## Database & catalogues
migrate: ## Apply migrations
	$(MANAGE) migrate --no-input

migrations: ## Write migrations for every app (make migrations app=<label> for one)
	$(MANAGE) makemigrations $(app)

seed: ## Seed the permission catalogue, notification templates, workflows and the first administrator
	$(MANAGE) seed

workflow-docs: ## Regenerate docs/WORKFLOW_CATALOGUE.md from the declared designs  # module:workflows
	$(MANAGE) sync_workflow_docs  # module:workflows

schema: ## Regenerate docs/schema.graphql from the live GraphQL schema
	$(MANAGE) export_schema

# ── Quality ─────────────────────────────────────────────────────────────────
.PHONY: test test-fast cov lint format typecheck check audit ci validate-fe

## Quality
test: ## Run tests (make test app=business_settings for one app)
	DJANGO_SETTINGS_MODULE=$(TEST_SETTINGS) $(PY) -m pytest $(if $(app),apps/$(app)/tests)

test-fast: ## Tests without coverage, stop at the first failure (app=<label> for one app)
	DJANGO_SETTINGS_MODULE=$(TEST_SETTINGS) $(PY) -m pytest -x -q --no-cov $(if $(app),apps/$(app)/tests)

cov: ## Tests with an HTML coverage report in htmlcov/
	DJANGO_SETTINGS_MODULE=$(TEST_SETTINGS) $(PY) -m pytest --cov-report=html --cov-report=term
	@echo "open htmlcov/index.html"

lint: ## Ruff (lint) + import-linter (architecture rules)
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/lint-imports

format: ## Format and auto-fix with ruff
	$(BIN)/ruff format .
	$(BIN)/ruff check . --fix

typecheck: ## mypy with django-stubs
	$(BIN)/mypy apps config

check: ## Django system checks + production settings dry run + generated files current
	$(MANAGE) check
	DJANGO_SETTINGS_MODULE=$(TEST_SETTINGS) $(MANAGE) export_schema --check
	DJANGO_SETTINGS_MODULE=$(TEST_SETTINGS) $(MANAGE) sync_workflow_docs --check  # module:workflows
	$(MANAGE) makemigrations --check --dry-run

audit: ## Known-vulnerability scan of the pinned dependencies
	$(BIN)/pip-audit -r requirements/production.txt --require-hashes || $(BIN)/pip-audit -r requirements/production.txt

validate-fe: ## Validate the frontend's GraphQL documents against the schema (skips without a checkout)
	$(PY) scripts/validate_fe_docs.py

ci: lint typecheck check test ## Everything CI runs, in order

# ── Project scaffolding ─────────────────────────────────────────────────────
.PHONY: app secret-key encryption-key oidc-key

## Scaffolding & keys
app: ## Create a business app: make app name=invoices
	@test -n "$(name)" || (echo "usage: make app name=<snake_case_name>"; exit 1)
	$(PY) scripts/new_app.py $(name)

secret-key: ## Print a fresh SECRET_KEY
	@$(PY) -c "from django.core.management.utils import get_random_secret_key as k; print(k())"

encryption-key: ## Print a fresh Fernet key for ENCRYPTION_KEYS
	@$(PY) -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

oidc-key: ## Print a fresh RSA private key for OIDC_RSA_PRIVATE_KEY (SSO provider)  # module:sso
	@$(PY) -c "from config.keys import ephemeral_rsa_key; print(ephemeral_rsa_key())"  # module:sso

# ── Deployment (bare metal) ─────────────────────────────────────────────────
.PHONY: deploy-check runner

## Deployment
deploy-check: ## Prove the production settings load and pass Django's deployment checks (needs a production .env)
	DJANGO_SETTINGS_MODULE=config.settings.production $(PY) -c "import django; django.setup(); print('production settings OK')"
	DJANGO_SETTINGS_MODULE=config.settings.production $(MANAGE) check --deploy --fail-level ERROR

runner: ## Register a GitLab runner and clone the repo. Usage: make runner repo=<url> token=<tok> tag=<tag> folder_path=<dir>
	@test -n "$(repo)" && test -n "$(token)" && test -n "$(tag)" && test -n "$(folder_path)" \
	  || (echo "usage: make runner repo=<url> token=<tok> tag=<tag> folder_path=<dir> [GITLAB_URL=…] [EXECUTOR=shell|docker]"; exit 1)
	@command -v gitlab-runner >/dev/null 2>&1 \
	  || (echo "gitlab-runner is not installed — see https://docs.gitlab.com/runner/install/"; exit 1)
	@command -v git >/dev/null 2>&1 || (echo "git is not installed"; exit 1)
	mkdir -p "$(folder_path)/runner"
	@repo_name=$$(basename "$(repo)" .git); \
	 if [ -d "$(folder_path)/$$repo_name/.git" ]; then \
	   echo "repo already cloned at $(folder_path)/$$repo_name — pulling"; \
	   git -C "$(folder_path)/$$repo_name" pull --ff-only; \
	 else \
	   git clone "$(repo)" "$(folder_path)/$$repo_name"; \
	 fi
	gitlab-runner register \
	  --non-interactive \
	  --config "$(folder_path)/runner/config.toml" \
	  --url "$(GITLAB_URL)" \
	  --token "$(token)" \
	  --executor "$(EXECUTOR)" \
	  --tag-list "$(tag)" \
	  --description "$(notdir $(patsubst %/,%,$(folder_path)))" \
	  --run-untagged="false" \
	  --locked="false"
	@echo
	@echo "Runner registered. Start it with:"
	@echo "  gitlab-runner run --config $(folder_path)/runner/config.toml --working-directory $(folder_path)"
