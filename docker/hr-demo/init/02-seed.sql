-- Dados sintéticos e determinísticos (mesmo resultado a cada inicialização).
-- Nomes são combinações aleatórias de nomes comuns; CPFs e CNPJs têm dígitos verificadores
-- propositalmente INVÁLIDOS, para nunca coincidirem com documentos reais.

-- Pseudoaleatório determinístico em [0, 1).
CREATE FUNCTION pg_temp.rnd(seed integer, salt text) RETURNS double precision
LANGUAGE sql IMMUTABLE AS $$
    SELECT ('x' || substr(md5(salt || ':' || seed), 1, 8))::bit(32)::bigint / 4294967296.0
$$;

-- Dígitos verificadores de CPF deliberadamente errados.
CREATE FUNCTION pg_temp.fake_cpf(base9 text) RETURNS text
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    s int := 0; d1 int; d2 int;
BEGIN
    FOR k IN 1..9 LOOP s := s + substr(base9, k, 1)::int * (11 - k); END LOOP;
    d1 := CASE WHEN s % 11 < 2 THEN 0 ELSE 11 - s % 11 END;
    s := 0;
    FOR k IN 1..9 LOOP s := s + substr(base9, k, 1)::int * (12 - k); END LOOP;
    s := s + d1 * 2;
    d2 := CASE WHEN s % 11 < 2 THEN 0 ELSE 11 - s % 11 END;
    RETURN base9 || ((d1 + 1) % 10)::text || d2::text;
END $$;

INSERT INTO hr.companies (cnpj, legal_name, trade_name, city, state) VALUES
    ('11222333000100', 'Aurora Serviços Integrados Ltda.',     'Aurora Serviços',  'Curitiba', 'PR'),
    ('44555666000100', 'Boreal Logística e Transportes S.A.', 'Boreal Logística', 'Campinas', 'SP');

CREATE TEMP TABLE dept_seed (area varchar(10), name varchar(100), weight int);
INSERT INTO dept_seed VALUES
    ('DIR', 'Diretoria',                 1),
    ('RH',  'Recursos Humanos',          6),
    ('TI',  'Tecnologia da Informação', 11),
    ('FIN', 'Financeiro',                7),
    ('COM', 'Comercial',                14),
    ('OPE', 'Operações',                20),
    ('LOG', 'Logística',                18),
    ('JUR', 'Jurídico',                  3),
    ('MKT', 'Marketing',                 4),
    ('ATD', 'Atendimento ao Cliente',   13);

-- Aurora não tem Logística; Boreal não tem Jurídico, Marketing nem Atendimento.
INSERT INTO hr.departments (company_id, code, name, area, cost_center)
SELECT c.id, c.prefix || '-' || d.area, d.name, d.area,
       'CC' || c.id || lpad((row_number() OVER (PARTITION BY c.id ORDER BY d.area))::text, 3, '0')
FROM (SELECT id, CASE id WHEN 1 THEN 'AUR' ELSE 'BOR' END AS prefix FROM hr.companies) c
JOIN dept_seed d
  ON (c.id = 1 AND d.area <> 'LOG')
  OR (c.id = 2 AND d.area NOT IN ('JUR', 'MKT', 'ATD'))
ORDER BY c.id, d.area;

CREATE TEMP TABLE pos_seed (code varchar(10), title varchar(100), area varchar(10), base_salary numeric(12,2), weight int);
INSERT INTO pos_seed VALUES
    ('DI01', 'Diretor(a)',                     'DIR', 28000.00, 1),
    ('RH01', 'Assistente de RH',               'RH',   3200.00, 5),
    ('RH02', 'Analista de RH',                 'RH',   5200.00, 4),
    ('RH03', 'Coordenador(a) de RH',           'RH',   9800.00, 1),
    ('TI01', 'Técnico(a) de Suporte',          'TI',   3600.00, 4),
    ('TI02', 'Desenvolvedor(a)',               'TI',   8200.00, 5),
    ('TI03', 'Analista de Sistemas',           'TI',   7400.00, 3),
    ('TI04', 'Coordenador(a) de TI',           'TI',  14500.00, 1),
    ('FI01', 'Assistente Financeiro',          'FIN',  3100.00, 4),
    ('FI02', 'Analista Financeiro',            'FIN',  6100.00, 3),
    ('FI03', 'Contador(a)',                    'FIN',  8300.00, 1),
    ('CO01', 'Vendedor(a)',                    'COM',  3400.00, 8),
    ('CO02', 'Executivo(a) de Contas',         'COM',  7600.00, 3),
    ('CO03', 'Gerente Comercial',              'COM', 15800.00, 1),
    ('OP01', 'Operador(a) de Produção',        'OPE',  2600.00, 12),
    ('OP02', 'Supervisor(a) de Operações',     'OPE',  6900.00, 1),
    ('LG01', 'Auxiliar de Logística',          'LOG',  2500.00, 8),
    ('LG02', 'Motorista',                      'LOG',  3300.00, 6),
    ('LG03', 'Analista de Logística',          'LOG',  5600.00, 2),
    ('JU01', 'Assistente Jurídico',            'JUR',  3500.00, 2),
    ('JU02', 'Advogado(a)',                    'JUR',  9400.00, 2),
    ('MK01', 'Analista de Marketing',          'MKT',  5800.00, 3),
    ('MK02', 'Designer',                       'MKT',  5100.00, 2),
    ('AT01', 'Atendente',                      'ATD',  2400.00, 10),
    ('AT02', 'Supervisor(a) de Atendimento',   'ATD',  5200.00, 1);

