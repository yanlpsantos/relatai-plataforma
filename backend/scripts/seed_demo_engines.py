"""Carrega o banco fictício de RH em MySQL, MariaDB, SQL Server ou Oracle (desenvolvimento).

Copia schema e dados do `hr-demo-db` (PostgreSQL), para que todos os bancos tenham exatamente
o mesmo conteúdo, e cria o usuário somente leitura `relatai_reader` (senha
HR_DEMO_READER_PASSWORD), no mesmo padrão exigido dos clientes. Pode rodar de novo: o que já
existe é mantido (use --reset para recarregar os dados).

Uso, dentro do container do backend (o `make demo-<banco>` já faz isso):
    python scripts/seed_demo_engines.py mysql|mariadb|sqlserver|oracle [--reset]
"""

import argparse
import os
import sys
from collections.abc import Callable
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Column,
    Date,
    Engine,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    bindparam,
    create_engine,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import URL

READER = "relatai_reader"

# --- Schema (espelha docker/hr-demo/init/01-schema.sql, em SQL portável) -------------------

metadata = MetaData()

companies = Table(
    "companies",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("cnpj", CHAR(14), nullable=False, unique=True, comment="CNPJ (somente dígitos)"),
    Column("legal_name", String(150), nullable=False, comment="Razão social"),
    Column("trade_name", String(100), nullable=False, comment="Nome fantasia"),
    Column("city", String(80), nullable=False, comment="Cidade da sede"),
    Column("state", CHAR(2), nullable=False, comment="UF da sede"),
    comment="Empresas do grupo",
)

departments = Table(
    "departments",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("code", String(10), nullable=False, comment="Código do departamento"),
    Column("name", String(100), nullable=False, comment="Nome do departamento"),
    Column("area", String(10), nullable=False, comment="Área funcional"),
    Column("cost_center", String(12), nullable=False, comment="Centro de custo"),
    UniqueConstraint("company_id", "code"),
    comment="Departamentos",
)

positions = Table(
    "positions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("code", String(10), nullable=False, unique=True, comment="Código do cargo"),
    Column("title", String(100), nullable=False, comment="Nome do cargo"),
    Column("area", String(10), nullable=False, comment="Área funcional do cargo"),
    Column("base_salary", Numeric(12, 2), nullable=False, comment="Salário base do cargo"),
    CheckConstraint("base_salary > 0", name="ck_positions_base_salary"),
    comment="Cargos",
)

employees = Table(
    "employees",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("registration_number", Integer, nullable=False, comment="Matrícula"),
    Column("full_name", String(150), nullable=False, comment="Nome completo"),
    Column("cpf", CHAR(11), nullable=False, unique=True, comment="CPF (somente dígitos)"),
    Column("birth_date", Date, nullable=False, comment="Data de nascimento"),
    Column("gender", CHAR(1), nullable=False, comment="Sexo (F/M)"),
    Column("email", String(150), nullable=False, comment="E-mail corporativo"),
    Column("department_id", Integer, ForeignKey("departments.id"), nullable=False),
    Column("position_id", Integer, ForeignKey("positions.id"), nullable=False),
    Column("manager_id", Integer, ForeignKey("employees.id"), comment="Gestor imediato"),
    Column("admission_date", Date, nullable=False, comment="Data de admissão"),
    Column("termination_date", Date, comment="Data de desligamento"),
    Column(
        "status",
        String(12),
        nullable=False,
        comment="Situação: ACTIVE (ativo), ON_LEAVE (afastado), TERMINATED (desligado)",
    ),
    Column("salary", Numeric(12, 2), nullable=False, comment="Salário mensal"),
    UniqueConstraint("company_id", "registration_number"),
    CheckConstraint("gender IN ('F', 'M')", name="ck_employees_gender"),
    CheckConstraint("status IN ('ACTIVE', 'ON_LEAVE', 'TERMINATED')", name="ck_employees_status"),
    CheckConstraint("salary > 0", name="ck_employees_salary"),
    CheckConstraint(
        "(status = 'TERMINATED' AND termination_date IS NOT NULL"
        " AND termination_date >= admission_date)"
        " OR (status <> 'TERMINATED' AND termination_date IS NULL)",
        name="ck_employees_termination",
    ),
    Index("ix_employees_department", "department_id"),
    Index("ix_employees_position", "position_id"),
    Index("ix_employees_status", "status"),
    comment="Colaboradores",
)

