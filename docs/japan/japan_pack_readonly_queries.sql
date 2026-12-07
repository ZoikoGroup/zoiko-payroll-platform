-- Japan pack: READ-ONLY inspection queries for pgAdmin (SELECT only; nothing here changes data).
-- Table and column names are the real ones from backend/app/modules/payroll/models.py
-- (payroll_jurisdiction_packs, payroll_tax_slabs, payroll_contribution_rates); tests/test_japan_pack_queries.py runs every statement.
-- Pack rows have organization_id IS NULL (platform data). A Japan payroll reads the pack whose status is 'Active' and whose dates cover the pay date.

-- 1. The Japan pack(s): status, version and the dates it covers
SELECT id, pack_id, jurisdiction_country, version, status, tax_year, effective_from, effective_to, approved_by_id, updated_at
FROM payroll_jurisdiction_packs
WHERE UPPER(jurisdiction_country) IN ('JP', 'JAPAN')
ORDER BY effective_from DESC, id DESC;

-- 2. Authority tables: how many rows each rule type has in each Japan pack, and the date span they cover. 0 rows = the table is still EMPTY.
SELECT p.pack_id, p.status AS pack_status, t.rule_type AS expected_rule_type,
       COUNT(s.id) AS rows_present, MIN(s.effective_from) AS first_effective_from, MAX(s.effective_to) AS last_effective_to
FROM payroll_jurisdiction_packs p
CROSS JOIN (
  SELECT 'JP_WHT_MONTHLY' AS rule_type UNION ALL SELECT 'JP_WHT_CMP_EID' UNION ALL SELECT 'JP_WHT_CMP_RATE'
  UNION ALL SELECT 'JP_WHT_BONUS' UNION ALL SELECT 'JP_YEA_EID' UNION ALL SELECT 'JP_YEA_BASIC' UNION ALL SELECT 'JP_YEA_SPOUSE'
  UNION ALL SELECT 'JP_YEA_DEPENDANT' UNION ALL SELECT 'JP_YEA_LIFE_INS' UNION ALL SELECT 'JP_YEA_RATE'
  UNION ALL SELECT 'JP_SMR_GRADE' UNION ALL SELECT 'JP_HEALTH_RATE' UNION ALL SELECT 'JP_MIN_WAGE' UNION ALL SELECT 'JP_HOLIDAY'
) t
LEFT JOIN payroll_tax_slabs s ON s.jurisdiction_pack_id = p.id AND s.rule_type = t.rule_type
WHERE UPPER(p.jurisdiction_country) IN ('JP', 'JAPAN')
GROUP BY p.pack_id, p.status, t.rule_type
ORDER BY p.pack_id, t.rule_type;

-- 3. Earning classification: how many rows are still REVIEW (the pack must set each to its signed treatment)
SELECT p.pack_id, p.status AS pack_status, UPPER(COALESCE(s.assessment_basis, 'NULL')) AS treatment, COUNT(*) AS rows_present
FROM payroll_tax_slabs s
JOIN payroll_jurisdiction_packs p ON p.id = s.jurisdiction_pack_id
WHERE UPPER(p.jurisdiction_country) IN ('JP', 'JAPAN') AND s.rule_type = 'JP_EARNING_CLASS'
GROUP BY p.pack_id, p.status, UPPER(COALESCE(s.assessment_basis, 'NULL'))
ORDER BY p.pack_id, treatment;

-- 4. Scalar / rate rows (jp_* keys): value present or not, with dates
SELECT p.pack_id, p.status AS pack_status, r.component_key, r.label, r.employee_rate_pct, r.employer_rate_pct, r.flat_amount, r.text_value,
       r.effective_from, r.effective_to
FROM payroll_contribution_rates r
JOIN payroll_jurisdiction_packs p ON p.id = r.jurisdiction_pack_id
WHERE UPPER(p.jurisdiction_country) IN ('JP', 'JAPAN')
ORDER BY p.pack_id, r.component_key, r.effective_from;

-- 5. Rows that stop before 2027 and have no successor starting 2027-01-01 or later (candidates for the 2027 tables due before 1 Jan 2027)
SELECT p.pack_id, s.rule_type, MAX(s.effective_to) AS last_effective_to
FROM payroll_tax_slabs s
JOIN payroll_jurisdiction_packs p ON p.id = s.jurisdiction_pack_id
WHERE UPPER(p.jurisdiction_country) IN ('JP', 'JAPAN') AND s.rule_type LIKE 'JP\_%' ESCAPE '\'
GROUP BY p.pack_id, s.rule_type
HAVING MAX(COALESCE(s.effective_to, CAST('2999-12-31' AS DATE))) < CAST('2027-01-01' AS DATE)
ORDER BY p.pack_id, s.rule_type;
