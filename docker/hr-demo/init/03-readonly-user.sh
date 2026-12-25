#!/bin/sh
# Cria o usuário somente leitura que o RelatAI usará para consultar o banco fictício.
# É o mesmo padrão exigido dos clientes: SELECT apenas no necessário, transações read-only.
set -eu

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" \
     --dbname "$POSTGRES_DB" \
     -v reader_password="${HR_DEMO_READER_PASSWORD:?defina HR_DEMO_READER_PASSWORD}" <<'EOSQL'
CREATE ROLE relatai_reader LOGIN PASSWORD :'reader_password';
ALTER ROLE relatai_reader SET default_transaction_read_only = on;
ALTER ROLE relatai_reader SET statement_timeout = '30s';

REVOKE ALL ON DATABASE hr_demo FROM PUBLIC;
GRANT CONNECT ON DATABASE hr_demo TO relatai_reader;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA hr TO relatai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA hr TO relatai_reader;
EOSQL
