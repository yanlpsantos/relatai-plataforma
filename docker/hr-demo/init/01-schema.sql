-- Banco FICTÍCIO de RH para desenvolvimento e demonstração do RelatAI.
-- Simula o banco de um cliente. Nenhum dado aqui corresponde a pessoas ou empresas reais.

CREATE SCHEMA hr;
COMMENT ON SCHEMA hr IS 'Recursos Humanos (dados fictícios)';

CREATE TABLE hr.companies (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cnpj        char(14)     NOT NULL UNIQUE,
    legal_name  varchar(150) NOT NULL,
    trade_name  varchar(100) NOT NULL,
    city        varchar(80)  NOT NULL,
    state       char(2)      NOT NULL
);
COMMENT ON TABLE  hr.companies            IS 'Empresas do grupo';
COMMENT ON COLUMN hr.companies.cnpj       IS 'CNPJ (somente dígitos)';
COMMENT ON COLUMN hr.companies.legal_name IS 'Razão social';
COMMENT ON COLUMN hr.companies.trade_name IS 'Nome fantasia';
COMMENT ON COLUMN hr.companies.city       IS 'Cidade da sede';
COMMENT ON COLUMN hr.companies.state      IS 'UF da sede';

CREATE TABLE hr.departments (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id  integer      NOT NULL REFERENCES hr.companies (id),
    code        varchar(10)  NOT NULL,
    name        varchar(100) NOT NULL,
    area        varchar(10)  NOT NULL,
    cost_center varchar(12)  NOT NULL,
    UNIQUE (company_id, code)
);
COMMENT ON TABLE  hr.departments             IS 'Departamentos';
COMMENT ON COLUMN hr.departments.code        IS 'Código do departamento';
COMMENT ON COLUMN hr.departments.name        IS 'Nome do departamento';
COMMENT ON COLUMN hr.departments.area        IS 'Área funcional';
COMMENT ON COLUMN hr.departments.cost_center IS 'Centro de custo';

CREATE TABLE hr.positions (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code        varchar(10)   NOT NULL UNIQUE,
    title       varchar(100)  NOT NULL,
    area        varchar(10)   NOT NULL,
    base_salary numeric(12,2) NOT NULL CHECK (base_salary > 0)
);
COMMENT ON TABLE  hr.positions             IS 'Cargos';
COMMENT ON COLUMN hr.positions.code        IS 'Código do cargo';
COMMENT ON COLUMN hr.positions.title       IS 'Nome do cargo';
COMMENT ON COLUMN hr.positions.area        IS 'Área funcional do cargo';
COMMENT ON COLUMN hr.positions.base_salary IS 'Salário base do cargo';

CREATE TABLE hr.employees (
    id                  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id          integer       NOT NULL REFERENCES hr.companies (id),
    registration_number integer       NOT NULL,
    full_name           varchar(150)  NOT NULL,
    cpf                 char(11)      NOT NULL UNIQUE,
    birth_date          date          NOT NULL,
    gender              char(1)       NOT NULL CHECK (gender IN ('F', 'M')),
    email               varchar(150)  NOT NULL,
    department_id       integer       NOT NULL REFERENCES hr.departments (id),
    position_id         integer       NOT NULL REFERENCES hr.positions (id),
    manager_id          integer       REFERENCES hr.employees (id),
    admission_date      date          NOT NULL,
    termination_date    date,
    status              varchar(12)   NOT NULL CHECK (status IN ('ACTIVE', 'ON_LEAVE', 'TERMINATED')),
    salary              numeric(12,2) NOT NULL CHECK (salary > 0),
    UNIQUE (company_id, registration_number),
    CHECK (termination_date IS NULL OR termination_date >= admission_date),
    CHECK ((status = 'TERMINATED') = (termination_date IS NOT NULL))
);
CREATE INDEX ix_employees_department ON hr.employees (department_id);
CREATE INDEX ix_employees_position   ON hr.employees (position_id);
CREATE INDEX ix_employees_status     ON hr.employees (status);

COMMENT ON TABLE  hr.employees                     IS 'Colaboradores';
COMMENT ON COLUMN hr.employees.registration_number IS 'Matrícula';
COMMENT ON COLUMN hr.employees.full_name           IS 'Nome completo';
COMMENT ON COLUMN hr.employees.cpf                 IS 'CPF (somente dígitos)';
COMMENT ON COLUMN hr.employees.birth_date          IS 'Data de nascimento';
COMMENT ON COLUMN hr.employees.gender              IS 'Sexo (F/M)';
COMMENT ON COLUMN hr.employees.email               IS 'E-mail corporativo';
COMMENT ON COLUMN hr.employees.manager_id          IS 'Gestor imediato';
COMMENT ON COLUMN hr.employees.admission_date      IS 'Data de admissão';
COMMENT ON COLUMN hr.employees.termination_date    IS 'Data de desligamento';
COMMENT ON COLUMN hr.employees.status              IS 'Situação: ACTIVE (ativo), ON_LEAVE (afastado), TERMINATED (desligado)';
COMMENT ON COLUMN hr.employees.salary              IS 'Salário mensal';