INSERT INTO hr.positions (code, title, area, base_salary)
SELECT code, title, area, base_salary FROM pos_seed ORDER BY code;

WITH
names AS (
    SELECT
        ARRAY['Ana','Maria','Juliana','Fernanda','Patrícia','Aline','Camila','Beatriz','Larissa','Gabriela',
              'Letícia','Mariana','Renata','Vanessa','Carolina','Isabela','Luana','Tatiane','Priscila','Daniela',
              'Bruna','Amanda','Natália','Sofia','Helena','Clara','Débora','Simone','Raquel','Elaine'] AS female,
        ARRAY['João','Pedro','Lucas','Gabriel','Rafael','Mateus','Gustavo','Felipe','Bruno','Thiago',
              'Rodrigo','André','Diego','Marcelo','Eduardo','Leonardo','Vinícius','Caio','Daniel','Ricardo',
              'Fábio','Paulo','Carlos','Henrique','Samuel','Otávio','Renato','Sérgio','Márcio','Igor'] AS male,
        ARRAY['Silva','Santos','Oliveira','Souza','Rodrigues','Ferreira','Alves','Pereira','Lima','Gomes',
              'Costa','Ribeiro','Martins','Carvalho','Almeida','Lopes','Soares','Fernandes','Vieira','Barbosa',
              'Rocha','Dias','Nascimento','Andrade','Moreira','Nunes','Marques','Machado','Mendes','Freitas',
              'Cardoso','Ramos','Gonçalves','Santana','Teixeira','Moura','Castro','Araújo','Pinto','Campos'] AS last
),
dept_w AS (
    SELECT d.id, d.company_id, d.area,
           sum(s.weight) OVER w - s.weight AS lo,
           sum(s.weight) OVER w            AS hi,
           sum(s.weight) OVER (PARTITION BY d.company_id) AS total
    FROM hr.departments d JOIN dept_seed s USING (area)
    WINDOW w AS (PARTITION BY d.company_id ORDER BY d.id)
),
pos_w AS (
    SELECT p.id, p.area, p.base_salary,
           sum(s.weight) OVER w - s.weight AS lo,
           sum(s.weight) OVER w            AS hi,
           sum(s.weight) OVER (PARTITION BY p.area) AS total
    FROM hr.positions p JOIN pos_seed s USING (code)
    WINDOW w AS (PARTITION BY p.area ORDER BY p.id)
),
base AS (
    SELECT i,
           CASE WHEN i <= 380 THEN 1 ELSE 2 END AS company_id,
           CASE WHEN pg_temp.rnd(i, 'gender') < 0.52 THEN 'F' ELSE 'M' END AS gender,
           date '1966-01-01' + floor(pg_temp.rnd(i, 'birth') * (date '2005-12-31' - date '1966-01-01'))::int AS birth_date,
           pg_temp.rnd(i, 'dept')   AS r_dept,
           pg_temp.rnd(i, 'pos')    AS r_pos,
           pg_temp.rnd(i, 'status') AS r_status
    FROM generate_series(1, 600) AS i
),
people AS (
    SELECT b.*,
           CASE b.gender
               WHEN 'F' THEN n.female[1 + floor(pg_temp.rnd(i, 'first') * 30)::int]
               ELSE          n.male  [1 + floor(pg_temp.rnd(i, 'first') * 30)::int]
           END AS first_name,
           n.last[1 + floor(pg_temp.rnd(i, 'last1') * 40)::int] AS last1,
           n.last[1 + floor(pg_temp.rnd(i, 'last2') * 40)::int] AS last2,
           greatest(b.birth_date + interval '18 years', date '2006-01-02')::date AS earliest_admission
    FROM base b CROSS JOIN names n
),
dated AS (
    SELECT p.*,
           p.earliest_admission
             + floor(pg_temp.rnd(i, 'admission') * (date '2026-08-31' - p.earliest_admission))::int AS admission_date
    FROM people p
),
final AS (
    SELECT d.*,
           dw.id AS department_id,
           pw.id AS position_id,
           pw.base_salary,
           CASE WHEN d.r_status < 0.14 THEN 'TERMINATED'
                WHEN d.r_status < 0.19 THEN 'ON_LEAVE'
                ELSE 'ACTIVE' END AS status
    FROM dated d
    JOIN dept_w dw ON dw.company_id = d.company_id
                  AND d.r_dept * dw.total >= dw.lo AND d.r_dept * dw.total < dw.hi
    JOIN pos_w pw  ON pw.area = dw.area
                  AND d.r_pos * pw.total >= pw.lo AND d.r_pos * pw.total < pw.hi
)
INSERT INTO hr.employees (
    company_id, registration_number, full_name, cpf, birth_date, gender, email,
    department_id, position_id, admission_date, termination_date, status, salary
)
SELECT
    f.company_id,
    1000 + row_number() OVER (PARTITION BY f.company_id ORDER BY f.admission_date, f.i),
    f.first_name || ' ' || f.last1 || ' ' || f.last2,
    pg_temp.fake_cpf((100000000 + f.i * 1234567)::text),
    f.birth_date,
    f.gender,
    lower(translate(f.first_name || '.' || f.last1, 'áàâãéêíóôõúüçÁÉÍÓÚÇ', 'aaaaeeiooouucAEIOUC'))
        || f.i || CASE f.company_id WHEN 1 THEN '@aurora-servicos.example' ELSE '@boreal-logistica.example' END,
    f.department_id,
    f.position_id,
    f.admission_date,
    CASE WHEN f.status = 'TERMINATED'
         THEN f.admission_date + floor(pg_temp.rnd(f.i, 'termination') * (date '2026-09-15' - f.admission_date))::int
    END,
    f.status,
    round(
        f.base_salary
        * (0.88 + pg_temp.rnd(f.i, 'salary') * 0.35)::numeric
        * (1 + least(extract(year FROM age(date '2026-09-01', f.admission_date)), 20) * 0.012),
        2)
