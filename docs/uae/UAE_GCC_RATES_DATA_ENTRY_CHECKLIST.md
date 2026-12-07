# UAE: GCC home-country contribution rates, Super Admin data-entry checklist

**Do not guess these values and do not seed them from code.** ZP-AE-ENG-001 §8 gives no GCC rates (decision D9). A Super Admin enters
each row from the official source of the home country's social-insurance authority, with the source recorded.

## Finding: only DATA is missing, the code path works

`engine/jurisdictions/uae/pension.py` (`calculate`): for a `GCC_NATIONAL` employee it looks up `ae_gcc_<cc>` in the active UAE pack. If
the row is absent it blocks with `AE_GCC_RATES_NOT_CONFIGURED:<CC>` and the message names the country and where to fix it
("add 'ae_gcc_sa' in Super Admin -> Compliance -> United Arab Emirates -> Contribution Rates"). When the row exists the code computes
`employee = round2(salary_used x employee_rate)` and `employer = round2(salary_used x employer_rate)`. There is no government-support
row for GCC. The same message appears in the readiness panel (`readiness.py`, requirement `ae.employee.gcc_pack_row`, who: Zoiko Super Admin)
and in the blocked-employee message, both naming the specific country.

## Rows to enter (Super Admin -> Compliance -> United Arab Emirates -> Contribution Rates), one set per country

| Country | Component key | Required | Fields to fill |
|---|---|---|---|
| Saudi Arabia (SA) | `ae_gcc_sa` | yes | employee rate %, employer rate %, effective from |
| Saudi Arabia (SA) | `ae_gcc_sa_salary_max` | optional | flat amount (maximum contribution salary, AED), effective from |
| Kuwait (KW) | `ae_gcc_kw` / `ae_gcc_kw_salary_max` | yes / optional | same |
| Oman (OM) | `ae_gcc_om` / `ae_gcc_om_salary_max` | yes / optional | same |
| Bahrain (BH) | `ae_gcc_bh` / `ae_gcc_bh_salary_max` | yes / optional | same |
| Qatar (QA) | `ae_gcc_qa` / `ae_gcc_qa_salary_max` | yes / optional | same |

Field notes:

- **Employee vs employer split:** the row carries both `employee_rate_pct` and `employer_rate_pct`. The employee share is deducted from the
  employee; the employer share is an employer cost shown separately. Both are required (a missing side blocks with `AE_RATE_MISSING`).
- **Percent format:** the engine reads the stored value as a fraction (0.0975 = 9.75%), the same as the GPSSA rows (`ae_gpssa_law57` = 0.11).
- **`_salary_max`:** optional flat amount in AED; if absent the whole pension contribution salary is used (no cap).
- **Effective dates:** each row is effective-dated; a payroll date before `effective_from` sees no rule. Enter the date the home authority's
  rate took effect and add a new row for each later change. Do not overwrite history.
- **Currency:** the contribution salary is in AED (it is the employee's `pension_contribution_salary`); the home authority's own salary
  ceiling in another currency must be converted by whoever enters the row, with the conversion date recorded in the source note.
- The employee also needs: nationality category `GCC_NATIONAL`, `gcc_country` (SA/KW/OM/BH/QA) and `pension_contribution_salary`.

## Sources to use (official only), and what to record per row

- SA: GOSI (General Organization for Social Insurance) rates for GCC nationals working abroad (extension of coverage).
- KW: PIFSS; OM: Social Protection Fund; BH: SIO; QA: General Retirement and Social Insurance Authority.
- Record per row: authority name, document title and date, URL or file reference, who entered it, who checked it (maker-checker).

## Verified behaviour

- The blocked-employee error and the readiness item both name the specific country (`'SA'`, key `ae_gcc_sa`).
- The readiness fix is typed as a spec gap owned by "Zoiko Super Admin"; it shows the location in text. It has no clickable deep link to the
  Contribution Rates screen today (follow-up if wanted).
