SHELL := /bin/bash
PYTHON ?= python3
VENV ?= .venv
VIEWER_ROOTS ?= $(abspath $(CURDIR)/..)
PORT ?= 8091
HOST ?= 127.0.0.1
# Local runs default to open mode (loopback only); set KICTARCE_AUTH=on and the
# admin settings to run with login.
KICTARCE_AUTH ?= off
URL ?= http://127.0.0.1:$(PORT)
DOCKER_COMPOSE ?= docker compose
COMPOSE_FILE ?= deploy/docker-compose.yml

.PHONY: help bootstrap venv install-backend install-frontend dev-backend dev-frontend build-frontend serve test test-backend test-frontend check clean docker-build docker-up docker-down docker-logs docker-ps

help:
	@echo "KicTarce targets:"
	@echo "  make bootstrap       Create .venv and install backend + frontend dependencies"
	@echo "  make dev-backend     Run FastAPI with reload on $(HOST):$(PORT) (VIEWER_ROOTS=$(VIEWER_ROOTS))"
	@echo "  make dev-frontend    Run Vite dev server on :5173 (proxies /api to :$(PORT))"
	@echo "  make build-frontend  Build production frontend into frontend/dist"
	@echo "  make serve           Build frontend and serve the complete viewer on :$(PORT)"
	@echo "  make test            Run backend pytest and frontend vitest"
	@echo "  make check           Run svelte-check and Python sanity checks"
	@echo "  make docker-build    Build the KicTarce Docker image"
	@echo "  make docker-up       Build and start the Docker Compose service"
	@echo "  make docker-down     Stop and remove the Docker Compose service"
	@echo "  make docker-logs     Follow container logs"
	@echo "  make docker-ps       Show container status"

$(VENV)/bin/python:
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install -r backend/requirements-dev.txt

bootstrap: $(VENV)/bin/python
	cd frontend && npm install

install-backend: $(VENV)/bin/python

install-frontend:
	cd frontend && npm install

dev-backend: install-backend
	KICTARCE_AUTH="$(KICTARCE_AUTH)" VIEWER_ROOTS="$(VIEWER_ROOTS)" $(VENV)/bin/uvicorn app.main:app --app-dir backend --host $(HOST) --port $(PORT) --reload

dev-frontend: install-frontend
	cd frontend && npm run dev

build-frontend: install-frontend
	cd frontend && npm run build

serve: build-frontend install-backend
	KICTARCE_AUTH="$(KICTARCE_AUTH)" VIEWER_ROOTS="$(VIEWER_ROOTS)" $(VENV)/bin/uvicorn app.main:app --app-dir backend --host $(HOST) --port $(PORT)

test-backend: install-backend
	cd backend && ../$(VENV)/bin/pytest

test-frontend: install-frontend
	cd frontend && npm test

test: test-backend test-frontend

check: install-backend install-frontend
	cd frontend && npm run check
	cd backend && ../$(VENV)/bin/python -m compileall -q kicad app

clean:
	rm -rf frontend/dist frontend/.svelte-kit backend/__pycache__ backend/kicad/__pycache__ backend/app/__pycache__ backend/tests/__pycache__ .pytest_cache backend/.pytest_cache

docker-build:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) build

docker-up:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) up -d --build

docker-down:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) down

docker-logs:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) logs -f --tail=100

docker-ps:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) ps
