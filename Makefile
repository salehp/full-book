# Full Book: one place for every command.
# Works with GNU Make 3.81, the version macOS ships.

SHELL := /bin/sh
.DEFAULT_GOAL := help

COMPOSE         := docker compose
PYTHON          := python3.12
APP_URL         := http://localhost:8000
TERRAFORM_IMAGE := hashicorp/terraform:1.17.3
TERRAFORM       := docker run --rm -v "$(CURDIR)/infra/terraform:/work" -w /work $(TERRAFORM_IMAGE)
PIP_TOOLS       := pip-tools==7.5.2
BACKEND_PY      := backend/.venv/bin/python

# A throwaway Postgres for the backend tests. Its own name and port, so it
# never touches the database of the running stack.
TEST_PG_NAME := fullbook-test-postgres
TEST_PG_PORT := 5434
TEST_PG_HOST := localhost:$(TEST_PG_PORT)

# Addresses for running the backend outside a container. The owner connection
# is not here: only `make migrate-local` has it.
LOCAL_ENV := AS_OF_DATE=2026-12-15 \
	GATEWAYS_URL=http://localhost:8100 \
	DATABASE_URL=postgresql://fullbook_app:fullbook_app@localhost:5433/fullbook
LOCAL_OWNER_URL := postgresql://fullbook_owner:fullbook_owner@localhost:5433/fullbook

.PHONY: help up down logs ps seed overnight demo-reset clean smoke traces \
	setup test test-gateways test-backend test-web eval lint lint-python lint-web \
	types types-check lock tf-validate \
	dev-backend dev-gateways dev-web migrate-local

help: ## Show this list
	@echo "Full Book. Start with: make up"
	@echo
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ---- The stack ---------------------------------------------------------------

up: ## Build and start the stack, wait until it is healthy
	$(COMPOSE) up --build --detach --wait
	@echo
	@echo "Full Book is ready at $(APP_URL)"

down: ## Stop the stack and keep its data
	$(COMPOSE) --profile traces down

logs: ## Follow the logs of the services
	$(COMPOSE) logs --follow --tail 100

ps: ## Show the services and their health
	$(COMPOSE) ps --all

seed: ## Run the overnight job with the scripted model (no key needed)
	$(COMPOSE) exec -e MODEL_PROVIDER=scripted app python -m fullbook.jobs.overnight

overnight: ## Run the overnight job with the model set in .env
	$(COMPOSE) exec app python -m fullbook.jobs.overnight

# The reset is an admin job, not something the app can do. It needs the owner
# connection and the gateways' admin secret, and the app has neither. The app
# is stopped first, because it keeps what it has read in memory.
demo-reset: ## Clear plans, runs, the audit trail and drafts, then seed again
	$(COMPOSE) stop app
	$(COMPOSE) --profile admin run --rm demo-reset
	$(COMPOSE) up --detach --wait app
	@echo
	@echo "The demo is reset. Full Book is ready at $(APP_URL)"

smoke: up ## Start the stack and check it: health, a seeded queue, no owner credential in the app
	sh infra/scripts/smoke.sh

traces: ## Start the stack with a local trace viewer and check that traces arrive
	OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 $(COMPOSE) --profile traces up --build --detach --wait
	sh infra/scripts/smoke.sh
	sh infra/scripts/traces.sh

clean: ## Stop the stack and delete its data volumes
	$(COMPOSE) --profile traces --profile admin down --volumes

# ---- Tests and checks --------------------------------------------------------

# Each stamp file is made again when a project file changes, so the
# environments stay in step with the declared dependencies. Every install uses
# the project's constraints file, the same pins the images are built with.
BACKEND_VENV  := backend/.venv/.installed
GATEWAYS_VENV := gateways/.venv/.installed
WEB_MODULES   := web/node_modules/.installed

# The backend tests drive the real gateways in memory, so this environment
# holds both projects. It also holds the linters and the type checker.
$(BACKEND_VENV): backend/pyproject.toml backend/constraints.txt gateways/pyproject.toml
	test -d backend/.venv || $(PYTHON) -m venv backend/.venv
	$(BACKEND_PY) -m pip install --quiet -c backend/constraints.txt -e "gateways[dev]" -e "backend[dev]"
	@touch $@

$(GATEWAYS_VENV): gateways/pyproject.toml gateways/constraints.txt
	test -d gateways/.venv || $(PYTHON) -m venv gateways/.venv
	gateways/.venv/bin/python -m pip install --quiet -c gateways/constraints.txt -e "gateways[dev]"
	@touch $@

$(WEB_MODULES): web/package.json web/package-lock.json
	cd web && npm ci
	@touch $@

setup: $(BACKEND_VENV) $(GATEWAYS_VENV) $(WEB_MODULES) ## Install everything needed to test and run outside containers

test: test-gateways test-backend test-web ## Run every test suite

test-gateways: $(GATEWAYS_VENV) ## Gateways tests
	cd gateways && .venv/bin/python -m pytest -q

