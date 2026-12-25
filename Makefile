.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help env up down logs ps restart clean test test-backend test-frontend e2e lint lint-backend lint-frontend migrate migration seed psql psql-hr demo-pesado demo-mysql demo-mariadb demo-sqlserver demo-oracle demo-stop copilot-check copilot-eval security-check

help: ## Lista os comandos
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

env: ## Cria .env a partir de .env.example (se ainda não existir)
	@test -f .env || (cp .env.example .env && echo ".env criado a partir de .env.example")

up: env ## Sobe todo o ambiente (build + detach)
	$(COMPOSE) up --build -d
	@echo ""
	@echo "  Frontend:  http://localhost:$${RELATAI_WEB_PORT:-5173}"
	@echo "  API docs:  http://localhost:$${RELATAI_API_PORT:-8000}/docs"
	@echo "  Login de desenvolvimento: veja RELATAI_DEV_ADMIN_EMAIL/PASSWORD no .env"

down: ## Para os containers (mantém os dados)
	$(COMPOSE) --profile '*' down

restart: ## Reinicia backend e frontend
	$(COMPOSE) restart backend frontend

logs: ## Acompanha os logs
	$(COMPOSE) logs -f --tail=100

ps: ## Estado dos serviços
	$(COMPOSE) ps

clean: ## Para tudo e APAGA os volumes (bancos locais são recriados do zero)
	$(COMPOSE) --profile '*' down -v

test: test-backend test-frontend ## Roda todos os testes

test-backend: env ## Testes do backend (PostgreSQL real, migrações reais)
	$(COMPOSE) run --rm backend pytest

test-frontend: env ## Testes do frontend (Vitest)
	$(COMPOSE) run --rm --no-deps frontend npm test

e2e: env ## Ponta a ponta (Playwright) com o ambiente no ar: `make up` antes; precisa de Node 22 no computador
	cd e2e && npm ci && npx playwright install chromium && npx tsc -p . && npx playwright test

lint: lint-backend lint-frontend ## Lint + checagem de tipos

lint-backend: env
	$(COMPOSE) run --rm --no-deps backend sh -c "ruff check . && ruff format --check . && mypy app tests"

lint-frontend: env
	$(COMPOSE) run --rm --no-deps frontend sh -c "npm run lint && npm run typecheck"

migrate: ## Aplica as migrações pendentes
	$(COMPOSE) exec backend alembic upgrade head

migration: ## Gera migração a partir dos modelos: make migration m="descrição"
	@test -n "$(m)" || (echo 'Uso: make migration m="descrição"' && exit 1)
	$(COMPOSE) exec backend alembic revision --autogenerate -m "$(m)"

seed: ## Cria a organização e o admin de desenvolvimento
	$(COMPOSE) exec backend python -m app.cli seed-dev

psql: ## Shell SQL no banco interno
	$(COMPOSE) exec db psql -U relatai -d relatai

psql-hr: ## Shell SQL no banco fictício de RH
	$(COMPOSE) exec hr-demo-db psql -U hr_owner -d hr_demo

# --- O mesmo banco fictício de RH em outros bancos (sobem só quando pedidos) ---------------
# Conecte pelo RelatAI com servidor hr-demo-<banco>, usuário relatai_reader e a senha
# HR_DEMO_READER_PASSWORD do .env. Detalhes: docs/DATABASE_CONNECTORS.md.

copilot-check: ## Testa a conexão com a IA do Copilot (gasta 1 pedido da cota)
	$(COMPOSE) exec backend python -m app.cli copilot-check

security-check: env ## Revisão de segurança automática: dependências vulneráveis (Python e npm) e testes de invasão internos
	$(COMPOSE) run --rm backend sh -c "uv export --frozen --no-hashes --all-groups > /tmp/req.txt && pip install -q pip-audit && pip-audit -r /tmp/req.txt --progress-spinner off"
	$(COMPOSE) run --rm --no-deps frontend npm audit --omit=dev
	$(COMPOSE) run --rm backend pytest -q tests/test_security_review.py tests/test_tenancy.py tests/test_security.py

copilot-eval: env ## Avaliação do Copilot em pt-BR com a IA de verdade (gasta ~30–60 pedidos da cota); CASOS=filtro, BANCO=sqlserver (make demo-sqlserver antes), COLECAO=completa
	$(COMPOSE) run --rm -e RELATAI_COPILOT_EVAL=1 -e RELATAI_COPILOT_EVAL_BANCO=$(BANCO) -e RELATAI_COPILOT_EVAL_SUITE=$(COLECAO) backend pytest tests/copilot_eval -q -p no:cacheprovider $(if $(CASOS),-k "$(CASOS)")

demo-pesado: ## Massa pesada de folha (~2 milhões de lançamentos, área “folha”) no banco fictício de RH
	$(COMPOSE) exec -T hr-demo-db psql -U hr_owner -d hr_demo -q < docker/hr-demo/heavy/folha.sql

demo-mysql: env ## Banco fictício de RH também em MySQL (servidor hr-demo-mysql)
	$(COMPOSE) --profile mysql up -d --wait hr-demo-mysql
	$(COMPOSE) exec backend python scripts/seed_demo_engines.py mysql

demo-mariadb: env ## Banco fictício de RH também em MariaDB (servidor hr-demo-mariadb)
	$(COMPOSE) --profile mariadb up -d --wait hr-demo-mariadb
	$(COMPOSE) exec backend python scripts/seed_demo_engines.py mariadb

# SQL Server e Oracle juntos não cabem numa VM de 4 GB: subir um para o outro.
demo-sqlserver: env ## Banco fictício de RH também em SQL Server (servidor hr-demo-sqlserver)
	@echo "Parando o Oracle de teste (se estiver ligado) para liberar memória…"
	@$(COMPOSE) --profile oracle stop hr-demo-oracle
	$(COMPOSE) --profile sqlserver up -d --wait hr-demo-sqlserver
	$(COMPOSE) exec backend python scripts/seed_demo_engines.py sqlserver

demo-oracle: env ## Banco fictício de RH também em Oracle (servidor hr-demo-oracle, serviço FREEPDB1)
	@echo "Parando o SQL Server de teste (se estiver ligado) para liberar memória…"
	@$(COMPOSE) --profile sqlserver stop hr-demo-sqlserver
	$(COMPOSE) --profile oracle up -d --wait hr-demo-oracle
	$(COMPOSE) exec backend python scripts/seed_demo_engines.py oracle

demo-stop: ## Para os bancos fictícios extras (mantém os dados)
	$(COMPOSE) --profile '*' stop hr-demo-mysql hr-demo-mariadb hr-demo-sqlserver hr-demo-oracle
