-- detail
SELECT t0.registration_number AS c0, t0.full_name AS c1, t1.name AS c2, t2.title AS c3, t3.full_name AS c4, t0.admission_date AS c5, t0.salary AS c6, CAST(CASE WHEN (CURRENT_DATE >= t0.admission_date) THEN (EXTRACT(year FROM CURRENT_DATE) - EXTRACT(year FROM t0.admission_date)) - CASE WHEN (EXTRACT(month FROM CURRENT_DATE) < EXTRACT(month FROM t0.admission_date) OR EXTRACT(month FROM CURRENT_DATE) = EXTRACT(month FROM t0.admission_date) AND EXTRACT(day FROM CURRENT_DATE) < EXTRACT(day FROM t0.admission_date)) THEN 1 ELSE 0 END ELSE (EXTRACT(year FROM CURRENT_DATE) - EXTRACT(year FROM t0.admission_date)) + CASE WHEN (EXTRACT(month FROM CURRENT_DATE) > EXTRACT(month FROM t0.admission_date) OR EXTRACT(month FROM CURRENT_DATE) = EXTRACT(month FROM t0.admission_date) AND EXTRACT(day FROM CURRENT_DATE) > EXTRACT(day FROM t0.admission_date)) THEN 1 ELSE 0 END END AS INTEGER) AS c7 
FROM hr.employees AS t0 LEFT OUTER JOIN hr.departments AS t1 ON t0.department_id = t1.id LEFT OUTER JOIN hr.positions AS t2 ON t0.position_id = t2.id LEFT OUTER JOIN hr.employees AS t3 ON t0.manager_id = t3.id 
WHERE t0.status = %(param_1)s::VARCHAR AND t0.admission_date >= %(p_admitidos_desde)s::DATE ORDER BY CASE WHEN (t1.name IS NULL) THEN 1 ELSE 0 END ASC, t1.name COLLATE "und-x-icu" ASC, CASE WHEN (t0.full_name IS NULL) THEN 1 ELSE 0 END ASC, t0.full_name COLLATE "und-x-icu" ASC, t0.id ASC 
 LIMIT %(param_2)s::INTEGER
-- params: [('param_1', 'ACTIVE'), ('p_admitidos_desde', None), ('param_2', 50001)]

-- group_totals_1
SELECT d.g0 AS g0, count(*) AS a0, sum(d.v0) AS a1 
FROM (SELECT t1.name AS g0, t0.salary AS v0 
FROM hr.employees AS t0 LEFT OUTER JOIN hr.departments AS t1 ON t0.department_id = t1.id LEFT OUTER JOIN hr.positions AS t2 ON t0.position_id = t2.id LEFT OUTER JOIN hr.employees AS t3 ON t0.manager_id = t3.id 
WHERE t0.status = %(param_1)s::VARCHAR AND t0.admission_date >= %(p_admitidos_desde)s::DATE) AS d GROUP BY d.g0
-- params: [('param_1', 'ACTIVE'), ('p_admitidos_desde', None)]

-- report_totals
SELECT count(*) AS n, count(*) AS a0, sum(d.v0) AS a1 
FROM (SELECT t0.salary AS v0 
FROM hr.employees AS t0 LEFT OUTER JOIN hr.departments AS t1 ON t0.department_id = t1.id LEFT OUTER JOIN hr.positions AS t2 ON t0.position_id = t2.id LEFT OUTER JOIN hr.employees AS t3 ON t0.manager_id = t3.id 
WHERE t0.status = %(param_1)s::VARCHAR AND t0.admission_date >= %(p_admitidos_desde)s::DATE) AS d
-- params: [('param_1', 'ACTIVE'), ('p_admitidos_desde', None)]
