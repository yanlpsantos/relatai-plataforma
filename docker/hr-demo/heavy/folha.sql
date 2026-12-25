-- Massa PESADA de folha de pagamento (fictícia) para testar relatórios demorados — por exemplo, a
-- tela de carregamento com o andamento. Fica numa área à parte (“folha”): as 4 tabelas de “hr”
-- não mudam. Cerca de 2 milhões de lançamentos: cada colaborador × 120 competências (10 anos) ×
-- 28 eventos. Recriada do zero a cada execução (os mesmos dados: semente fixa).
-- Uso: make demo-pesado

\set ON_ERROR_STOP on

DROP SCHEMA IF EXISTS folha CASCADE;
CREATE SCHEMA folha;
COMMENT ON SCHEMA folha IS 'Folha de pagamento (dados fictícios, massa pesada para testes)';

CREATE TABLE folha.eventos (
    codigo varchar(6)  PRIMARY KEY,
    nome   varchar(60) NOT NULL,
    tipo   varchar(10) NOT NULL CHECK (tipo IN ('PROVENTO', 'DESCONTO')),
    fator  numeric(6,4) NOT NULL -- valor ≈ salário × fator (± variação)
);
COMMENT ON TABLE  folha.eventos        IS 'Eventos (verbas) da folha';
COMMENT ON COLUMN folha.eventos.codigo IS 'Código do evento';
COMMENT ON COLUMN folha.eventos.nome   IS 'Nome do evento';
COMMENT ON COLUMN folha.eventos.tipo   IS 'Tipo: PROVENTO ou DESCONTO';

INSERT INTO folha.eventos (codigo, nome, tipo, fator) VALUES
    ('0001', 'Salário base', 'PROVENTO', 1.0000),
    ('0010', 'Horas extras 50%', 'PROVENTO', 0.0800),
    ('0011', 'Horas extras 100%', 'PROVENTO', 0.0400),
    ('0020', 'Adicional noturno', 'PROVENTO', 0.0300),
    ('0030', 'Adicional de insalubridade', 'PROVENTO', 0.0600),
    ('0031', 'Adicional de periculosidade', 'PROVENTO', 0.0500),
    ('0040', 'Comissões', 'PROVENTO', 0.0700),
    ('0050', 'Gratificação de função', 'PROVENTO', 0.0900),
    ('0060', 'Descanso semanal remunerado', 'PROVENTO', 0.0200),
    ('0070', 'Prêmio por desempenho', 'PROVENTO', 0.0500),
    ('0080', 'Ajuda de custo', 'PROVENTO', 0.0300),
    ('0090', 'Auxílio-creche', 'PROVENTO', 0.0250),
    ('0100', 'Salário-família', 'PROVENTO', 0.0100),
    ('0110', 'Anuênio', 'PROVENTO', 0.0200),
    ('0500', 'INSS', 'DESCONTO', 0.0900),
    ('0510', 'IRRF', 'DESCONTO', 0.0750),
    ('0520', 'Vale-transporte', 'DESCONTO', 0.0600),
    ('0530', 'Vale-refeição (coparticipação)', 'DESCONTO', 0.0200),
    ('0540', 'Plano de saúde', 'DESCONTO', 0.0350),
    ('0541', 'Plano odontológico', 'DESCONTO', 0.0080),
    ('0550', 'Seguro de vida', 'DESCONTO', 0.0050),
    ('0560', 'Contribuição sindical', 'DESCONTO', 0.0100),
    ('0570', 'Pensão alimentícia', 'DESCONTO', 0.0400),
    ('0580', 'Empréstimo consignado', 'DESCONTO', 0.0500),
    ('0590', 'Faltas e atrasos', 'DESCONTO', 0.0150),
    ('0600', 'Adiantamento salarial', 'DESCONTO', 0.4000),
    ('0610', 'Farmácia (convênio)', 'DESCONTO', 0.0100),
    ('0620', 'Previdência privada', 'DESCONTO', 0.0300);

CREATE TABLE folha.lancamentos (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id  integer       NOT NULL REFERENCES hr.employees (id),
    competencia  date          NOT NULL,
    evento       varchar(6)    NOT NULL REFERENCES folha.eventos (codigo),
    referencia   numeric(8,2),
    valor        numeric(12,2) NOT NULL
);
COMMENT ON TABLE  folha.lancamentos             IS 'Lançamentos da folha de pagamento';
COMMENT ON COLUMN folha.lancamentos.employee_id IS 'Colaborador';
COMMENT ON COLUMN folha.lancamentos.competencia IS 'Competência (mês da folha)';
COMMENT ON COLUMN folha.lancamentos.evento      IS 'Evento (verba)';
COMMENT ON COLUMN folha.lancamentos.referencia  IS 'Referência (horas, dias ou %)';
COMMENT ON COLUMN folha.lancamentos.valor       IS 'Valor';

SELECT setseed(0.42);
INSERT INTO folha.lancamentos (employee_id, competencia, evento, referencia, valor)
SELECT e.id,
       c.competencia,
       ev.codigo,
       CASE WHEN ev.codigo IN ('0010', '0011', '0020') THEN round((random() * 30)::numeric, 2) END,
       round((e.salary * ev.fator * (0.85 + random() * 0.3))::numeric, 2)
FROM hr.employees e
CROSS JOIN generate_series(date '2016-10-01', date '2026-09-01', interval '1 month') AS c(competencia)
CROSS JOIN folha.eventos ev;

CREATE INDEX ix_lancamentos_employee ON folha.lancamentos (employee_id);
ANALYZE folha.eventos;
ANALYZE folha.lancamentos;

GRANT USAGE ON SCHEMA folha TO relatai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA folha TO relatai_reader;

SELECT count(*) AS lancamentos FROM folha.lancamentos;
