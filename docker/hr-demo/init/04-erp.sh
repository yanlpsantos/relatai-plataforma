#!/bin/sh
# Um segundo banco FICTÍCIO, no estilo de um ERP: nomes técnicos, chaves compostas, nenhuma
# ligação declarada e a logo de cada empresa guardada numa tabela. Serve para “Estudar o banco com
# a IA” e para a busca das logos.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'EOSQL'
CREATE DATABASE erp_demo;
REVOKE ALL ON DATABASE erp_demo FROM PUBLIC;
GRANT CONNECT ON DATABASE erp_demo TO relatai_reader;

\connect erp_demo
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA erp;

CREATE TABLE erp.cad_emp (
    cd_emp  integer PRIMARY KEY,
    nm_raz  varchar(80) NOT NULL,
    nm_fan  varchar(40) NOT NULL,
    ds_cid  varchar(40) NOT NULL
);

CREATE TABLE erp.cad_logo (
    cd_emp   integer PRIMARY KEY,
    im_logo  bytea NOT NULL
);

CREATE TABLE erp.cad_crg (
    cd_crg  varchar(8) PRIMARY KEY,
    ds_crg  varchar(60) NOT NULL
);

-- O colaborador é identificado por empresa + matrícula.
CREATE TABLE erp.cad_pes (
    cd_emp  integer NOT NULL,
    nr_mat  integer NOT NULL,
    nm_pes  varchar(80) NOT NULL,
    dt_adm  date NOT NULL,
    cd_crg  varchar(8) NOT NULL,
    vl_sal  numeric(12,2) NOT NULL,
    PRIMARY KEY (cd_emp, nr_mat)
);

CREATE TABLE erp.ben_tip (
    cd_ben  varchar(8) PRIMARY KEY,
    ds_ben  varchar(60) NOT NULL,
    vl_pad  numeric(12,2) NOT NULL
);

CREATE TABLE erp.ben_pes (
    cd_emp  integer NOT NULL,
    nr_mat  integer NOT NULL,
    cd_ben  varchar(8) NOT NULL,
    dt_ini  date NOT NULL,
    dt_fim  date,
    vl_ben  numeric(12,2) NOT NULL,
    PRIMARY KEY (cd_emp, nr_mat, cd_ben, dt_ini)
);

CREATE TABLE erp.trn_cur (
    cd_cur  integer PRIMARY KEY,
    ds_cur  varchar(60) NOT NULL,
    qt_hor  integer NOT NULL
);

CREATE TABLE erp.trn_pes (
    cd_emp  integer NOT NULL,
    nr_mat  integer NOT NULL,
    cd_cur  integer NOT NULL,
    dt_cur  date NOT NULL,
    PRIMARY KEY (cd_emp, nr_mat, cd_cur)
);

INSERT INTO erp.cad_emp VALUES
    (1, 'Aurora Serviços Ltda', 'Aurora', 'Curitiba'),
    (2, 'Boreal Logística e Transportes S.A.', 'Boreal', 'Campinas');

-- Dois BMP de 2 × 2 pontos (azul e verde): ERPs antigos guardam a logo nesse formato.
INSERT INTO erp.cad_logo
SELECT cd_emp, decode(
    '424d460000000000000036000000280000000200000002000000010018000000000010000000'
    || '00000000000000000000000000000000' || repeat(cor, 2) || '0000' || repeat(cor, 2) || '0000',
    'hex')
FROM (VALUES (1, 'a85e0b'), (2, '4a8014')) AS logo (cd_emp, cor);

INSERT INTO erp.cad_crg VALUES
    ('ANL', 'Analista de RH'), ('MOT', 'Motorista'), ('GER', 'Gerente');

INSERT INTO erp.cad_pes
SELECT 1 + n % 2, 100 + n, 'Pessoa Fictícia ' || n, date '2020-01-01' + n * 37,
       (ARRAY['ANL', 'MOT', 'GER'])[1 + n % 3], 3000 + n * 150
FROM generate_series(1, 30) AS n;

INSERT INTO erp.ben_tip VALUES ('VR', 'Vale-refeição', 880), ('PS', 'Plano de saúde', 420);

INSERT INTO erp.ben_pes
SELECT cd_emp, nr_mat, cd_ben, dt_adm, NULL, vl_pad
FROM erp.cad_pes CROSS JOIN erp.ben_tip;

INSERT INTO erp.trn_cur VALUES (1, 'Integração', 8), (2, 'Segurança do trabalho', 16);

INSERT INTO erp.trn_pes
SELECT cd_emp, nr_mat, cd_cur, dt_adm + 10
FROM erp.cad_pes CROSS JOIN erp.trn_cur;

GRANT USAGE ON SCHEMA erp TO relatai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA erp TO relatai_reader;
EOSQL