TABLES = (companies, departments, positions, employees)


# --- Conexões ------------------------------------------------------------------------------


def env(key: str, default: str | None = None) -> str:
    value = os.environ.get(key, default)
    if not value:
        sys.exit(f"Defina {key} no .env (veja .env.example).")
    return value


def source_engine() -> Engine:
    return create_engine(
        URL.create(
            "postgresql+psycopg",
            username="hr_owner",
            password=env("HR_DEMO_OWNER_PASSWORD", "hr_owner"),
            host=os.environ.get("HR_DEMO_HOST", "hr-demo-db"),
            port=int(os.environ.get("HR_DEMO_PORT", "5432")),
            database="hr_demo",
        )
    )


def read_source() -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    with source_engine().connect() as conn:
        for table in TABLES:
            source = table.to_metadata(MetaData(), schema="hr")
            result = conn.execute(select(source).order_by(source.c.id))
            rows[table.name] = [dict(row._mapping) for row in result]
    return rows


def load(engine: Engine, rows: dict[str, list[dict[str, Any]]], *, reset: bool) -> None:
    if inspect(engine).has_table("employees"):
        if not reset:
            print("  tabelas já existem; dados mantidos (use --reset para recarregar)")
            return
        metadata.drop_all(engine)
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(companies.insert(), rows["companies"])
        conn.execute(departments.insert(), rows["departments"])
        conn.execute(positions.insert(), rows["positions"])
        # Gestores podem vir depois dos subordinados: insere sem gestor e preenche em seguida.
        conn.execute(employees.insert(), [{**r, "manager_id": None} for r in rows["employees"]])
        managers = [
            {"b_id": r["id"], "b_manager": r["manager_id"]}
            for r in rows["employees"]
            if r["manager_id"] is not None
        ]
        conn.execute(
            update(employees)
            .where(employees.c.id == bindparam("b_id"))
            .values(manager_id=bindparam("b_manager")),
            managers,
        )
    counts = ", ".join(f"{t.name}={len(rows[t.name])}" for t in TABLES)
    print(f"  dados carregados ({counts})")


# --- Por banco -----------------------------------------------------------------------------


