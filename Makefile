.PHONY: install dev-api dev-web lint test web-typecheck web-test web-build e2e seed migrate eval-chat eval-chat-test zhipu-key zhipu-check

install:
	cd backend && uv sync
	cd frontend && npm install

dev-api:
	cd backend && uv run uvicorn app.main:app --reload --port 8010

dev-web:
	cd frontend && npm run dev

lint:
	cd backend && uv run ruff check .

test:
	cd backend && uv run pytest -q

web-typecheck:
	cd frontend && npm run typecheck

web-test:
	cd frontend && npm run test

web-build:
	cd frontend && npm run build

e2e: web-build
	cd frontend && npm run e2e

seed:
	cd backend && uv run python -m app.seed

migrate:
	@if [ -z "$(DB_PATH)" ]; then echo "usage: make migrate DB_PATH=/abs/path/to/new.db"; exit 1; fi
	cd backend && DB_PATH="$(DB_PATH)" uv run alembic upgrade head

eval-chat:
	PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
	  --split dev,validation \
	  --cards eval/chat_cases/card_cases.json \
	  --fixture eval/chat_fixture.json \
	  --mode mock --web mock --now 2026-12-06

eval-chat-test:
	PYTHONPATH=backend uv run --project backend python eval/chat_run.py \
	  --split test \
	  --cards eval/chat_cases/card_cases.json \
	  --fixture eval/chat_fixture.json \
	  --mode mock --web mock --now 2026-12-06

zhipu-key:
	@python3 scripts/set_zhipu_key.py
	@python3 scripts/check_zhipu_search.py

zhipu-check:
	@python3 scripts/check_zhipu_search.py
