# Japan (ZP-JP-ENG-001): what the engine needs from the pack

**Do not seed or guess any of this.** Every value comes from the authority document named in the evidence register
(`engine/countries/japan_content.py`, `SOURCE_REFERENCES` S1-S17), entered by Zoiko compliance (Super Admin > Compliance > Japan) and approved
by a second Super Admin. This is what the readiness card "Waiting on Zoiko compliance" is waiting for. Rows are platform data
(`organization_id` empty) inside a Japan pack whose status must be **Active** and whose dates cover the pay date.

Read-only queries to see the current state in pgAdmin: [japan_pack_readonly_queries.sql](japan_pack_readonly_queries.sql)
(tested against the real models in `tests/test_japan_pack_queries.py`).

## 1. Authority tables ("Japan NTA / insurer authority tables"): `JP_EMPTY_TABLES`

All of these are **empty by design** until a signed source is archived; a calculation that needs one BLOCKS. Rows live in `payroll_tax_slabs`
with the `rule_type` below, linked by `jurisdiction_pack_id`.

| Table key | `rule_type` | Source | Gate | Columns the engine reads |
|---|---|---|---|---|
| wht_monthly_table | `JP_WHT_MONTHLY` | S1 NTA monthly withholding table | G1 | `tax_column` (PRIMARY / SECONDARY), `tax_table_number` (dependants), `min_amount` / `max_amount` (pay band), `flat_amount` (tax), `effective_from/to` |
| wht_computer_method | `JP_WHT_CMP_EID`, `JP_WHT_CMP_RATE` | S1 NTA computer-calculation method (PRIMARY column) | G1 | `min_amount` / `max_amount`, `rate_pct`, `flat_amount`, `formula_expression` |
| wht_bonus_rate_table | `JP_WHT_BONUS` | S1 NTA bonus rate table | G1 | `tax_column`, `tax_table_number` (dependants, PRIMARY only), prior-month band, `rate_pct` |
| year_end_adjustment | `JP_YEA_EID`, `JP_YEA_BASIC`, `JP_YEA_SPOUSE`, `JP_YEA_DEPENDANT`, `JP_YEA_LIFE_INS`, `JP_YEA_RATE` | S3 NTA year-end adjustment guide | G1 | `min_amount` / `max_amount`, `flat_amount`, `rate_pct`, `formula_expression`, `filing_status` |
| smr_grades_health | `JP_SMR_GRADE` | S7 JPS standard monthly remuneration grades | G3 | `tax_regime`, `tax_table_number` (grade), `min_amount` / `max_amount`, `flat_amount` |
| smr_grades_pension | `JP_SMR_GRADE` | S7 | G3 | same, pension grades |
| kyokai_health_rates | `JP_HEALTH_RATE` | S10 Kyokai Kenpo prefectural health rates | G3 | `jurisdiction_state` (JIS 01-47), `tax_regime` (KYOKAI_KENPO / HEALTH_INSURANCE_SOCIETY), `rate_pct` |
| minimum_wage | `JP_MIN_WAGE` | S15 prefectural minimum wage | G4 | `jurisdiction_state` (JIS 01-47), `flat_amount` (hourly), `effective_from/to` (an announced future rate is never used before its date) |
| public_holidays | `JP_HOLIDAY` | S14 statutory holidays | G4 | one dated row per holiday (`effective_from`) |
| workers_comp_rates | (none yet) | no evidence entry yet | G4 | separately sourced and certified |

## 2. Earning classification ("set beyond REVIEW"): `rule_type = JP_EARNING_CLASS`

30 classification rows (`JP_EARNING_CLASSES`: obligation x earning component). **25 are REVIEW** until a signed treatment is entered in
`assessment_basis`: WHT 4, SI 4, EI 5, OT_BASE 6, MIN_WAGE 6. Allowed treatments: `INCLUDED`, `EXCLUDED`, `BONUS_PATH`, `REVIEW`. The five rows
already decided by the specification (salary and bonus paths) do not need action. Components: SALARY, OVERTIME, ALLOWANCE,
COMMUTING_ALLOWANCE (needs the signed non-taxable limit), BONUS, OTHER_EARNINGS.

## 3. Scalar rows (`payroll_contribution_rates`, `component_key` starting `jp_`)

Keys the content file declares with **no value yet** (need a source value): `jp_wht_cmp_basic_deduction` (S1), `jp_wht_cmp_dependant_deduction` (S1),
`jp_wht_bonus_special_multiple` (S1), `jp_smr_min_payment_base_days` (S7), `jp_smr_adhoc_grade_gap` (S7), `jp_ei_agriculture_sake` (S13),
`jp_ei_construction` (S13), `jp_yea_income_limit` (S3), `jp_yea_earthquake_cap` (S3).
Keys still `PENDING_G1` (an owner/compliance decision, not a number to look up): `jp_wht_rounding`, `jp_holiday_substitute_rule`,
`jp_wht_due_non_business_day_rule`. A key that is empty or literally `PENDING_G1` blocks.

Fields: `employee_rate_pct` / `employer_rate_pct` (percent, 4 decimals), `flat_amount`, `text_value`, `effective_from`, `effective_to`.

## 4. Effective dates and the 2027 tables (due before 1 January 2027)

Each table has its own calendar; the row-level `effective_from` / `effective_to` carry it (a row with both empty follows the pack's window):

| Family | Calendar the engine assumes (`japan_content.py`) |
|---|---|
| National withholding (WHT monthly, computer method, bonus) | calendar year: the 2027 NTA tables apply to pay **paid in 2027** (`effective_from` 2027-01-01) |
| Year-end adjustment | tax year; 2027 pack needed for the adjustment done at the end of 2027 |
| Social-insurance SMR grades | September-August |
| Employment insurance rates | April-March |
| Resident tax | June-May |
| Kyokai health rates, minimum wage, holidays | per authority announcement; each with its own effective dates |

Before 1 Jan 2027 the 2027 pack (or 2027-dated rows inside the Active pack) must exist for: WHT monthly, computer-method parameters, bonus
rates, and any scalar row above whose value changes. Query 5 in the SQL file lists `JP_*` rule types whose latest row ends before 2027-01-01 with no
2027 successor. The published dates of the authorities' 2027 tables are not recorded in this repo; compliance must confirm them from the sources.

## 5. Also still needed on the organisation side (not pack data)

An approved employer registration and an approved worker tax profile per employee (Payroll > Compliances > Japan Compliance Centre). Those are
not "Waiting on Zoiko compliance".