FROM final f
ORDER BY f.i;

-- Cargo de liderança de cada área = o de maior salário base.
CREATE TEMP TABLE lead_positions AS
SELECT DISTINCT ON (area) id, area, base_salary FROM hr.positions ORDER BY area, base_salary DESC;

-- Garante um líder ativo por departamento, promovendo o colaborador ativo mais antigo.
WITH missing AS (
    SELECT d.id AS department_id, lp.id AS lead_position_id, lp.base_salary
    FROM hr.departments d
    JOIN lead_positions lp ON lp.area = d.area
    WHERE NOT EXISTS (
        SELECT 1 FROM hr.employees e
        WHERE e.department_id = d.id AND e.status = 'ACTIVE' AND e.position_id = lp.id
    )
),
promoted AS (
    SELECT DISTINCT ON (e.department_id) e.id, m.lead_position_id, m.base_salary
    FROM hr.employees e JOIN missing m ON m.department_id = e.department_id
    WHERE e.status = 'ACTIVE'
    ORDER BY e.department_id, e.admission_date, e.id
)
UPDATE hr.employees e
SET position_id = p.lead_position_id,
    salary = greatest(e.salary, round(p.base_salary * 1.05, 2))
FROM promoted p
WHERE e.id = p.id;

-- Gestor imediato: líder do departamento; líderes respondem ao diretor mais antigo da empresa.
CREATE TEMP TABLE leaders AS
SELECT DISTINCT ON (e.department_id) e.department_id, e.company_id, e.id, d.area
FROM hr.employees e
JOIN hr.departments d ON d.id = e.department_id
JOIN lead_positions lp ON lp.id = e.position_id
WHERE e.status = 'ACTIVE'
ORDER BY e.department_id, e.admission_date, e.id;

UPDATE hr.employees e
SET manager_id = l.id
FROM leaders l
WHERE e.department_id = l.department_id AND e.id <> l.id;

UPDATE hr.employees e
SET manager_id = dir.id
FROM leaders l
JOIN leaders dir ON dir.company_id = l.company_id AND dir.area = 'DIR'
WHERE e.id = l.id AND l.area <> 'DIR';

ANALYZE hr.companies, hr.departments, hr.positions, hr.employees;
