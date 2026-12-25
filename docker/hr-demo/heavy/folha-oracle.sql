-- Massa PESADA de folha de pagamento (fictícia) no Oracle — equivalente a folha.sql (PostgreSQL).
-- Cria o usuário/schema FOLHA no FREEPDB1, ao lado de HR (carregado por seed_demo_engines.py),
-- com ~4 milhões de lançamentos: cada colaborador × 120 competências (10 anos) × 28 eventos.
-- Recriada do zero a cada execução (os mesmos dados: semente fixa).
-- Uso (como SYSTEM no FREEPDB1): sqlplus system/<senha>@//127.0.0.1:1521/FREEPDB1 @folha-oracle.sql

WHENEVER SQLERROR EXIT FAILURE
SET SERVEROUTPUT ON

BEGIN
    EXECUTE IMMEDIATE 'DROP USER folha CASCADE';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE != -1918 THEN RAISE; END IF;  -- ORA-01918: usuário não existe
END;
/

CREATE USER folha NO AUTHENTICATION DEFAULT TABLESPACE users QUOTA UNLIMITED ON users;
GRANT REFERENCES ON hr.employees TO folha;
GRANT SELECT ON hr.employees TO folha;

CREATE TABLE folha.eventos (
    codigo VARCHAR2(6)  PRIMARY KEY,
    nome   VARCHAR2(60) NOT NULL,
    tipo   VARCHAR2(10) NOT NULL CHECK (tipo IN ('PROVENTO', 'DESCONTO')),
    fator  NUMBER(6,4)  NOT NULL -- valor ≈ salário × fator (± variação)
);
COMMENT ON TABLE  folha.eventos        IS 'Eventos (verbas) da folha';
COMMENT ON COLUMN folha.eventos.codigo IS 'Código do evento';
COMMENT ON COLUMN folha.eventos.nome   IS 'Nome do evento';
COMMENT ON COLUMN folha.eventos.tipo   IS 'Tipo: PROVENTO ou DESCONTO';

INSERT ALL
    INTO folha.eventos VALUES ('0001', 'Salário base', 'PROVENTO', 1.0000)
    INTO folha.eventos VALUES ('0010', 'Horas extras 50%', 'PROVENTO', 0.0800)
    INTO folha.eventos VALUES ('0011', 'Horas extras 100%', 'PROVENTO', 0.0400)
    INTO folha.eventos VALUES ('0020', 'Adicional noturno', 'PROVENTO', 0.0300)
    INTO folha.eventos VALUES ('0030', 'Adicional de insalubridade', 'PROVENTO', 0.0600)
    INTO folha.eventos VALUES ('0031', 'Adicional de periculosidade', 'PROVENTO', 0.0500)
    INTO folha.eventos VALUES ('0040', 'Comissões', 'PROVENTO', 0.0700)
    INTO folha.eventos VALUES ('0050', 'Gratificação de função', 'PROVENTO', 0.0900)
    INTO folha.eventos VALUES ('0060', 'Descanso semanal remunerado', 'PROVENTO', 0.0200)
    INTO folha.eventos VALUES ('0070', 'Prêmio por desempenho', 'PROVENTO', 0.0500)
    INTO folha.eventos VALUES ('0080', 'Ajuda de custo', 'PROVENTO', 0.0300)
    INTO folha.eventos VALUES ('0090', 'Auxílio-creche', 'PROVENTO', 0.0250)
    INTO folha.eventos VALUES ('0100', 'Salário-família', 'PROVENTO', 0.0100)
    INTO folha.eventos VALUES ('0110', 'Anuênio', 'PROVENTO', 0.0200)
    INTO folha.eventos VALUES ('0500', 'INSS', 'DESCONTO', 0.0900)
    INTO folha.eventos VALUES ('0510', 'IRRF', 'DESCONTO', 0.0750)
    INTO folha.eventos VALUES ('0520', 'Vale-transporte', 'DESCONTO', 0.0600)
    INTO folha.eventos VALUES ('0530', 'Vale-refeição (coparticipação)', 'DESCONTO', 0.0200)
    INTO folha.eventos VALUES ('0540', 'Plano de saúde', 'DESCONTO', 0.0350)
    INTO folha.eventos VALUES ('0541', 'Plano odontológico', 'DESCONTO', 0.0080)
    INTO folha.eventos VALUES ('0550', 'Seguro de vida', 'DESCONTO', 0.0050)
    INTO folha.eventos VALUES ('0560', 'Contribuição sindical', 'DESCONTO', 0.0100)
    INTO folha.eventos VALUES ('0570', 'Pensão alimentícia', 'DESCONTO', 0.0400)
    INTO folha.eventos VALUES ('0580', 'Empréstimo consignado', 'DESCONTO', 0.0500)
    INTO folha.eventos VALUES ('0590', 'Faltas e atrasos', 'DESCONTO', 0.0150)
    INTO folha.eventos VALUES ('0600', 'Adiantamento salarial', 'DESCONTO', 0.4000)
    INTO folha.eventos VALUES ('0610', 'Farmácia (convênio)', 'DESCONTO', 0.0100)
    INTO folha.eventos VALUES ('0620', 'Previdência privada', 'DESCONTO', 0.0300)
SELECT * FROM dual;

CREATE TABLE folha.lancamentos (
    id          NUMBER(19)   GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id NUMBER(10)   NOT NULL REFERENCES hr.employees (id),
    competencia DATE         NOT NULL,
    evento      VARCHAR2(6)  NOT NULL REFERENCES folha.eventos (codigo),
    referencia  NUMBER(8,2),
    valor       NUMBER(12,2) NOT NULL
);
COMMENT ON TABLE  folha.lancamentos             IS 'Lançamentos da folha de pagamento';
COMMENT ON COLUMN folha.lancamentos.employee_id IS 'Colaborador';
COMMENT ON COLUMN folha.lancamentos.competencia IS 'Competência (mês da folha)';
COMMENT ON COLUMN folha.lancamentos.evento      IS 'Evento (verba)';
COMMENT ON COLUMN folha.lancamentos.referencia  IS 'Referência (horas, dias ou %)';
COMMENT ON COLUMN folha.lancamentos.valor       IS 'Valor';

EXEC DBMS_RANDOM.SEED(42);
INSERT /*+ APPEND */ INTO folha.lancamentos (employee_id, competencia, evento, referencia, valor)
SELECT e.id,
       c.competencia,
       ev.codigo,
       CASE WHEN ev.codigo IN ('0010', '0011', '0020') THEN ROUND(DBMS_RANDOM.VALUE(0, 30), 2) END,
       ROUND(e.salary * ev.fator * DBMS_RANDOM.VALUE(0.85, 1.15), 2)
FROM hr.employees e
CROSS JOIN (
    SELECT ADD_MONTHS(DATE '2016-10-01', LEVEL - 1) AS competencia
    FROM dual CONNECT BY LEVEL <= 120
) c
CROSS JOIN folha.eventos ev;
COMMIT;

CREATE INDEX folha.ix_lancamentos_employee ON folha.lancamentos (employee_id);
EXEC DBMS_STATS.GATHER_SCHEMA_STATS('FOLHA');

GRANT SELECT ON folha.eventos TO relatai_reader;
GRANT SELECT ON folha.lancamentos TO relatai_reader;

SELECT COUNT(*) AS lancamentos FROM folha.lancamentos;
EXIT
