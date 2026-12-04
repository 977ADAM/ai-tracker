.DEFAULT_GOAL := help

.PHONY: help install ruff backend frontend build check types lint lint-fix format format-check migrate migrate-down migration build up down logs

help:
	@echo "install  Install Python and Node.js dependencies"
	@echo "migrate       Apply the database migrations with Alembic"
	@echo "migration     Create an empty migration (name=...)"
	@echo "migrate-down  Revert the last migration"
	@echo "backend       Start the Python API"
	@echo "frontend      Start the web interface for development"
	@echo "build         Build the web interface"
	@echo "types         Check Svelte and TypeScript"
	@echo "lint          Check the frontend with ESLint"
	@echo "lint-fix      Apply the ESLint fixes"
	@echo "format        Format the frontend with Prettier"
	@echo "format-check  Check the Prettier formatting"
	@echo "check         Types, formatting, and lint in one go"
	@echo "up     Build and start the whole app with docker compose"
	@echo "down   Stop the compose stack"
	@echo "logs   Follow the logs of the compose stack"

install:
	cd backend && uv sync
	cd frontend && npm ci

ruff:
	cd backend && ruff check --fix .

migrate:
	cd backend && uv run alembic upgrade head

migrate-down:
	cd backend && uv run alembic downgrade -1

migration:
	cd backend && uv run alembic revision -m "$(name)"

backend:
	@cd backend && uv run fastapi dev

frontend:
	cd frontend && npm run dev

check: types format-check lint

types:
	cd frontend && npm run check

lint:
	cd frontend && npm run lint

lint-fix:
	cd frontend && npm run lint:fix

format:
	cd frontend && npm run format

format-check:
	cd frontend && npm run format:check

build:
	docker compose build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f
