FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /uvx /bin/
# Bibliotecas que o driver ODBC do SQL Server (embutido no mssql-python) carrega; Pango,
# HarfBuzz e fontes para o WeasyPrint gerar os PDFs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
       libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

# --- Desenvolvimento: código montado por volume, reload automático -------------
FROM base AS dev
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache
CMD ["sh", "scripts/dev-entrypoint.sh"]

# --- Produção ------------------------------------------------------------------
FROM base AS prod-deps
COPY pyproject.toml uv.lock ./
RUN UV_COMPILE_BYTECODE=1 uv sync --frozen --no-dev --no-install-project --no-cache

FROM python:3.12-slim AS prod
ENV PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:$PATH"
RUN apt-get update \
    && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
       libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 relatai
COPY --from=prod-deps /opt/venv /opt/venv
WORKDIR /app
COPY --chown=relatai:relatai alembic.ini ./
COPY --chown=relatai:relatai migrations ./migrations
COPY --chown=relatai:relatai app ./app
USER relatai
EXPOSE 8000
# Migrações rodam como etapa separada do deploy: `alembic upgrade head`.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