def seed_mysql(driver: str, host: str, reset: bool) -> None:
    root = URL.create(
        driver,
        username="root",
        password=env("HR_DEMO_MYSQL_ROOT_PASSWORD"),
        host=host,
        port=3306,
        database="hr_demo",
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(root)
    load(engine, read_source(), reset=reset)
    with engine.begin() as conn:
        password = {"password": env("HR_DEMO_READER_PASSWORD")}
        conn.execute(
            text(f"CREATE USER IF NOT EXISTS '{READER}'@'%' IDENTIFIED BY :password"), password
        )
        conn.execute(text(f"ALTER USER '{READER}'@'%' IDENTIFIED BY :password"), password)
        conn.execute(text(f"GRANT SELECT ON hr_demo.* TO '{READER}'@'%'"))


def seed_sqlserver(host: str, reset: bool) -> None:
    def engine_for(database: str) -> Engine:
        url = URL.create(
            "mssql+mssqlpython",
            username="sa",
            password=env("HR_DEMO_MSSQL_SA_PASSWORD"),
            host=host,
            port=1433,
            database=database,
            query={"Encrypt": "Mandatory", "TrustServerCertificate": "yes"},
        )
        return create_engine(url, isolation_level="AUTOCOMMIT")

    with engine_for("master").connect() as conn:
        conn.execute(text("IF DB_ID('hr_demo') IS NULL CREATE DATABASE hr_demo"))
        # Logins: o leitor (só SELECT) e o dono, que pode escrever (testa o aviso da interface).
        for login, password, policy in (
            (READER, env("HR_DEMO_READER_PASSWORD"), "ON"),
            ("hr_owner", env("HR_DEMO_OWNER_PASSWORD", "hr_owner"), "OFF"),
        ):
            conn.execute(
                text(
                    "DECLARE @sql nvarchar(max) = N'LOGIN ' + QUOTENAME(:login)"
                    " + N' WITH PASSWORD = ' + QUOTENAME(:password, '''')"
                    " + N', CHECK_POLICY = ' + :policy;"
                    " IF SUSER_ID(:login) IS NULL SET @sql = N'CREATE ' + @sql"
                    " ELSE SET @sql = N'ALTER ' + @sql;"
                    " EXEC (@sql)"
                ),
                {"login": login, "password": password, "policy": policy},
            )

    engine = engine_for("hr_demo")
    load(engine, read_source(), reset=reset)
    with engine.connect() as conn:
        for user, roles in (
            (READER, ("db_datareader",)),
            ("hr_owner", ("db_datareader", "db_datawriter")),
        ):
            conn.execute(text(f"IF USER_ID('{user}') IS NULL CREATE USER {user} FOR LOGIN {user}"))
            for role in roles:
                conn.execute(text(f"ALTER ROLE {role} ADD MEMBER {user}"))


def seed_oracle(host: str, reset: bool) -> None:
    def engine_for(username: str, password: str) -> Engine:
        url = URL.create(
            "oracle+oracledb",
            username=username,
            password=password,
            host=host,
            port=1521,
            query={"service_name": "FREEPDB1"},
        )
        return create_engine(url)

    owner = engine_for("hr", env("HR_DEMO_OWNER_PASSWORD", "hr_owner"))
    load(owner, read_source(), reset=reset)

    reader_password = env("HR_DEMO_READER_PASSWORD")
    if '"' in reader_password:
        sys.exit("HR_DEMO_READER_PASSWORD não pode conter aspas duplas (limitação do Oracle).")
    admin = engine_for("system", env("HR_DEMO_ORACLE_PASSWORD"))
    with admin.begin() as conn:
        exists = conn.scalar(
            text("SELECT COUNT(*) FROM dba_users WHERE username = :name"),
            {"name": READER.upper()},
        )
        # DDL do Oracle não aceita parâmetros; a senha vai entre aspas duplas (validada acima).
        verb = "ALTER" if exists else "CREATE"
        conn.execute(text(f'{verb} USER {READER} IDENTIFIED BY "{reader_password}"'))
        conn.execute(text(f"GRANT CREATE SESSION TO {READER}"))
    with owner.begin() as conn:
        for table in TABLES:
            conn.execute(text(f"GRANT SELECT ON {table.name} TO {READER}"))


SEEDERS: dict[str, Callable[[bool], None]] = {
    "mysql": lambda reset: seed_mysql(
        "mysql+pymysql", os.environ.get("HR_DEMO_MYSQL_HOST", "hr-demo-mysql"), reset
    ),
    "mariadb": lambda reset: seed_mysql(
        "mariadb+pymysql", os.environ.get("HR_DEMO_MARIADB_HOST", "hr-demo-mariadb"), reset
    ),
    "sqlserver": lambda reset: seed_sqlserver(
        os.environ.get("HR_DEMO_SQLSERVER_HOST", "hr-demo-sqlserver"), reset
    ),
    "oracle": lambda reset: seed_oracle(
        os.environ.get("HR_DEMO_ORACLE_HOST", "hr-demo-oracle"), reset
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("engine", choices=sorted(SEEDERS))
    parser.add_argument("--reset", action="store_true", help="apaga e recarrega os dados")
    args = parser.parse_args()
    print(f"Banco fictício de RH → {args.engine}")
    SEEDERS[args.engine](args.reset)
    print(f"  usuário somente leitura: {READER} (senha: HR_DEMO_READER_PASSWORD no .env)")


if __name__ == "__main__":
    main()