# The test database starts with the two roles and no table, as the real one
# does. The tests create the tables through the migration code.
test-backend: $(BACKEND_VENV) ## Backend tests, with the Postgres ones against a throwaway container
	@docker rm --force $(TEST_PG_NAME) >/dev/null 2>&1 || true
	docker run --detach --name $(TEST_PG_NAME) \
		--publish 127.0.0.1:$(TEST_PG_PORT):5432 \
		--env POSTGRES_PASSWORD=postgres --env POSTGRES_DB=fullbook \
		--volume "$(CURDIR)/infra/postgres/init:/docker-entrypoint-initdb.d:ro" \
		postgres:17-alpine >/dev/null
	@trap 'docker rm --force $(TEST_PG_NAME) >/dev/null 2>&1' EXIT; \
	tries=0; \
	until docker exec $(TEST_PG_NAME) pg_isready -h 127.0.0.1 -U postgres -d fullbook >/dev/null 2>&1; do \
		tries=$$((tries + 1)); \
		if [ $$tries -ge 60 ]; then echo "The test Postgres did not start."; exit 1; fi; \
		sleep 1; \
	done; \
	cd backend && \
	TEST_DATABASE_URL=postgresql://fullbook_app:fullbook_app@$(TEST_PG_HOST)/fullbook \
	TEST_ADMIN_DATABASE_URL=postgresql://fullbook_owner:fullbook_owner@$(TEST_PG_HOST)/fullbook \
	.venv/bin/python -m pytest -q

test-web: $(WEB_MODULES) ## Web tests
	cd web && npm test

eval: $(BACKEND_VENV) ## Run the evaluation scenarios and print the report
	$(BACKEND_PY) -m evals.run

lint: lint-python lint-web types-check ## Every static check: lint, format, import contracts, types, generated types

# The rules are in each project's pyproject.toml, so the editor, this target
# and CI all read the same ones.
lint-python: $(BACKEND_VENV) ## Ruff, the import contracts and the type checker
	cd backend && .venv/bin/ruff check . ../evals && .venv/bin/ruff format --check . ../evals
	cd gateways && ../backend/.venv/bin/ruff check . && ../backend/.venv/bin/ruff format --check .
	cd backend && .venv/bin/lint-imports
	cd backend && .venv/bin/mypy

lint-web: $(WEB_MODULES) ## Typecheck and lint the web app
	cd web && npm run typecheck && npm run lint

# The web app's API types are generated from the API's own OpenAPI document.
# No server is started: the document is built from the app factory.
types: $(BACKEND_VENV) $(WEB_MODULES) ## Write the OpenAPI document, the TypeScript types generated from it, and the mock's controls
	cd backend && .venv/bin/python -m fullbook.api.openapi ../web/src/api/openapi.json
	cd backend && .venv/bin/python -m fullbook.api.openapi --controls ../web/src/mock/controls.json
	cd web && npm run gen:types

types-check: $(BACKEND_VENV) $(WEB_MODULES) ## Fail if the checked-in OpenAPI document or TypeScript types are out of date
	cd backend && .venv/bin/python -m fullbook.api.openapi | diff -u ../web/src/api/openapi.json - \
		|| { echo "web/src/api/openapi.json is out of date. Run: make types"; exit 1; }
	cd backend && .venv/bin/python -m fullbook.api.openapi --controls | diff -u ../web/src/mock/controls.json - \
		|| { echo "web/src/mock/controls.json is out of date. Run: make types"; exit 1; }
	cd web && npm run check:types \
		|| { echo "web/src/api/generated.ts is out of date. Run: make types"; exit 1; }

# The constraints files pin every package, direct and indirect. They are made
# in a Linux container, because that is what the images and CI run on.
lock: ## Write backend/constraints.txt and gateways/constraints.txt again
	docker run --rm -v "$(CURDIR):/src" -w /src python:3.12-slim sh -c '\
		pip install -q --disable-pip-version-check --root-user-action=ignore "$(PIP_TOOLS)" && \
		pip-compile -q --strip-extras --no-annotate --no-emit-index-url --extra dev \
			-o backend/constraints.txt backend/pyproject.toml gateways/pyproject.toml && \
		pip-compile -q --strip-extras --no-annotate --no-emit-index-url --extra dev \
			-o gateways/constraints.txt gateways/pyproject.toml'

tf-validate: ## Check the Terraform formatting and validate it (never applied)
	$(TERRAFORM) fmt -check -diff -recursive
	$(TERRAFORM) init -backend=false -input=false
	$(TERRAFORM) validate

# ---- Running outside containers ----------------------------------------------
# Start Postgres and the gateways first, with the gateways' port opened on the host:
#   docker compose -f compose.yaml -f compose.debug.yaml up --detach --wait postgres gateways
# Then create the tables once:  make migrate-local

migrate-local: $(BACKEND_VENV) ## Create the tables in the Compose Postgres, as the owner role
	cd backend && ADMIN_DATABASE_URL=$(LOCAL_OWNER_URL) .venv/bin/python -m fullbook.stores.migrate

dev-gateways: $(GATEWAYS_VENV) ## Run the gateways on port 8100 with reload
	cd gateways && AS_OF_DATE=2026-12-15 .venv/bin/python -m uvicorn fullbook_gateways.app:app --port 8100 --reload

dev-backend: $(BACKEND_VENV) ## Run the API on port 8000 with reload
	cd backend && $(LOCAL_ENV) .venv/bin/python -m uvicorn fullbook.api.main:app --port 8000 --reload

dev-web: $(WEB_MODULES) ## Run the Vite dev server on port 5173
	cd web && npm run dev
