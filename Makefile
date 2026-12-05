.PHONY: install run test lint up down demo load
install:
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
run:            ## local dev server, in-memory limits (no Redis needed)
	cp -n .env.example .env || true
	set -a && . ./.env && set +a && uvicorn app.main:create_app --factory --reload --port 8000
test:
	pytest -q
lint:
	ruff check .
up:
	cp -n .env.example .env || true
	docker compose up --build
down:
	docker compose down -v
demo:           ## scripted failover demo against a running gateway
	bash scripts/demo_failover.sh
load:
	python scripts/load_test.py --requests 300 --concurrency 20 --model demo
