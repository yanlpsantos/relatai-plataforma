#!/bin/sh
# Entrypoint do container de desenvolvimento: migra, cria o admin de dev e sobe com reload.
set -e

alembic upgrade head
python -m app.cli seed-dev || echo "AVISO: seed-dev não executado (veja RELATAI_DEV_ADMIN_PASSWORD no .env)."
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --reload --reload-dir app
