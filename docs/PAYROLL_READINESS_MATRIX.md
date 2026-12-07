# Payroll readiness matrix — FR, AE, MX, NZ, JP (+ all-country pass)

Status: **Part A (inventory) — 2026-12-04.** Read-only investigation; no statutory value was entered or invented. Findings come from reading the code and from
`backend/tests/test_payroll_readiness_typical_employee.py` (a typical employee built only through fields the current form/import collects).
Nothing here was checked against production; where production state matters it is marked **UNVERIFIED** and the read-only script below gives the command.

Categories: **EMP** employee fact · **ORG** org/employer setup · **PACK** pack value (Zoiko Super Admin, official source) · **GATE** pack status/approval/gate · **SPEC** spec gap (no rule exists; nothing to build until the spec gives one).

## 1. What a typical employee hits today (executed, local, bare org)

| Country | Employee fields collected today | Result of preview | Code / message (verbatim) |
|---|---|---|---|
| FR | NIR (IBAN, SIRET, NIF optional) | per-employee block | `ESTABLISHMENT_INCOMPLETE` — "SIRET-scoped employer facts missing/invalid for this period (FR-013): siret, at_mp_rate_pct, fnal_class, cfp_class" |
| AE | nationality category, Emirates ID, work pattern | whole run refused | "No statutory configuration found for 'active statutory pack' (AE) — configure it under Super Admin > Compliance" |
| MX | RFC, CURP, NSS (CLABE) | whole run refused | same, for `active statutory pack` (MX) |
| NZ | **none** (`countryFieldSpecs.js:708 NZ: []`) | whole run refused | "No statutory configuration found for 'tax slabs' (NZ)" |
| JP | **none** (`countryFieldSpecs.js:707 JP: []`) | whole run refused | same, for `tax slabs` (JP) |

After the pack exists, the next blocks are the ones in section 3 (FR PAS, AE GCC row / part-time EOS, MX profile, NZ empty tables, JP empty authority tables).

## 2. Summary table (country × item × category × where entered today × gap?)

| Country | Item | Cat | Where it can be entered TODAY | Gap? |
|---|---|---|---|---|
| FR | SIRET, AT/MP rate, FNAL class, CFP class, VM, commune | ORG | Payroll > Employer statutory > France (`FranceEstablishmentsSection.jsx`, `/payroll/.../france/establishments`, `establishment-rate-packs`; org admin / payroll admin) | **Discoverability only** — block gives no link |
| FR | Per-employee PAS rate (`payroll_fr_pas_rates`) | EMP/ORG (authority-issued) | **NOWHERE.** Only write route is Super Admin `POST /compliance/france/pas-rates`, registered RETIRED, denied before role/JIT (`route_overrides.py:158-161`, `policy.py:252-254`). `docs/FRANCE_PAS_DATA_RUNBOOK.md` §7 says JIT unblocks it — the code says otherwise | **YES — needs approved org-facing entry (see §6)** |
| FR | `FR_PAS_NEUTRAL` grid | PACK | Super Admin → France pack → grid panel (Draft → 2nd Super Admin approval) | Zoiko data (official source needed) |
| FR | Employer profile | ORG | Employer statutory > France | Does not block calculation; gates DSN/go-live only |
| FR | cadre, short_contract, apprentice, idcc_minimum, social_coverage, working hours | EMP | **NOWHERE** — engine falls back silently (Apec 0, IDCC check never fires, part-time tested vs full-time SMIC) | **YES — silent wrong-ish results** |
| FR | Alsace-Moselle (57/67/68) | SPEC | blocked, cannot enable | spec scope |
| AE | Nationality, Emirates ID, work pattern, pension scheme, contribution salary, EOS regime, savings enrolment date/wage, GCC country | EMP | Employee form + import (`countryFieldSpecs.js:603-648`) | Conditional-field hole: GCC national with blank scheme passes form, blocks in engine |
| AE | `eos_unpaid_absence_days`, `overtime_hours` | EMP | **NOWHERE** | YES |
| AE | `ae_gcc_<cc>` pack row (GCC nationals) | PACK | Super Admin compliance | Spec gives no rates → **SPEC GAP**; GCC always blocks |
| AE | Part-time expatriate end-of-service | SPEC | — | **SPEC GAP** (`AE_PART_TIME_EOS_NOT_SUPPORTED`); "Part-time" employment type triggers it too |
| AE | Emirati AED 6,000 minimum | PACK/EMP | rule is correct; employee salary must be corrected | none (correct block) |
| AE | DIFC/ADGM region | SPEC | selectable but always blocked | YES (remove/label) |
| AE | Pack rate unit | PACK | Super Admin rate form treats AE as percent; AE rows are fractions (0.05) | **YES — typing 5 would store 500 %** |
| MX | RFC, CURP, NSS, CLABE | EMP | Form + import | none |
| MX | Statutory profile (daily salary, seniority date, work state/municipality, pay-frequency code, IMSS registration) | EMP | `MexicoStatutoryProfilePanel` (org admin) — **not in import** | Imported MX employee blocks `MX_PROFILE_MISSING` with no pre-run warning |
| MX | Opening balance, hours recording | EMP | APIs exist, no JSX caller (`payrollService.js:2713/2715`) | **YES — variable-salary employees block with no UI fix** |
| MX | Active national pack | GATE | Super Admin. **Corrected 2026-12-04: two Active packs cover today (verified).** The separate runtime guard MX_DORMANT (flag MX_TENANT_ONBOARDING_ENABLED + registry AVAILABLE or pilot grant) is a different gate and is NOT verified in production; open per `docs/mexico`: D-01, D-02/03/17/19, VERIFIED sources, golden vectors, G1-G8. See section 5. |
| MX | Labour-policy activation, risk-premium approval | ORG | need an Active national pack | Circular until pack Active |
| MX | MX_SALARY / allowance earning classifications | PACK | Super Admin only, no org route (gap B20) | YES |
| NZ | Tax code, KiwiSaver/ESCT, student loan, notices | EMP | `NewZealandStatutoryProfilePanel` (org admin + 2nd approver) — **not in form/import** | YES |
| NZ | PAYE tables (`paye_main_method`, secondary, ND, IETC, lump sum, holiday, child-support variation) | PACK | Super Admin `NZAuthorityTablesTab`; shipped pack has **no** `paye_main_method` rows → `NZ_TABLE_EMPTY` for every M/ME employee | Needs IRD-sourced values |
| NZ | Pay frequency | EMP | **NOWHERE** (defaults Monthly, `models.py:448`) | YES |
| NZ | KiwiSaver election absent | EMP | silently `NOT_MEMBER`, zero deduction | Silent |
| JP | Authority tables (NTA withholding/bonus/YEA, SMR grades, Kyokai health rates, minimum wages, holidays), `jp_wht_rounding` | PACK | Super Admin; seeded EMPTY by design (`japan_content.py:460-512`) | Needs official sources + G1 |
| JP | `OT_BASE:SALARY`, `MIN_WAGE:SALARY` earning classes seeded REVIEW | PACK | Super Admin sets INCLUDED | Blocks every salary payslip until set |
| JP | Dependants, column, SMR, insurance flags, EI class, care/child-support state | EMP | Employee detail Japan panel (org admin + 2nd approver) — not form/import | YES |
| JP | `care_state`, child support | EMP | admin sets; empty = **no charge, no block** | Silent |
| JP | `jp_components`, BONUS run creation | EMP/ORG | **NOWHERE** | YES |
| JP | Non-resident, non-STANDARD working-time, 8+ dependants, small-employer remittance | SPEC | — | **SPEC GAP** |
| JP | Pack window | GATE | 2026-01-01..2026-12-31 → 2027 pay dates have no pack | Needs 2027 pack |

## 3. Blast radius (a design problem in itself)

| Country | Preview | Real run |
|---|---|---|
| FR | per-employee blocked rows | per-employee |
| AE | per-employee | **one blocked employee aborts the whole run** (`service.py:29101-29110`) — confirm intent |
| MX | **any block refuses the whole preview** (HTTP 400; `service.py:21757-21785, 21986-21993, 22134-22143`) | per-employee FAILED items, loop continues (`:29102-29130`) |
| NZ | per-employee | one block aborts the call (`:29108`) |
| JP | per-employee (`:22136`) | one block → HTTP 400 for the whole run |

## 4. Why the AE November run held 1 employee (UNVERIFIED — production not reachable)

Preview and the real run only include employees who are **Active** and whose **Date of Joining is blank or ≤ the period start** (`service.py:21476-21483`, `:28931-28935`, `:18590`). Everyone else is dropped without a message in the run itself. So the other AE employees are either not Active or have a Date of Joining after 1 Nov 2026. Confirm with:

```
python scripts/report_payroll_readiness.py --org-id <AE org id> --country AE --pay-date 2026-11-30
```
It lists "not in any run (status …)" and "left out of this period (joins …)" per employee. If neither explains it, the cause is elsewhere and this section is wrong.

## 5. Mexico pack status and what is still open (corrected 2026-12-04)

**Correction:** earlier versions of this section said the Mexico pack was "Draft and dormant". That came from `docs/mexico`, not from the database. The production read on 2026-12-04 (pgAdmin, read only) shows **two Active Mexico packs covering today** (v1.1; 1 organisation, 0 employees; 26 required keys: UMA, IMSS, subsidy). Mexico IS Active in the pack sense. What the Mexico documents still list as open is decision and evidence work, not pack status: D-01 rounding rule (`DECISIONS_PENDING.md`; `mx_rounding_rule` is required), D-02 / D-03 / D-17 / D-19 unanswered, `ARCHIVE_COPY_VERIFIED` sources may only back Draft rows, golden vectors dir empty, G1-G8 unsigned. Whether those still gate real payroll in production is **not verified here: confirm with `report_pack_windows.py` and `report_payroll_readiness.py --country MX`**. The pack ends 2026-12-31 with no successor; the UMA changes every February.

## 6. Proposed design for Parts B–F (for review — nothing built)

**B. Registry.** One module (`backend/app/modules/payroll/readiness/registry.py`) of `Requirement(key, level employee|org|pack, country, condition(emp, ctx), validator, label, fix_location)`. Employee-level entries are generated from, and checked against, the existing form specs; a test fails if `countryFieldSpecs.js` and the registry disagree (single source of truth). `payroll_readiness(org_id, country, period, employee_ids=None)` returns missing items grouped employee/org/pack, each with the exact wording the engine block uses (the block messages move into the registry so they cannot drift). Endpoints: org-scoped `GET /payroll/readiness`, Super Admin pack-completeness `GET /super-admin/compliance/{country}/completeness`.

**C. Employee form/import.** Generate import columns and form fields from the registry; per-row import errors name column + reason; "Missing payroll data" badge on Employees. NZ/JP get their employee-level facts via the existing profile panels linked from the badge (they need approver flows, so they are not forced into the plain form).

**D. Org setup + Super Admin view.** Surface the existing FR Employer-statutory screen via "fix it here" links. **FR PAS rates (needs your approval):** the only way for an org to get a PAS rate is an org-facing entry, because the Super Admin route is retired. Proposal: tenant route under `tenant_statutory_router.py`, role org admin / payroll admin, **maker-checker** (second person approves before it is used, same pattern as the NZ/JP panels), each row stores the source (DGFiP taux personnalisé / taux neutre notice), effective dates and entered-by; every write and approval audited via `record_tax_audit`; rates are never prefilled; neutral-grid stays Super Admin pack content. Cannot weaken the retired-route policy: this is a new, narrower route, added with a registry diff review. **Also needs your decision:** whether the Super Admin retirement is intended (the runbook disagrees with the code).

**E. Runs page.** Readiness panel before Calculate (from the same service); country-correct labels via one label map with a no-leakage test (AE no income-tax column; FR "PAS"; "Salaries Tax"/IRD text HK-only; "Workplace Pension" UK-only; "TDS"/"PAN"/PF/ESI India-only); ISO currency code for AED/SAR/other RTL/ambiguous symbols; employer-cost column separate from deductions; explain silent exclusions (non-Active, late joiners) in the run.

**F. End-to-end per country** with a synthetic Active pack fixture; single missing item → one readiness entry and one per-employee block with identical wording.

**Decisions I need from you before B** (none block Part A): (1) approve the FR PAS org-entry model above; (2) AE real run: per-employee block like FR, or keep whole-run abort; (3) MX preview: per-employee rows like other countries (changes whole-run refusal behaviour); (4) fix the AE pack percent/fraction unit hazard now (data-corruption risk) — I'd do it as part of B.

## 7. Label / display leaks (confirmed by code reading)

AE: "Salaries Tax (not withheld)" (`jurisdictionLabels.js:192`), HK IRD paragraph on the AE payslip (`PayslipStub.jsx:496-503`), "Workplace Pension", "Employer Payroll Tax", "PAN". FR: "TDS" (`:193`; PAS actually sits in "Other deductions"), "PAN". NZ/JP: PF/ESI, Professional Tax, UK Workplace Pension / National Insurance, "PAN" (no `IDENTITY_FIELD` entry), no `CONTRIBUTION_COLUMNS_BY_COUNTRY` keys (`payrollService.js:1465-1516`); backend PDF/analytics fall back to "TDS" (`service.py:36724`, `:41515`). AED symbol "د.إ" (`currency.js:32`, no space); FR uses `de-DE` separators; JPY `¥` ambiguous with CNY, `ja-JP` prints full-width `￥`. Template sample IBAN is German (`employeeImportTemplate.js:104`) so FR/AE sample rows fail their own checks.

## 8. Read-only report script

`backend/scripts/report_payroll_readiness.py` — one READ ONLY transaction, rolled back. It runs the real engine preview, so it cannot disagree with Payroll Runs. Not run against production. Command (you run it):

```
python backend/scripts/report_payroll_readiness.py --org-id <ID> --country FR --pay-date 2026-11-30
```
(`PAYROLL_DATABASE_URL` supplies the connection; the URL is never printed.) Test: `tests/test_payroll_readiness_typical_employee.py`.

## 9. Open questions carried from the inventories

Spec text is not in the repo (only code docstrings and `docs/uae`, `docs/FRANCE_PAS_DATA_RUNBOOK.md`), so every SPEC GAP rests on code messages. Whether an AE/FR/NZ/JP pack is Active in production is UNVERIFIED. Full per-agent lists are in the appendices.

## 10. Decisions recorded 2026-12-04 and the revised plan

Decisions (user, 2026-12-04):

1. **FR PAS rates:** org admin / payroll admin enters or imports the rate (DGFiP rate return / CRM is the source document); approved before use by an Org Admin / Payroll Admin (changed 2026-12-07: self-approval allowed with a confirmation; the mode SELF_APPROVED / SECOND_USER is recorded; ZP-PRIV review required); every write and approval audited; effective dates and a correction flow. The retired Super Admin route stays retired. Why it was retired: commit `3c853256` (ZP-PRIV-VERIFY-001, 2026-10-19) moved statutory actions to tenant-run routes and retired the PAS route as per-employee worker data; the tenant replacement was never built. `docs/FRANCE_PAS_DATA_RUNBOOK.md` section 7 is corrected to match the code. **Flagged for ZP-PRIV review (Rugvedh): personal tax data.**
2. **Real run, every country:** one blocked employee blocks only themselves, like FR. A SELECTED blocked employee makes the real run refuse and list them; employees the admin unticks are excluded explicitly and recorded on the run; inactive / late-joining exclusions are shown in the run (the AE November case). *(Part E.)*
3. **MX:** preview shows per-employee blocked rows. For the real run the existing whole-run refusal is kept only if a documented decision requires it (checked in Part E; result reported there).
4. **AE pack unit hazard:** the rate entry form shows the unit (fraction vs %) and validates the range (Part D); a read-only check lists existing AE rows with a value > 1 (built in Part B: `readiness.ae_percent_looking_rates`, shown in the Super Admin pack-completeness view). Stored data is NOT changed.

Additions to the plan: FR silent fallbacks (cadre, short_contract, apprentice, idcc_minimum, social_coverage, working hours) collected in form/import and block when a missing value changes the result (Part C, engine + registry together); AE GCC national with blank pension scheme rejected by form/import (Part C); NZ and JP employee fields added to form/import via the registry (Part C); MX profile fields in the import and the opening-balance / hours UI wired if small, else listed (Part C); pack-window check for every country whose Active pack ends before 2027-01-31 (built in Part B: `readiness.pack_windows`, `GET /api/super-admin/compliance/pack-windows`); NZ/JP empty tables and JP REVIEW classes are NOT seeded (list below).


## 11. What Zoiko Super Admin must enter - nothing is seeded, nothing is guessed

Generated from the shipped catalogs (`NZ_EMPTY_TABLES`, `JP_EMPTY_TABLES`, `JP_EARNING_CLASSES`) so this list cannot drift from the code. A URL is the evidence-register location, not archived evidence; each table is filled only from an archived official artefact and signed at the stated gate.

### New Zealand (Super Admin > Compliance > New Zealand > Authority tables)

| Table | TaxSlab rule type | Official source | Gate |
|---|---|---|---|
| `paye_main_method` | `NZ_PAYE_METHOD` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `paye_secondary_rates` | `NZ_SECONDARY_RATE` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `paye_nd_rate` | `NZ_ND_RATE` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `ietc_parameters` | `NZ_IETC` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `cs_variation_codes` | `NZ_CS_VARIATION` | S3: Inland Revenue — PAYE deduction tables / Employer guide (IR340, IR341, IR335), Apr 2026 - https://www.ird.govt.nz/deductions | G1 |
| `lump_sum_method` | `NZ_LUMP_SUM` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `holiday_pay_advance_method` | `NZ_HOLIDAY_ADVANCE` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `ird_official_examples` | `NZ_IRD_EXAMPLE` | S1: Inland Revenue — Payroll calculations and business rules, 1 Apr 2026 to 31 Mar 2027 - https://www.ird.govt.nz/digital-service-providers/services-catalogue/returns-and-information/payday-filing/payroll-calculations-and-business-rules | G1 |
| `public_holidays` | `NZ_PUBLIC_HOLIDAY` | S7: Employment New Zealand — Holidays and leave / Holidays Act guidance - https://www.employment.govt.nz/leave-and-holidays | G2 |
| `acc_employer_classifications` | `NZ_ACC_CLASSIFICATION` | none registered (employer content, evidenced per employer; not needed to activate) | G1 |

Without `paye_main_method` every M/ME employee blocks `NZ_TABLE_EMPTY`.

### Japan (Super Admin > Compliance > Japan)

| Table | Rule type(s) | Official source | Gate |
|---|---|---|---|
| `wht_monthly_table` | `JP_WHT_MONTHLY` | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material - https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/01.htm | G1 |
| `wht_computer_method` | `JP_WHT_CMP_EID`, `JP_WHT_CMP_RATE` | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material - https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/01.htm | G1 |
| `wht_bonus_rate_table` | `JP_WHT_BONUS` | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material - https://www.nta.go.jp/publication/pamph/gensen/zeigakuhyo2026/01.htm | G1 |
| `year_end_adjustment` | `JP_YEA_EID`, `JP_YEA_BASIC`, `JP_YEA_SPOUSE`, `JP_YEA_DEPENDANT`, `JP_YEA_LIFE_INS`, `JP_YEA_RATE` | S3: National Tax Agency — 2026 Year-End Adjustment Guide: rules, reform changes, forms and Q&A - https://www.nta.go.jp/publication/pamph/gensen/nencho2026/01.htm | G1 |
| `smr_grades_health` | `JP_SMR_GRADE` | S7: Japan Pension Service — Annual standard monthly remuneration determination - https://www.nenkin.go.jp/service/kounen/hokenryo/hoshu/20121017.html | G3 |
| `smr_grades_pension` | `JP_SMR_GRADE` | S7: Japan Pension Service — Annual standard monthly remuneration determination - https://www.nenkin.go.jp/service/kounen/hokenryo/hoshu/20121017.html | G3 |
| `kyokai_health_rates` | `JP_HEALTH_RATE` | S10: Japan Health Insurance Association — FY2026 Kyokai Kenpo prefectural health rates - https://www.kyoukaikenpo.or.jp/about/business/insurance_rate/rate_prefectures/r08/ | G3 |
| `minimum_wage` | `JP_MIN_WAGE` | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers - https://www.mhlw.go.jp/stf/newpage_75950.html | G4 |
| `public_holidays` | `JP_HOLIDAY` | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules - https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/roudouseisaku/chushoukigyou/joken_kankyou_rule.html | G4 |
| `workers_comp_rates` | (none yet) | none registered (spec 6: separately sourced / certified) | G4 |

Also pending: `jp_wht_rounding` (PENDING_G1); and the pack window ends 2026-12-31, so a 2027 pack is needed.

**Japan earning classifications seeded `REVIEW`** (each blocks any payslip containing that pay component until Super Admin sets the signed treatment):

| Obligation | Component | Source |
|---|---|---|
| WHT | OVERTIME | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material |
| WHT | ALLOWANCE | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material |
| WHT | COMMUTING_ALLOWANCE | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material |
| WHT | OTHER_EARNINGS | S1: National Tax Agency — 2026 Withholding Tax Tables: monthly/daily salary tables, bonus rate table and approved computer-calculation material |
| SI | OVERTIME | S7: Japan Pension Service — Annual standard monthly remuneration determination |
| SI | ALLOWANCE | S7: Japan Pension Service — Annual standard monthly remuneration determination |
| SI | COMMUTING_ALLOWANCE | S7: Japan Pension Service — Annual standard monthly remuneration determination |
| SI | OTHER_EARNINGS | S7: Japan Pension Service — Annual standard monthly remuneration determination |
| EI | OVERTIME | S13: Ministry of Health, Labour and Welfare — FY2026 Employment Insurance rates |
| EI | ALLOWANCE | S13: Ministry of Health, Labour and Welfare — FY2026 Employment Insurance rates |
| EI | COMMUTING_ALLOWANCE | S13: Ministry of Health, Labour and Welfare — FY2026 Employment Insurance rates |
| EI | BONUS | S13: Ministry of Health, Labour and Welfare — FY2026 Employment Insurance rates |
| EI | OTHER_EARNINGS | S13: Ministry of Health, Labour and Welfare — FY2026 Employment Insurance rates |
| OT_BASE | SALARY | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| OT_BASE | OVERTIME | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| OT_BASE | ALLOWANCE | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| OT_BASE | COMMUTING_ALLOWANCE | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| OT_BASE | BONUS | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| OT_BASE | OTHER_EARNINGS | S14: Ministry of Health, Labour and Welfare — Working time and premium wage rules |
| MIN_WAGE | SALARY | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |
| MIN_WAGE | OVERTIME | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |
| MIN_WAGE | ALLOWANCE | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |
| MIN_WAGE | COMMUTING_ALLOWANCE | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |
| MIN_WAGE | BONUS | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |
| MIN_WAGE | OTHER_EARNINGS | S15: Ministry of Health, Labour and Welfare — FY2026 regional minimum wage answers |

**Blockers of every salary payslip today:** `OT_BASE:SALARY` and `MIN_WAGE:SALARY` (both REVIEW) plus the empty NTA / SMR / Kyokai / minimum-wage tables above.

## 12. What each production test organization still needs (written 2026-12-04, from the code; production state NOT queried)

Run the read-only report per organization to see the live list: `python backend/scripts/report_payroll_readiness.py --org-id <ID> --country <FR|AE|MX|NZ|JP> --pay-date 2026-11-30` (it runs the real preview and writes nothing). The same list is in Payroll Runs > review step (Readiness panel) and as the "Missing payroll data" badge on Employees.

**(a) The organization's own admin (now collected in the app):**
- FR: employer profile, establishment(s) with SIRET and AT/MP + FNAL/CFP/commune rate periods (Payroll > Employer statutory > France); per employee NIR, cadre, short contract, apprentice, monthly hours (part-time), IDCC minimum where one applies (employee form / import); **PAS rate per employee, entered from the DGFiP rate return and approved by an Org Admin / Payroll Admin, who may be the person who entered it** (Employer statutory > France > PAS rates).
- AE: per employee nationality category, Emirates ID, work pattern, end-of-service regime (expatriate), pension scheme and contribution salary for UAE / GCC nationals (form / import now rejects a GCC national with no scheme).
- MX: IMSS registration and employer labour policy (existing screens); per employee daily salary, seniority date, work state (only CDMX has ISN content), pay frequency (form / import create the Mexico statutory profile, which has no draft / approval state and takes effect at once, like the panel). **Opening balance and hours for non-FIXED salary types: API exists, no screen yet (not built).**
- NZ: employer profile (existing panel); per employee tax code, code source, IRD number state, KiwiSaver, pay frequency (form / import create DRAFT profiles; the IRD number itself is entered only in the encrypted vault panel; a second user approves).
- JP: employer registration (existing panel); per employee declaration class, residency, dependants 0-7, health / pension eligibility, SMR grades, care and child-support state (DRAFT, second-user approval); My Number only in the vault panel.

**(b) Zoiko Super Admin, from official sources (nothing is seeded):** the Active statutory pack per country covering the pay date (FR and JP packs end 2026-12-31: prepare 2027), the FR neutral PAS grid, the NZ and JP empty tables and JP earning-class decisions listed with their sources in section 11. The Super Admin Compliance page now has a read-only "Pack completeness" panel (missing items with where / who, pack windows, AE rate-unit check).

**(c) Spec gaps (no rule exists; nothing to enter, nothing built):** AE GCC nationals (no `ae_gcc_<cc>` rates) and part-time expatriate end-of-service; FR social coverage other than GENERAL, Alsace-Moselle, IDCC minimum table; MX states other than CDMX, pay frequency 01 Diario (D-02), partial-period salary days (D-19), INFONAVIT fixed amount; NZ non-residents, CAE/EDW/NSW/WT codes, deduction precedence; JP non-residents, 8+ dependants, non-MONTHLY frequencies.

**(d) Mexico (corrected):** the pack is already Active (two Active packs cover today, 0 employees). Still open per `docs/mexico`: decisions D-01, D-02, D-03, D-17, D-19, VERIFIED sources instead of archive copies, golden vectors, G1-G8 sign-off. Confirm which of these still block a real run by running the readiness report for the Mexico test organisation. Needed next: a 2027 pack (the current one ends 2026-12-31) and the February UMA update.

## 13. What changed in the run itself, and what was not done

- Real run: any country's blocked employee becomes that employee's FAILED row (reason in the notes) and the rest carry on; creating a run with a SELECTED blocked employee refuses and lists them (preview wording); unticked, inactive and late-joining employees are recorded on the run (`payroll_runs.excluded_employees`, migration `e6b2d8f4a1c9`, additive) and shown in the run detail. A country-level gap (no Active pack) still refuses the whole preview with the engine's words; the readiness panel shows the same words under "Waiting on Zoiko compliance".
- Mexico (decision 3): no decision requires the whole-run preview refusal; OOS-9 was a missing response shape that now exists. Preview returns per-employee blocked rows; dormancy and scope guards still refuse the whole run.
- Not done: the employer-cost column in the review table (employer cost is shown separately in the run detail payslip view; the preview response has no per-country employer total); FR number formatting still uses the EUR `de-DE` locale; synthetic Active-pack end-to-end fixtures per country (the parity test uses a bare organization, so it proves wording, not a full successful run); MX opening-balance / hours screen; NZ IRD / JP My Number cannot be set from import (vault only).

## 14. Country table: packs, deadlines, data and who acts (verified 2026-12-04 unless marked "confirm")

"Verified" = read-only pgAdmin on 2026-12-04. Anything else: **confirm with `python backend/scripts/report_pack_windows.py --as-of <date>`**. Who acts: **Org** = organization admin / payroll admin; **Zoiko** = Zoiko compliance with the official source and the two-person Super Admin approval; **Owner** = a product or compliance owner decision. Engines whose statutory content lives in a code catalog (BR, FR, AE, NZ, JP, MX ...) also need an engineering release for 2027, not only pack data (see the checklist).

| Country | Current pack and end | Successor | Next deadline | Pending / required data | Spec gaps | Who acts |
|---|---|---|---|---|---|---|
| ES | ES-PAYROLL-2026 **Draft**: BLOCKED NOW | none | **now** | approve and activate the pack | | Zoiko |
| US, CA, DE | Active, ends 2026-12-31 | none | 2026-12-31 | 2027 values from the authority | | Zoiko |
| FR | FR-PAYROLL-2026 Active, ends 2026-12-31 | none | 2026-12-31 | 0 FR_PAS_NEUTRAL rows; per-employee PAS rates; establishment facts | social coverage other than GENERAL, Alsace-Moselle, IDCC minimum table | Zoiko (grid, 2027); Org (PAS rates, establishments, employee facts) |
| IE, PL, NL | Active, ends 2026-12-31 | none | 2026-12-31 | PL 7 pending items; NL 9 required keys + wage-tax table files each year | | Zoiko |
| MX | two Active packs, end 2026-12-31 | none | 2026-12-31 | 26 required keys; UMA every February | per `docs/mexico`: D-01..D-19, states other than CDMX | Zoiko; Owner (decisions) |
| JP | JP-PAYROLL-2026 Active, ends 2026-12-31 | none | 2026-12-31 | NTA withholding tables, health insurance, standard monthly remuneration (16 pending), earning classes at REVIEW | non-residents, 8+ dependants, non-MONTHLY | Zoiko |
| MY | Active, ends 2026-12-31 | none | 2026-12-31 | 18 pending (minimum wage, HRD base, EPF / SOCSO due rules) | **PCB: waiting on the HASiL specification** | Zoiko; Owner |
| SA | Active, ends 2026-12-31 | none | 2026-12-31 | 6 required policy keys | | Zoiko |
| BR | Active, ends 2026-12-31 | none | 2026-12-31 | the engine reads its 2026 INSS / FGTS / CPP content from the code catalog (`brazil_content`), which has no 2027 rows: Brazil BLOCKS for 2027 until engineering adds sourced rows and the pack is renewed | | Zoiko + Engineering |
| CH | 27 packs, end 2026-12-31 | Draft from **2027-07-01** | **GAP 2027-01-01 to 2027-06-30** | a successor starting 2027-01-01 | | Zoiko |
| BE | BE-PAYROLL-2026 (confirm status) | BE-PAYROLL-2027 **Approved**, from 2027-01-01 | activate before 2026-12-31 | 46 rules waiting source documents | | Zoiko |
| IN | ends 2027-03-31 | Draft from 2027-04-01 | activate by 2027-03-31 | | | Zoiko |
| ZA | ends **2027-02-28** | none | 2027-02-28 | 12 pending special cases (ETI etc.) | | Zoiko |
| HK | one Active pack, ends 2027-03-31 | none | 2027-03-31 | 6 required MPF keys | | Zoiko |
| NZ | ends 2027-03-31 | Draft dated **2028-08-06** (likely a data-entry error) | 2027-03-31 | PAYE tables empty (section 11) | non-residents, CAE / EDW / NSW / WT | Zoiko |
| UK | ends 2027-04-05 | none | 2027-04-05 | | | Zoiko |
| AU | 9 packs, end 2027-06-30 | none | 2027-06-30 | | | Zoiko |
| SE, SG | Active, successor Active from 2027-01-01 | ready | | SG: 5 required keys; **employment class on every SG employee** | | Org (SG class) |
| AE | no end date | n/a | confirm values still current for 2027 | pack missing `ae_gcc_sa` | GCC nationals, part-time EOS | Zoiko; Owner |
| BB, BS, DO, GY, KY, PR, TT | no end date | n/a | confirm values still current for 2027 | | | Zoiko |
| IT, JM | confirm with the report | | | | | |

Notes: Germany's RV_ALV / GKV_PV ceilings and statutory profiles are not in the readiness registry (Germany keeps its failed-row run contract). Org-level facts beyond FR / AE / MX / NZ / JP are not yet in the registry. The Brazil contribution check (`report_br_zero_contributions.py`) found no path where a missing rate becomes zero; the real Brazil risk is the 2027 catalog gap above.

---

## 15. Follow-ups (recorded 2026-12-04, not started)

1. **Pending-rule lists for BE, PL and ZA:** the packs carry pending rules (BE 46, PL 7, ZA 12) but no common marker, so readiness cannot list them yet; each country needs its own list built from its engine's catalog.
2. **Org-level facts for the remaining countries:** the readiness registry has organization-level requirements only for FR, AE, MX, NZ and JP; every other country needs its employer / establishment facts added from its engine's own gates.
3. **Germany contribution ceilings in the registry:** the RV_ALV and GKV_PV ceilings and the German statutory profiles (the CI failure's missing items) are not readiness entries; Germany keeps its failed-row run contract, so a blocked German employee is only visible as a FAILED row today.

---

> **Note on the appendices (added 2026-12-04):** Appendices A-C are the agent inventories written BEFORE the decisions and the production read. Where they disagree with sections 5, 10, 12, 13 and 14, those sections win: Mexico pack status (Active, not Draft), the Mexico whole-run preview refusal (now per-employee blocked rows), and the Brazil zero-contribution concern (not reproducible; the real risk is the 2027 catalog gap).

# Appendix A — FR + AE full inventory (code-cited)

## 0. Headline findings

1. **FR per-employee PAS record (`payroll_fr_pas_rates`) cannot be entered by anyone today.** The only write path is Super Admin `POST /api/super-admin/compliance/france/pas-rates` (`backend/app/modules/super_admin/router.py:2213-2225`). It is registered as RETIRED with `principals=[]` (`backend/app/core/authz/route_overrides.py:158-161`, `backend/app/core/authz/route_registry.json:25795-25826`). The policy engine denies retired routes to every principal before any role or JIT check (`backend/app/core/authz/policy.py:252-254`, step 4). `support_temp` is read-only anyway (`policy.py:138-143`). No tenant PAS route exists (checked `tenant_statutory_router.py`, `payroll/router.py`, FE `employerStatutoryApi.js:17-32`). The Super Admin "PAS Rates" tab only shows a "request Support Access" panel (`FE/components/jurisdiction/france/FranceAuthorityPanel.jsx:35`, `FE/components/WorkerDataLocked.jsx`). `docs/FRANCE_PAS_DATA_RUNBOOK.md` section 7 (lines 152-164) says "gated behind JIT", which is wrong against the code: even with a JIT grant the POST is denied. Result: every FR employee is blocked `PAS_NOT_RESOLVED`.
2. FR establishment facts (SIRET, AT/MP, VM, FNAL/CFP class) DO have an org-facing screen. Org admin or payroll admin enters them in Payroll > Employer statutory > France.
3. FR employee facts the engine reads but that have no entry point and are silently defaulted: `cadre`, `idcc_minimum`, `short_contract`, `apprentice`, `social_coverage`, and `france_working_hours` / `france_overtime_hours` (never set anywhere). Details in 2.2.
4. AE: GCC nationals are always blocked. The spec gives no GCC rates and no `ae_gcc_<cc>` row is seeded (`uae_content.py:17-22`). Part-time expatriates are always blocked (SPEC GAP, AE-030).
5. AE: a GCC national with a blank `pension_scheme` passes form validation but blocks in the engine on `pension_contribution_salary`. The field is hidden until a scheme is chosen (2.2 AE-18).
6. AE unit hazard: AE pack rates are stored as fractions (0.05 = 5%) but the Super Admin rate form treats AE as a percent country (2.3).
7. AE real-run behaviour differs from preview. In preview an AE block is a per-employee row. In `generate_payslips_for_run` an AE block (a `MissingComplianceConfigurationError`) is re-raised for the whole run, while FR becomes a FAILED payslip per employee (2.4).
8. Label leaks: AE shows "Salaries Tax (not withheld)" and a Hong Kong IRD paragraph. FR shows "TDS". Both show "Workplace Pension" / "Employer Payroll Tax" defaults. Details in section 3.

## 1. FRANCE

### 1.1 Block table (engine: `BE/engine/countries/france.py`; FR-codes are those in its comments)

Path to the screen. Org screen = FE `modules/payroll/EmployerStatutory/FranceEstablishmentsSection.jsx` and `FranceProfileSection.jsx` (tab key `fr`, `EmployerStatutoryPage.jsx:45`), allowed roles ORG_ADMIN / PAYROLL_ADMIN (`EmployerStatutoryPage.jsx:23`), backend gate `get_current_payroll_operator` (`backend/app/core/dependencies.py:344-354`).

| code/key | exact trigger | category | entered today | gap? | source |
|---|---|---|---|---|---|
| `FRANCE_SIMPLE_MODE_UNSUPPORTED` | country FR and calculation mode `simple` | ORG/EMPLOYER SETUP (org payroll policy `calculation_mode`) | org payroll policy (`policy/service.py get_active_policy`; screen not traced) | no (mode is selectable) | `BE/engine/resolver.py:85-91`; mode read `BE/service.py:21355-21358` |
| `PAYROLL_DATE_MISSING` | `ctx.france_payroll_date` and `ctx.pay_date` both None | ORG/EMPLOYER SETUP (run pay date) | run creation pay_date | no | `france.py:404-409`; set `service.py:7358` |
| `SOCIAL_COVERAGE_UNSUPPORTED` | `france_social_coverage != "GENERAL"`. Fed from `compliance_fields.social_coverage`, default "GENERAL" | EMPLOYEE FACT (with SPEC GAP: only the general metropolitan regime is supported, FR-014) | NOWHERE (not in FR form spec, not in FREmployeeValidation) | yes, but default is GENERAL so it never fires and the special regimes cannot be enabled | `france.py:411-416`; `service.py:7364`; `employee_validation.py:902-935` |
| `ESTABLISHMENT_INCOMPLETE` (a) no rate-pack period covers the pay date for the employee's SIRET. Then `establishment={}` and all four keys are listed | ORG/EMPLOYER SETUP | Org screen: Establishments section, "Append rate pack period" (`FranceEstablishmentsSection.jsx:74-119, 142-159, 249-269`). API `PUT /api/payroll/france/establishment-rate-packs` (`tenant_statutory_router.py:177-187`) | no. Caveat: a period already in force can't be edited in place (`service.py:42790-42794`); append a new, backdatable period (`42695-42698`) | `france.py:418-433`; resolution `service.py:7317-7343` |
| `ESTABLISHMENT_INCOMPLETE` (b) several packs in force (several SIRETs) and the employee has no `compliance_fields.siret`, or the employee's SIRET has no pack in force | ORG/EMPLOYER SETUP + EMPLOYEE FACT (`siret` optional on the form) | employee `siret`: FR form (`FE/modules/payroll/Payroll_Employees/countryFieldSpecs.js:389`) | no | `service.py:7319-7323` |
| `ESTABLISHMENT_INCOMPLETE` (c) `siret` empty | ORG/EMPLOYER SETUP | Establishments section (`FranceEstablishmentsSection.jsx:49-67`); SIRET = 14 digits and must start with the profile SIREN (`service.py:42606-42616`) | no | `france.py:421-424` |
| `ESTABLISHMENT_INCOMPLETE` (d) `at_mp_rate_pct` None | ORG/EMPLOYER SETUP (AT/MP authority decision, needs evidence or source) | Rate-pack form fields "AT/MP rate %", Evidence, Source (`FranceEstablishmentsSection.jsx:142-145`); backend requires evidence/source (`service.py:42681-42684`) | no | `france.py:421-424`; `models.py:6718-6721` |
| `ESTABLISHMENT_INCOMPLETE` (e) `fnal_class` not UNDER_50/OVER_50 (also accepts 0p10/0p50) | ORG/EMPLOYER SETUP | Rate-pack form "FNAL class" (`FranceEstablishmentsSection.jsx:158`); form defaults UNDER_50 (line 76) | no | `france.py:104-113, 425-426` |
| `ESTABLISHMENT_INCOMPLETE` (f) `cfp_class` not UNDER_11/OVER_11 (or 0p55/1p00) | ORG/EMPLOYER SETUP | Rate-pack form "CFP class" (line 159); defaults UNDER_11 | no | `france.py:105-113, 427-428` |
| `ALSACE_MOSELLE_NOT_ENABLED` | `commune_insee[:2]` in 57/67/68. `commune_insee` comes from the rate pack, which copies the establishment's commune at creation (`service.py:42735`) | ORG/EMPLOYER SETUP + SPEC GAP (scoping excludes the regime; engine refuses rather than guess) | commune field on establishment form (`FranceEstablishmentsSection.jsx:61`) | yes: no switch exists to enable Alsace-Moselle, nobody can unblock | `france.py:95, 435-442` |
| `MANDATORY_RATE_NOT_CONFIGURED` (rate keys) | any key below has no pack row with the needed side non-null (`is_parameter_configured`: row missing or side null). The hardcoded default is NOT accepted. All missing keys are collected and reported in one block, raised AFTER the SMIC/IDCC checks | PACK VALUE | Super Admin > Compliance > France (generic rate forms; "Load statutory defaults" inserts the catalog, `service.py:42344-42377`, only into an editable pack) | no for Super Admin. Note the generic upsert has no effective_from/to field (`schemas.py:3414-3431`) | `france.py:144-152, 486-566, 614-619`; `shared.py:1072-1086`; catalog `france_content.py:48-110` |
| `MANDATORY_RATE_NOT_CONFIGURED` (parameter keys) | same, for the amount/percent parameters in 1.2 | PACK VALUE | same | no | `france.py:178-193, 447-467` |
| `MANDATORY_RATE_NOT_CONFIGURED` ("versement_mobilite (SIRET rate pack vm_rate_pct)") | `vm_rate_pct` None AND `vm_threshold_applies` is not explicitly False | ORG/EMPLOYER SETUP | rate-pack form: VM rate %, or tick "Not due" (under 11 employees) (`FranceEstablishmentsSection.jsx:105-108, 148-154`) | no | `france.py:571-582` |
| `PAS_NOT_RESOLVED` | `ctx.france_pas` empty: no `payroll_fr_pas_rates` row whose window covers the pay date with status ACTIVE/PENDING/STALE. CORRECTED/EXPIRED rows never resolve | EMPLOYEE FACT (per-employee PAS record) | NOBODY. Only write route is retired (see 0.1) | YES, hard gap. Every FR employee blocks | `france.py:225-231`; `service.py:7345-7354, 42974-42990`; ingest `42862-42971` |
| `PAS_TYPE_INVALID` | `rate_type` not PERSONALIZED/NEUTRAL | EMPLOYEE FACT | unreachable via the ingest validator (`service.py:42876-42877`) | no | `france.py:232-236` |
| `PAS_RATE_MISSING` | PERSONALIZED with rate_pct None or <0 | EMPLOYEE FACT | ingest requires ratePct + dgfipRateId + crmReference + receivedDate (`service.py:42881-42893`), so unreachable | no | `france.py:237-243` |
| `PAS_NEUTRAL_GRID_MISSING` | NEUTRAL with rate_pct None and no `FR_PAS_NEUTRAL` TaxSlab band (min inclusive, max exclusive) in the active pack covering the monthly PAS base on the pay date | PACK VALUE | Super Admin only: Compliance > France > Statutory reference > PAS neutral grid panel (`FE/components/jurisdiction/france/FrancePasNeutralGridPanel.jsx`, mounted `FranceStatutoryReferencePanel.jsx:247`). Pack must be editable (Draft), then second-Super-Admin approval + activation. CLI loader `scripts/load_fr_pas_neutral_grid.py` (runbook 4-6). Official grid not in repo (runbook line 78) | gap only in data sourcing, not in tooling | `france.py:204-217, 253-267`; `service.py:21410-21412` |
| `SMIC_MINIMUM_BREACH` | gross < `fr_smic_monthly` (full-time) or `fr_smic_hourly x working_hours` (part-time). Full-time is assumed unless `france_working_hours` is set, and it is NEVER set | PACK VALUE (SMIC rows) + EMPLOYEE FACT (CTC, hours) | CTC on employee form. Working hours: NOWHERE (not in `_resolve_france_calc_inputs`, `service.py:7357-7367`) | yes: a part-time FR employee is tested against full-time SMIC | `france.py:595-606`; `base.py:808-809`; grep shows `france_working_hours` not assigned outside `france.py` |
| `IDCC_MINIMUM_BREACH` | `france_idcc_minimum` not None and gross below it. Read from `compliance_fields.idcc_minimum` | EMPLOYEE FACT / SPEC GAP (no classification-to-minimum table) | NOWHERE (not in FR form spec; only `service.py:7356-7363` reads it) | yes: check is dead code, never fires | `france.py:607-612`; `service.py:7356, 7363` |

Note on silent defaults (NOT blocks, but wrong output risk): `cadre` read from `compliance_fields.cadre` (`service.py:7362`), no entry point, so Apec is always 0 (`france.py:498`). `short_contract` / `apprentice` flags (`service.py:7352-7353`) have no entry point, so the PAS abatement/exemption never applies. `effectif` missing gives `int(None or 0)=0`, so the reduced health rate (<11) is used silently (`france.py:533-537`). `ags_special_status` is stored but never read by the engine.

### 1.2 Pack keys the FR engine reads (rate_map; all mandatory unless noted)

Via `_required`/`_amount`/`_ratio` (`france.py:144-175`). Side: `ee` = employee_rate_pct, `er` = employer_rate_pct, `amt` = flat_amount. Percent numbers (6.90 = 6.90%). Defaults are only fallbacks and still count as "missing".
- Parameters (`amt` unless noted, `france.py:447-467`): `fr_pass_annual`, `fr_pmss`, `fr_smic_hourly`, `fr_smic_monthly` (dated rows, 1 Jun 2026 switch, `france_content.py:58-61`), `fr_fulltime_monthly_hours`, `fr_chomage_ceiling_pass_multiple`, `fr_agirc_t2_ceiling_pss_multiple`, `fr_apec_ceiling_pss_multiple`, `fr_csg_abatement_ceiling_pss_multiple`, `fr_csg_base_factor` (ee), `fr_rgdu_tmin` (er), `fr_rgdu_tdelta_lt50` (er), `fr_rgdu_tdelta_ge50` (er), `fr_rgdu_power`, `fr_rgdu_smic_multiple`, `fr_smic_rgdu_annual`, `fr_smic_rgdu_hourly`, `fr_pas_short_contract_abatement`, `fr_pas_apprentice_threshold`.
- Employee-side rates (`france.py:486-527`): `fr_vieillesse_capped_ee`, `fr_vieillesse_uncapped_ee`, `fr_agirc_t1_ee`, `fr_agirc_t2_ee`, `fr_ceg_t1_ee`, `fr_ceg_t2_ee`, `fr_cet_ee`, `fr_apec_ee`, `fr_csg_deductible`, `fr_csg_nondeductible`, `fr_crds`.
- Employer-side rates (`france.py:489-566`): `fr_vieillesse_capped_er`, `fr_vieillesse_uncapped_er`, `fr_agirc_t1_er`, `fr_agirc_t2_er`, `fr_ceg_t1_er`, `fr_ceg_t2_er`, `fr_cet_er`, `fr_apec_er`, `fr_sante_er` (always read when effectif>=11, and for the band above 2.5 SMIC when <11), `fr_sante_er_reduced` (when effectif<11), `fr_famille_er`, `fr_csa_er`, `fr_chomage_er`, `fr_ags_er`, `fr_fnal_er_0p10` or `fr_fnal_er_0p50` (by the establishment's fnal_class), `fr_cfp_er_0p55` or `fr_cfp_er_1p00` (by cfp_class), `fr_apprentissage_er`, `fr_apprentissage_balance_er`.
- Optional: `fr_rgdu_atmp_reducible_pct` (er; absent means 0, `france.py:632-636`).
- PAS grid: TaxSlab rows with `rule_type == "FR_PAS_NEUTRAL"` (`france.py:204`).
- Value flags: health/family/CSA are tagged PENDING_G1 in the catalog (`france_content.py:82-85`), i.e. "needs French payroll specialist sign-off".

### 1.3 Answers to the specific FR questions

- **Establishment facts (FR-013).** Tables: `payroll_fr_establishments` (siret, commune_insee, name...; `models.py:6666-6694`), `payroll_fr_establishment_rate_packs` (siret, commune_insee, at_mp_rate_pct/risk_code/evidence/source, vm_rate_pct, vm_threshold_applies, vm_evidence/source, ags_special_status, fnal_class, cfp_class, effectif, effective_from/to; `models.py:6697-6746`), `payroll_fr_employer_profiles` (`models.py:6610-6663`). Tenant routes `/api/payroll/france/...` in `tenant_statutory_router.py:80-240` (profile GET/PUT, effectif POST + corrections, establishments GET/POST/PUT, establishment-rate-packs GET/PUT/PATCH/close, readiness, go-live). Write role: org_admin or payroll_admin only (`get_current_payroll_operator`). Super Admin equivalents are retired as tenant data (`route_overrides.py:304-318`) and `FranceAuthorityPanel.jsx:20-45` shows "Managed by the organization". Org-facing screens exist: Employer statutory > France tab (`FE/modules/payroll/EmployerStatutory/FranceTab.jsx`, `FranceProfileSection.jsx`, `FranceEstablishmentsSection.jsx`, `FranceReadinessSection.jsx`). Visible only for orgs whose country is FR (`require_france_organization`, `service.py:42384-42400`). **No gap for establishment facts.**
- **Employer profile requirements.** These do NOT block the calculation (the engine does not read the profile except `effectif_state` as a fallback for effectif, `service.py:7329-7333`). They block DSN submission and go-live via `compute_france_readiness_checks` (`service.py:43021-43096`): `legal_entity` (SIREN + legal name), `idcc` (IDCC set, or idccStatus NOT_APPLICABLE; UNDER_REVIEW/empty blocks), `establishments` (at least 1 active), `urssaf_dsn` (urssaf_account + dsn_declarant + filing class), `payment_mandate` (payment_mandate_ref), `pas_collector` (pas_collector_identity), `employer_rates` (every active SIRET has a pack with AT/MP, VM or not-due, fnal, cfp for the period), `effectif` (governed effectif for year >= period.year-1), `pas_rates` (every FR employee has a PAS rate: the same unfixable gap), `statutory_pack` (an Active FR pack covers the period; G1), `pas_neutral_grid` (only if some employee is NEUTRAL). Profile validation: SIREN 9 digits, SIRET must start with SIREN, IDCC APPLICABLE needs a code (`service.py:42466-42477`); a profile must exist before recording effectif (`42446-42451`). Readiness LIVE does not gate payroll runs (grep: `readiness_status` is used only in readiness/go-live code).
- **PAS: `payroll_fr_pas_rates` and the FR_PAS_NEUTRAL grid.**
  - Grid: Super Admin edits pack content (slab panel above). Requires an editable (Draft) France pack (`service.py:1074-1078`), then platform second-Super-Admin approval and activation (runbook 6). No JIT needed (pack data, not worker data).
  - `payroll_fr_pas_rates`: write only through the retired Super Admin route, see 0.1. NEUTRAL employees additionally need a NEUTRAL row (the grid alone unblocks no one, runbook line 87-88). Who can enter today: **nobody** (org admin: no route; Super Admin: ROUTE_RETIRED; JIT support: read-only and the route is retired).
  - Rule enforced at ingest: PERSONALIZED needs ratePct + dgfipRateId + crmReference + receivedDate, effectiveFrom within [received, received + 60 days]; NEUTRAL carries no percentage (`service.py:42876-42906`).
- **Other FR-xxx block codes**: all listed above. FR-027 (unknown mandatory rate = NOT_READY), FR-044 (SMIC), FR-039 (IDCC), FR-014 (coverage), FR-013 (SIRET), FR-008/009/010 (PAS).
- **FR employee form / import template (`countryFieldSpecs.js:388-394`, `employee_validation.py:902-935`) collects**: `nir` (required, 15 digits), `siret` (optional, 14 digits), `nif`, `iban` (FR pattern), `bic`. **Does NOT collect**: cadre, IDCC minimum / classification, short-contract, apprentice, social coverage, working hours, overtime hours, any PAS fact. `validate()` returns only FIELD_SPECS keys (`employee_validation.py:148-189`), so unspecced compliance keys are dropped on the validated save path (I did not trace every write path). NIR is "required" at the form only; the docstring's claim of a payroll-side NIR gate in service.py (`employee_validation.py:905-909`) was not found (grep for NIR in `service.py` returns nothing).
- Import template sample IBAN is the German sample `DE12345678901234567890` (`FE/.../employeeImportTemplate.js:104, 150-153`) and is applied to FR and AE templates. It fails the FR/AE IBAN patterns, so the sample row fails the template's own validation.

### 1.4 FR run behaviour
- Preview: a FR block is a per-employee blocked row (`service.py:21994-22006`), with run-level summary text for PAS codes (`service.py:21407-21412`).
- Real run: `FranceCalculationBlockedException` subclasses the Germany one, so it becomes a FAILED payslip with notes `[code] message` (`core/exceptions.py:138-143`; `service.py:27452-27453, 29125-29150`).
- FR is NOT in `_CANONICAL_PACK_ONLY_COUNTRIES` (`service.py:1675`): the active pack is used only for orgs that have run "Apply Tax & Sync Rates" (`_org_uses_canonical_tax_pack`, `service.py:1187-1210, 1763-1784`). Otherwise rate_map comes from org rows or is empty, giving `MANDATORY_RATE_NOT_CONFIGURED` listing everything.

## 2. UNITED ARAB EMIRATES

Engine: `BE/engine/countries/uae.py`, `BE/engine/jurisdictions/uae/{errors,params,pension,gratuity,overtime}.py`. Reason codes are `AECalculationBlockedError.key` (`errors.py:12-36`). Detail is appended after a colon. In the preview row the colon becomes an underscore and the key is upper-cased, e.g. `AE_RATE_MISSING_AE_GPSSA_LAW57` (`service.py:21381-21384`). It is a `MissingComplianceConfigurationError` (400 handler `main.py:171-195`).

### 2.1 Entry points for AE data (all verified)
- Employee facts: employee form + import template, `compliance_fields` (+ `work_state`, `employment_type`, `date_of_joining`, CTC/basic/hra from the base form). Validation `employee_validation.py:2156-2237`; FE mirror `countryFieldSpecs.js:600-645, 816-858`.
- Pack values: Super Admin > Compliance > United Arab Emirates (`FE/pages/JurisdictionCompliance/AECompliancePage.jsx` is the generic `JurisdictionLayout`), Rates tab (`RateFormModal.jsx`, backend `service.py:8434-8500`). Pack must be editable; second Super Admin must approve before Active (`UAE_GAPS_AND_DECISIONS.md` D2/D3). Seed `scripts/seed_uae_canonical_pack.py` / `uae_content.py`.
- Org/employer setup for AE: none required by the engine. Only optional identifiers (MOHRE establishment ID, GPSSA employer number) in `core/jurisdiction.py:769-781`. No WPS / establishment screen and none required (D10, `UAE_GAPS_AND_DECISIONS.md:23`). Payment-mode label "WPS" exists (`bank_routing.py:207`) but no WPS SIF is generated.

### 2.2 Block table

| code/key | exact trigger | category | entered today | gap? | source |
|---|---|---|---|---|---|
| (run-level) `MissingComplianceConfigurationError("active statutory pack")` | no Active AE tax pack covering the period end with rates/slabs. AE is in `_CANONICAL_PACK_ONLY_COUNTRIES`, the resolver runs before the employee loop, so preview returns HTTP 400 for the whole run | PACK STATUS/GATE | Super Admin: create/approve/activate AE pack | no | `service.py:1675, 1749-1759, 21470-21472`; `main.py:171-195` |
| `AE_SIMPLE_MODE_UNSUPPORTED` | calculation mode `simple` | ORG/EMPLOYER SETUP (policy mode) | org payroll policy | no | `resolver.py:200-208` |
| `AE_OUT_OF_SCOPE:<state>` | `work_state` (employee) contains "DIFC" or "ADGM" (case-insens.) | EMPLOYEE FACT + SPEC GAP (D8: own regimes, later spec) | employee `work_state`. NOTE `FE/utils/registrationRegions.js:76-79` offers "Dubai – DIFC" and "Abu Dhabi – ADGM" as selectable regions | yes: selectable but permanently blocked; no way to onboard DIFC/ADGM staff | `uae.py:32, 72-79`; `UAE_GAPS_AND_DECISIONS.md:21` |
| `AE_EMPLOYEE_FACT_MISSING:nationality_category` | value not in EXPATRIATE / UAE_NATIONAL / GCC_NATIONAL (blank on an existing employee) | EMPLOYEE FACT | form select (required) `countryFieldSpecs.js:604-608`; import column `Nationality category (AE)` | no (but old employees with no compliance_fields all block) | `uae.py:80-83`; `employee_validation.py:2182` |
| `AE_EMPLOYEE_FACT_MISSING:basic` / `hra` / `special_allowance` / `additional_compensation` / `overtime` | ctx value None or not numeric. `basic` has no default (None blocks) | EMPLOYEE FACT (salary structure from base fields / policy split) | CTC/basic/hra on employee form; split from org policy | no | `uae.py:52-58, 168-173` |
| `AE_EMPLOYEE_FACT_MISSING:pay_date` | no `pay_date` and no `period_end` | ORG/EMPLOYER SETUP (run dates) | run creation | no | `uae.py:162-165` |
| `AE_EMPLOYEE_FACT_MISSING:period` | period_start > period_end | ORG/EMPLOYER SETUP | run creation | no | `uae.py:94-100` |
| `AE_EMIRATI_MINIMUM_SALARY` | nationality UAE_NATIONAL AND pack row `ae_emirati_min_salary` exists AND its `effective_from` <= pay date AND `total_wage` (basic + hra + special + other allowance, excl. overtime) < `flat_amount`. If the row is ABSENT the check is silently skipped (no block) | PACK VALUE (threshold + start date) for the rule; EMPLOYEE FACT (wage) to clear it | pack row: Super Admin Rates tab. Seed 6000, effective 2026-07-01 (`uae_content.py:58-60`). Wage: employee form | no. Note the generic rate upsert has no effective_from field (`schemas.py:3414-3431`), so the 2026-07-01 date can't be changed there and a new row would have NULL date (always effective) | `uae.py:103-118, 176` |
| `AE_PART_TIME_EOS_NOT_SUPPORTED` | EXPATRIATE and `work_pattern` PART_TIME. Work pattern is `compliance_fields.work_pattern`, else derived from `employment_type` containing "PART" (form option "Part-time", `FE/service/employeeConstants.js:1`) | SPEC GAP (message: "has no formula in ZP-AE-ENG-001", AE-030; D9) | work_pattern select `countryFieldSpecs.js:633-635`; base Employment Type | yes: no setting makes a part-time expatriate calculable; the only way out is to relabel as full-time | `uae.py:84-85, 125-128`; `errors.py:30`; `UAE_GAPS_AND_DECISIONS.md:22, 40` |
| `AE_EMPLOYEE_FACT_MISSING:eos_regime` | EXPATRIATE (full-time) and `eos_regime` blank; or value not TRADITIONAL / SAVINGS_SCHEME | EMPLOYEE FACT | form select, shown for expats (`countryFieldSpecs.js:625-629`) | no | `uae.py:129-132, 148-150` |
| `AE_EMPLOYEE_FACT_MISSING:date_of_joining` | expat EOS and `ctx.date_of_joining` / facts missing or unparseable | EMPLOYEE FACT | base form "Date of Joining" (required column) | no | `uae.py:133, 61-69` |
| `AE_EMPLOYEE_FACT_MISSING:eos_unpaid_absence_days` | `facts.eos_unpaid_absence_days` present but not numeric | EMPLOYEE FACT (cumulative prior unpaid absence) | NOWHERE (not in `AEEmployeeValidation.FIELD_SPECS`; D7 says "derived from attendance") | yes: prior unpaid absence before the first run cannot be entered; silently 0 | `uae.py:134-138` |
| `AE_EMPLOYEE_FACT_MISSING:savings_enrollment_date` / `savings_enrollment_basic_wage` | `eos_regime == SAVINGS_SCHEME` and either missing/invalid | EMPLOYEE FACT | form fields shown when SAVINGS_SCHEME (`countryFieldSpecs.js:629-632`); server combination rule `employee_validation.py:2232-2234` | no | `uae.py:143-146` |
| `AE_GCC_RATES_NOT_CONFIGURED:<CC>` | GCC_NATIONAL and (`gcc_country` blank/unknown "?" OR no pack row `ae_gcc_<cc lower>` e.g. `ae_gcc_sa`) | PACK VALUE + SPEC GAP (spec §8 / AE-025 gives no values; D9; nothing seeded) | `gcc_country` on form (SA/KW/OM/BH/QA, `countryFieldSpecs.js:609-611`). Row: a Super Admin could type a custom Component Key `ae_gcc_sa` via the generic form (`RateFormModal.jsx:79`), but no value source exists | yes: values unavailable; also component-key free text + unit hazard (2.3) | `pension.py:55-62`; `uae_content.py:17-22` |
| `AE_EMPLOYEE_FACT_MISSING:pension_scheme` | UAE_NATIONAL with scheme not in GPSSA_LAW_7_1999 / GPSSA_LAW_57_2023 / ADPF_IN_SERVICE / ADPF_NEW_MEMBER (this includes `NONE` and `GCC_EXTENSION`) | EMPLOYEE FACT | form select (`countryFieldSpecs.js:612-619`) | no | `pension.py:64-68`; validation `employee_validation.py:2212-2213` |
| `AE_EMPLOYEE_FACT_MISSING:pension_contribution_salary` | UAE national or GCC national (any scheme path reaching `contribution_salary`) and field blank | EMPLOYEE FACT (authority salary; AE-019: never derived from wages) | form field shown ONLY when `pension_scheme` set and != NONE (`countryFieldSpecs.js:620-623`) | yes: for a GCC national with blank scheme the field is hidden and validation doesn't require it (`employee_validation.py:2214-2215` requires it only when scheme not in (None, NONE)), but the engine does. It blocks at calc | `pension.py:38-43, 70` |
| `AE_PENSION_SALARY_BELOW_MINIMUM` | scheme GPSSA_LAW_57_2023 and `pension_contribution_salary` < `ae_gpssa_law57_salary_min` (3000 seeded) | EMPLOYEE FACT (and PACK VALUE threshold) | employee field / pack row | no | `pension.py:71-76`; `uae_content.py:45-46` |
| `AE_RATE_MISSING:<key>` | a required pack row is absent or its needed field (employee/employer pct or flat_amount) is null. No default and no fallback (strict reader). Keys in 2.5 | PACK VALUE | Super Admin Rates tab | no (but unit hazard 2.3) | `params.py:15-36` |
| Government support | `government_support_eligible` YES and scheme GPSSA: applies `..._gov_support` (and for Law 57 `..._gov_support_limit`). Missing key blocks as AE_RATE_MISSING; non-eligible employees need no key | EMPLOYEE FACT (YES/NO flag) + PACK VALUE | form select shown for GPSSA schemes (`countryFieldSpecs.js:624-627`) | no | `pension.py:85-94` |
| Nothing for part-time / overtime source | overtime hours (`facts.overtime_hours`) is read by the engine but not collectable | EMPLOYEE FACT | NOWHERE (only triggers the min-rate breakdown) | minor | `uae.py:182-186` |

AE-18 (consistency check on the form side): validation also rejects `gcc_country` for non-GCC, scheme for expat, `eos_regime` for nationals, IBAN format (`employee_validation.py:2201-2237`), matching the FE mirror (`countryFieldSpecs.js:816-858`).

### 2.3 Unit hazard (needs owner check)
AE rows are stored as FRACTIONS (0.05 = 5%): `uae_content.py:11`, seed `scripts/seed_uae_canonical_pack.py:32, 71-72`, engine multiplies directly (`pension.py:82-83`, `gratuity.py:187`). The Super Admin rate form takes PERCENTAGES and only converts for `FRACTION_RATE_COUNTRIES = ["PR","BS","BB","KY","DO","GY","JM"]` (`FE/components/jurisdiction/constants.js:47`; `RateFormModal.jsx:11-13, 93`). AE is not in that list. So typing "5" for a UAE pension rate stores 5 (500%), and existing 0.05 rows display as "0.05%". The backend upsert comment says plain percent is stored (`service.py:8445-8451`). Not run, code reading only.

### 2.4 Preview vs real-run behaviour (AE)
- Preview: per-employee blocked row via `_preview_failure_row` (`service.py:21375-21402`, caller `22136-22146`), except MX.
- Real run (`generate_payslips_for_run`): the `except MissingComplianceConfigurationError` re-raises for every country except MX (`service.py:29101-29110`), so one blocked AE employee aborts the whole run with HTTP 400 `MISSING_COMPLIANCE_CONFIGURATION` (`main.py:171-195`). FR (and DE) instead produce a FAILED payslip row and continue (`service.py:29125-29150`). I did not run it.

### 2.5 Every pack key the AE engine reads (exact names; `params.py` readers: `pct(key, side)`, `amount(key)` = flat_amount, `optional_amount`, `has`)

Always (every AE employee): `ae_final_settlement_days` (amt; `uae.py:193`).
Optional (absent = check skipped): `ae_emirati_min_salary` (amt + `effective_from`; only UAE nationals; `uae.py:106-112`).
Pension (`pension.py:24-30, 62-101`):
- GPSSA Law 7: `ae_gpssa_law7` (employee + employer pct), `ae_gpssa_law7_salary_max` (amt), `ae_gpssa_law7_gov_support` (employer pct, only if eligible).
- GPSSA Law 57: `ae_gpssa_law57` (ee + er pct), `ae_gpssa_law57_salary_max`, `ae_gpssa_law57_salary_min`, `ae_gpssa_law57_gov_support` (er pct, if eligible), `ae_gpssa_law57_gov_support_limit` (amt, if eligible).
- ADPF in-service: `ae_adpf_in_service` (ee + er pct), `ae_adpf_in_service_salary_max`.
- ADPF new member: `ae_adpf_new` (ee + er pct), `ae_adpf_new_salary_max`.
- GCC nationals: `ae_gcc_<cc>` with cc in `sa kw om bh qa` lower-case (ee + er pct; required), `ae_gcc_<cc>_salary_max` (amt; optional). NOT in the seed.
Traditional end-of-service, expat full-time (`gratuity.py:142-156`): `ae_eos_min_service_years`, `ae_eos_band_years`, `ae_eos_days_first_band`, `ae_eos_days_after_band`, `ae_eos_day_divisor`, `ae_eos_cap_months_wage` (all amt).
Savings scheme (`gratuity.py:181-197`): `ae_eos_savings_band_years` (amt), `ae_eos_savings_up_to_band` / `ae_eos_savings_over_band` (employer pct), plus all six traditional keys above (for the frozen legacy gratuity).
Overtime breakdown, only when overtime pay > 0 or `overtime_hours` set (`overtime.py:17-29`): `ae_eos_day_divisor`, `ae_ot_hours_per_day` (amt), `ae_ot_ordinary`, `ae_ot_night`, `ae_ot_rest_day` (each read from the EMPLOYEE pct side).
Seed catalog: `uae_content.py:33-91` (27 rows).
Employee facts vs pack rows: nationality, scheme, contribution salary, support flag, eos regime, savings date/wage, work pattern, work_state, gcc_country, date_of_joining, wages = EMPLOYEE FACT. Everything else above = PACK VALUE.

### 2.6 What the AE employee form / import template collects
`countryFieldSpecs.js:603-645` / `employee_validation.py:2178-2194`; import headers are "<label> (AE)" (`countryFieldSpecs.js:731-733`, `employeeImportTemplate.js:124`).
Collects: `nationality_category` (required), `gcc_country`, `pension_scheme`, `pension_contribution_salary`, `government_support_eligible`, `eos_regime`, `savings_enrollment_date`, `savings_enrollment_basic_wage`, `work_pattern`, `emirates_id` (784 + 12 digits, masked), `iban` (AE + 21 digits, mod-97). Base columns: id, name, email, phone, department, designation, employment type, status, joining date, CTC, bank name/account/holder/branch.
Does NOT collect: prior unpaid-absence days (`eos_unpaid_absence_days`, read by engine), overtime hours (`overtime_hours`), any WPS identifier (labour card/personal number/MOHRE person code, routing code), visa/residency, contract end / termination date, basic vs allowance structure beyond CTC (uses policy split), department region for DIFC/ADGM other than `work_state`. The AE template sample row has no sample values for any AE field (`COMPLIANCE_SAMPLE_VALUES`, `employeeImportTemplate.js:77-115` has no AE keys), and the only value filled, `iban`, is the German sample, which fails the AE pattern.

## 3. UI label leaks

| what | where | AE | FR |
|---|---|---|---|
| Income-tax label default | `FE/utils/jurisdictionLabels.js:191-193` | "Salaries Tax (not withheld)" (the HK term; AE is in `NO_PAYROLL_INCOME_TAX`, line 73; only SA gets its own text). Used as the income-tax column header in the run table (`FE/modules/payroll/PayRollRuns/RunsTable.jsx:146`) | FR has no entry in `INCOME_TAX_LABELS` (lines 10-62), so it falls to `"TDS"` (line 193). `getIncomeTaxLines` returns `[["TDS", 0]]` (line 177). FR PAS rides in `fr_employee_total`, not `tds` (`standard.py:334`), so the TDS column shows 0 and PAS is hidden inside "Other deductions" in the review screen (`reviewDeductions.js:63-71`) |
| Hong Kong paragraph on payslip | `FE/modules/payroll/PaySlips/PayslipStub.jsx:496-503` | shown for every `noPayrollIncomeTax` country: AE (and SA) payslips read "No Salaries Tax is withheld... Hong Kong Salaries Tax is assessed by the Inland Revenue Department" | n/a |
| Employee pension default | `jurisdictionLabels.js:209`, map `:119-133` | AE absent, so `employeePension` = "Workplace Pension" (UK term) | FR absent: "Workplace Pension" (FR engine has no employee_pension line, so low impact) |
| Employer pension / payroll tax / ESI / PF / social security defaults | `jurisdictionLabels.js:195-203` | AE absent from all maps, so employer pension = "Employer Pension", end-of-service (carried on `employer_payroll_tax`) = "Employer Payroll Tax" (backend field label overrides exist for the report picker only, `service.py:10945-10950`); `esi` = "Employee State Insurance (ESI)", `pf` = "Provident Fund (PF)" if ever shown | same India defaults |
| Review-screen deduction columns | `FE/service/payrollService.js:1465-1506` (`CONTRIBUTION_COLUMNS_BY_COUNTRY` keys: IN, US, UK, AU, DE, CA only) | no AE entry: generic columns via `reviewDeductions.js:18-28, 51-55` (AE pension column labelled "Workplace Pension") | no FR entry: everything lands in "Other deductions" (`reviewDeductions.js:68-71`) |
| Identity field | `jurisdictionLabels.js:259-293` (`IDENTITY_FIELD`) | no AE entry: falls to IN ("PAN", always blank) instead of Emirates ID (`getIdentityField`, line 296-300) | no FR entry: "PAN" instead of NIR |
| Tax-id label / state note | `jurisdictionLabels.js:217-231, 236-248` | AE and FR absent: generic "Tax Registration Number" / "Statutory deductions can vary by state/province." | same |
| Backend payslip PDF / totals | `BE/service.py:36664-36684, 36757-36787, 41472-41522` | `income_tax_labels` has no AE (tds is 0 for AE so the line is dropped, `v > 0`), `other_labels` has no AE, so AE employee pension prints "Workplace Pension" (`service.py:36786`) | `income_tax_labels` has FR = "Prélèvement à la Source" (`service.py:36672, 41476`) but FR `tds` is 0 so it never prints PAS |
| Payslip item catalogs | `service.py:10609-10640, 10914-10918, 10945-10950` | AE has proper report-field labels | FR has its own FR snapshot catalog (`service.py:10409-10430`) |

## 4. Currency symbol production
- Formatter: `FE/utils/currency.js:130-149` (`formatCurrency`), symbol from `CURRENCY_MASTER[code].symbol` (`currency.js:98-107`), digits via `Intl.NumberFormat(locale-u-nu-latn)` (`currency.js:115-128`).
- AE: `JURISDICTION_TO_CURRENCY.AE = "AED"` (`currency.js:2`). AED entry at `currency.js:32`: symbol `'\u062F.\u0625'` (the Arabic "د.إ"), locale `ar-AE`. The "before" branch only inserts a space when the symbol ends in an ASCII letter (`currency.js:145-148`), so output is `د.إ1,250.00` with Latin digits and no gap (bidi-mixed).
- FR: not in `JURISDICTION_TO_CURRENCY` (lines 1-12; BE and PL are, FR isn't). It resolves through `getCurrencyForCountry` fallback (`currency.js:80-88`, country-name map `:17`) to `EUR`, symbol "€" and locale `de-DE` (`currency.js:41`), so France amounts group as German style (e.g. "€1.250,00"), not fr-FR. Not run, from reading.

## 5. Open questions
1. Are the PAS write route retirement and the empty-principal entry intentional for FR pre-launch, or should a tenant `/api/payroll/france/pas-rates` route exist? Code shows no org path; the runbook contradicts the code (JIT cannot unblock it).
2. Does an AE (or FR) pack exist and is it Active in prod? I did not query any DB. The runbook says prod has active `FR-PAYROLL-2026` with 152 rates, 0 grid rows, 0 PAS rows (`FRANCE_PAS_DATA_RUNBOOK.md:76`). Unverified.
3. Where does an employee's `work_state` get set for AE (form field and the options)? `registrationRegions.js:76-79` lists DIFC/ADGM, but I did not trace the employee form's state selector.
4. Are unspecced `compliance_fields` keys (FR `cadre`, `short_contract`, `apprentice`, `idcc_minimum`, `social_coverage`; AE `eos_unpaid_absence_days`, `overtime_hours`) dropped on every write path? I only confirmed `validate()` returns spec keys only. A direct/API write path might keep them.
5. Is the AE real-run abort-on-one-block (2.4) the intended behaviour? Read from code only, not executed.
6. Org screen / policy for `calculation_mode` (FR/AE simple-mode blocks): control not traced.
7. ZP-FR-ENG-001 / ZP-AE-ENG-001 full text is not in the repo, so "SPEC GAP" labels rely on code messages and `docs/uae`. The FR Alsace-Moselle and coverage exclusions rely on code comments (`france.py:435-442`).
8. Employer-profile fields appear in the engine only via `effectif_state` fallback; I did not find any engine use of IDCC status, so IDCC minimum remains unfed.


---

# Appendix B — MX + NZ full inventory

# MX and NZ requirements inventory (read-only)

Repo: d:\zoiko_payroll_platform\Zoiko-payroll-platform. Paths below are relative to backend/app/modules/payroll/ (BE) or frontend/src/ (FE) unless absolute.
Categories: EMPLOYEE FACT | ORG/EMPLOYER SETUP | PACK VALUE | PACK STATUS/GATE | SPEC GAP.
Both countries are fail-closed (no hard-coded statutory fallback). Spec .docx NOT read; sources are code, plan sections and docs.

## 1. MEXICO

### 1.0 Block mechanics
- Blocks: MexicoCalculationBlockedError (MXBlock), MexicoActionRefusedError (MXRefuse). Both subclass MissingComplianceConfigurationError -> HTTP 400 MISSING_COMPLIANCE_CONFIGURATION (backend/app/main.py:171-195).
- Preflight (engine/jurisdictions/mexico/preflight.py) collects all reasons into one MX_PREFLIGHT_BLOCKED (reasons=[(code,msg)]).
- Dormancy: MX_DORMANT unless MX_TENANT_ONBOARDING_ENABLED is on AND (registry AVAILABLE or org has active pilot grant) (mexico_dormancy.py:44-46, :52, :107).

### 1.1 Table: engine/preview blocks
| code | trigger | category | enter today | gap? | source |
|---|---|---|---|---|---|
| MX_DORMANT | flag off, or registry not AVAILABLE and no pilot grant | PACK STATUS/GATE | Super Admin (registry transition needs G1-G8 signed, Q9, identity key); registry PLANNED today | gap: no gate signed | mexico_run_service.py:106; mexico_service.py:240-251,:317; GAP_REGISTER C20 |
| MX_ORG_NOT_MEXICAN / MX_RUN_ORG_MISMATCH / MX_RUN_TYPE_UNKNOWN | org country not MX; run org differs; unknown run type | ORG/EMPLOYER SETUP | org admin (org country) | no | mexico_run_service.py:111,:113,:116 |
| MX_PAY_DATE_MISSING | no pay_date on run | ORG/EMPLOYER SETUP (run input) | run form | no | mexico_run_service.py:488,:492; engine period.py:56 |
| MX_NO_ACTIVE_PACK | no Active national pack in window (raised with no org id) | PACK STATUS/GATE | nobody (pack is Draft; see 1.4) | GAP | mexico_run_service.py:499; mexico_content.py PACK_STATUS="Draft" |
| MX_PROFILE_MISSING | no effective-dated statutory profile row for employee | EMPLOYEE FACT | org admin, MexicoStatutoryProfilePanel (EmployeeDetailPanel.jsx:805); NOT in form/import | gap for import path | mexico_run_service.py:231; preflight.py |
| MX_DAILY_SALARY_MISSING | mx_daily_salary absent | EMPLOYEE FACT | profile panel only; CTC import not mapped | gap for import | preflight.py; sbc.py:104 |
| MX_SENIORITY_DATE_MISSING / _INVALID | mx_seniority_date absent/bad | EMPLOYEE FACT | profile panel only | gap for import | sbc.py:52,:54 |
| MX_STATE_UNSUPPORTED | mx_work_state not in MX_ISN_STATES_IN_SCOPE=("CDMX",) | EMPLOYEE FACT + SPEC GAP (only CDMX in scope) | profile panel | other states: SPEC GAP | isn.py:25,:27,:33; mexico_content.py:39 |
| MX_ISN_PACK_NOT_ACTIVE | per-state ISN pack not Active | PACK STATUS/GATE | nobody (code release + verify) | GAP | isn.py:35; mexico_employer_service.py:658; mexico_run_service.py:292 |
| MX_NO_REGISTRATION | no ACTIVE, in-force IMSS registration | ORG/EMPLOYER SETUP | org admin, createMxImssRegistration (MXEmployerPanels, payrollService) ; second admin D-28 | no (needs 2 admins) | mexico_run_service.py:235; mexico_employer_service.py:422 |
| MX_NO_RISK_PREMIUM (variants: missing, not ACTIVE, other registration, segment gap, invalid rate) | no ACTIVE premium covering whole period; not for special runs | ORG/EMPLOYER SETUP | org admin creates, second org admin approves, but approval needs MX_RISK_PREMIUM_PERIOD + mx_risk_premium_min/max_pct in an Active national pack | GAP while pack is Draft | imss.py:57-72; mexico_run_service.py:244; mexico_employer_service.py:558,:589 |
| MX_LABOR_POLICY_MISSING / _INCOMPLETE / _BELOW_FLOOR / MX_LABOR_POLICY_FLOOR_NOT_PASS | no active labour policy, or floor check not PASS | ORG/EMPLOYER SETUP | org admin createMxLaborPolicy (:252) but activation needs floor PASS, and check_floors returns BLOCKED_CONTENT with no Active pack | GAP (circular on pack) | mexico_run_service.py:253,:514; mexico_employer_service.py:768,:979; sbc.py:65,:70; labor.py:82,:84,:152 |
| MX_SALARY_DAYS_CONVENTION_UNSET | labour policy lacks CALENDAR/FIXED convention | ORG/EMPLOYER SETUP | org admin (labour policy) | no | mexico_run_service.py:192 |
| MX_SALARY_DAYS_PARTIAL_PERIOD | partial period with fixed-days convention (D-19 related) | SPEC GAP | nobody | GAP | mexico_run_service.py:532; decision_rules.py:66 |
| MX_MIN_WAGE_ZONE_UNRESOLVED | municipality/state missing so zone unresolved. Zone derives from MX_ZLFN_MUNICIPALITIES; text mismatch silently gives GENERAL | EMPLOYEE FACT | profile panel (mx_work_municipality) | no | sbc.py:127; labor.py:48; ceav.py:36; mexico_employer_service.py:333 |
| MX_PAY_FREQUENCY_MAPPING_MISSING | mx_pay_frequency_code not mapped. Mapped: 02,04,05,10. Unmapped: 01 (D-02), 03,06,07,08,09,99 | EMPLOYEE FACT + SPEC GAP | profile panel; D-02 undecided | GAP for 01 Diario | mexico_run_service.py:165,:174; mexico_content.py:1138-1143; DECISIONS_PENDING D-02 |
| MX_PAY_FREQUENCY_MISMATCH / MX_PERIOD_UNSUPPORTED / MX_PERIOD_INVALID / MX_PERIOD_MISSING | run period vs employee frequency | EMPLOYEE FACT | profile panel | no | mexico_run_service.py:177,:179; period.py:34-114 |
| MX_VARIABLE_OPENING_BALANCE_MISSING | salary_type != "FIXED" (blank counts as VARIABLE) and no opening accumulator | EMPLOYEE FACT | recordMxOpeningBalance API exists (mexico_org_router.py:366) but NO JSX caller (payrollService.js:2715) | GAP (no UI) | mexico_run_service.py:354,:366; sbc.py:81,:87 |
| MX_SBC_BELOW_MINIMUM / MX_SBC_FIXED_RULE_* / MX_SBC_MIN_RULE_MISSING / MX_SBC_FIXED_FREQUENCY_MISSING | SBC rule row missing/invalid or SBC under minimum | PACK VALUE | nobody in UI (rows seeded by code release) | GAP | sbc.py:114,:120,:136,:139; decision_rules.py:36,:45,:55; service.py:8299-8310 |
| MX_ROUNDING_RULE_MISSING / _INVALID (D-01) | rounding rule absent; first blocker for every MX calc | PACK VALUE + SPEC GAP (decision) | nobody until D-01 answered; decision overlays the pack row | GAP | rounding.py:36,:43,:49; mexico_service.py:348-369; MEXICO_COMPLETION_REPORT.md:5 |
| MX_CONTENT_MISSING / _INVALID, MX_ISR_BELOW_TARIFF, ISR content | tariff/content rows absent | PACK VALUE | nobody in UI | GAP | content.py; isr.py:25,:27,:33 |
| MX_CEAV_BAND_GAP, MX_CEAV_LOWEST_BAND_PENDING_G2 | CEAV band gap; ZLFN band 1 with D-03 unanswered | PACK VALUE / SPEC GAP | nobody | GAP | ceav.py:49,:58 |
| MX_SUBSIDY_* , MX_MONTH_TO_DATE_MISSING/INVALID | subsidy cap/remainder rule missing; month-to-date missing | PACK VALUE / EMPLOYEE FACT (MTD) | rules: nobody; MTD: system | GAP for rules | subsidy.py:36-85 |
| MX_BELOW_MINIMUM_WAGE, MX_WORKWEEK_ABOVE_MAXIMUM | daily wage under zone minimum; workweek over max | EMPLOYEE FACT | profile panel | no | labor.py:54,:63 |
| MX_HOURLY_RATE_RULE_MISSING (D-17), MX_HOURLY_RATE_FIGURE_MISSING, MX_RULE_UNRECOGNISED, MX_WORKDAY_TYPE_UNSUPPORTED, MX_OVERTIME_RULES_MISSING, MX_HOURS_INVALID, MX_REST_DAY_CONTENT_MISSING | overtime/hours paths. mx_workday_type_code needed only with overtime hours | PACK VALUE + EMPLOYEE FACT (hours) | hours recording recordMxHours has no JSX caller (payrollService.js:2713) | GAP (no UI; D-17 undecided) | labor.py:96-170 |
| MX_CLASSIFICATION_MISSING / NOT_IN_FORCE / UNSUPPORTED, MX_EXEMPTION_RULE_*, MX_EARNING_INVALID | MX_SALARY and every allowance:{key} need an in-force earning classification | ORG/EMPLOYER SETUP (really Super Admin) | Super Admin only (mexico_router.py:293-311); no org-admin route; no canonical classification seeded | GAP (GAP_REGISTER B20) | classification.py; mexico_run_service.py:263 |
| MX_INFONAVIT_* | notice overlap/invalid/method unsupported/partial period; fixed-amount basis BLOCKED-ON-SOURCE | EMPLOYEE FACT + SPEC GAP | credit notice entry in org UI (exact form not verified); fixed amount: nobody | GAP for fixed amount | infonavit.py:73,:79,:84,:125,:130,:136,:140 |
| MX_GROSS_MISMATCH, MX_SPECIAL_PAY_RULE_INVALID | gross reconciliation; special pay rule invalid | PACK VALUE | nobody | GAP | engine/countries/mexico.py:88,:106,:142 |
| MX_IDENTIFIER_MISMATCH | only if mx_identifier_validation_status == "MISMATCH". Nothing writes MISMATCH (only FORMAT_ONLY/None) | EMPLOYEE FACT | unreachable | dead code | mexico_employee_service.py:120 |
| MX_ABSENCE_RULES_MISSING, MX_SEGMENT_CONTENT_MISSING | period content rows missing | PACK VALUE | nobody | GAP | period.py:101,:117 |
| MX_EMPLOYEE_TERMINATED | employee terminated for period | EMPLOYEE FACT | employee status | no | mexico_run_service.py:524 |
| Special-run families: MX_SPECIAL_PAY_*, MX_AGUINALDO_*, MX_ISN_SPECIAL_PAY_*, MX_TERMINATION_*, MX_FINIQUITO_*, MX_PTU_*, MX_ANNUAL_ADJUSTMENT_*, MX_FINIQUITO_TERMINATION_MISSING, MX_PTU_CYCLE_NOT_APPROVED | special runs only, not ordinary preview | PACK VALUE / EMPLOYEE FACT | mixed; rules nobody | GAP for rules | special_pay.py; termination.py; ptu.py; annual_adjustment.py; mexico_run_service.py:711,:783 |
| Action refusals (MXRefuse, not engine): MX_NSS_MISSING, MX_CLABE_MISSING, MX_CLABE_CHANGED, MX_ISN_REGISTRATION_MISSING, MX_PAC_NOT_CONFIGURED, MX_PILOT_*, MX_CFDI_*, MX_CSD_*, MX_SUA_*, MX_AUTHORITY_*, MX_JOURNAL_*, MX_TRANSFER_*, MX_COPY_*, MX_FOUR_EYES_REQUIRED | downstream filing/payment/CFDI actions; NSS/CLABE are on the employee form (countryFieldSpecs.js:534-543) | EMPLOYEE FACT / ORG | form (NSS required, CLABE optional) | CLABE optional yet payments refuse without it | mexico_imss_service.py:224; mexico_payment_service.py:144,:290; mexico_filing_service.py:589 |

Preflight does NOT check RFC/CURP/NSS presence; profile_values requires them before a profile can be created (mexico_employee_service.py:125).

### 1.2 Answers
1. Employee facts needed by engine: mx_daily_salary, mx_seniority_date, mx_work_state (CDMX only), mx_work_municipality, mx_pay_frequency_code, mx_salary_type (non-FIXED needs opening balance), mx_imss_registration_id; mx_workday_type_code only with overtime. mx_professional_min_code optional. Contract type, regime type, job risk, receiver fiscal regime, postal code are CFDI-only. The employee form/import collects only rfc, curp, nss (required) and clabe (optional) (countryFieldSpecs.js:534-543). Everything else is entered by an org admin in MexicoStatutoryProfilePanel.jsx (SECTIONS :24-48).
2. Org/employer facts: employer, establishment, IMSS registration (registro patronal, risk class, fraction), risk premium (four-eyes, March period rule), labour policy (floor PASS needed), ISN registration (engine reads only the state pack). Second org admin required for several (D-28).
3. Pack: needs Active national pack (jurisdiction_state NULL, tax, in window) plus Active per-state ISN pack. Status today: Draft (mexico_content.py PACK_STATUS), Mexico dormant in prod (MEXICO_FINAL_MILE_REPORT.md:13; GAP_REGISTER header "cannot run a single real payroll today"). Keeping it from Active: activation_checks need exact content, evidence rows each linked to a hashed source, sources_verified (all VERIFIED, not archive copies, C2), g1_review by a non-activator, pack-bound golden PASS; golden dir tests/fixtures/mx_golden/ has 0 vectors (B21); D-01/D-02/D-03/D-17/D-19 unanswered (DECISIONS_PENDING.md); registry PLANNED, no gate SIGNED (C20) (mexico_service.py:616-681). MX statutory rows cannot be edited in UI (service.py:8299-8310); they come from a code release (scripts/seed_mexico_canonical_packs.py) then verify_mexico_sources.py compare.
4. After the Bug 9 fix, the import template builds for MX (employeeImportTemplate.js) with base columns plus RFC/CURP/NSS/CLABE. An imported MX employee still has NO statutory profile (EmployeeBulkImportModal.jsx:204-214 sets only complianceFields): first block MX_PROFILE_MISSING; missing daily salary (CTC not mapped), seniority date, work state/municipality, pay-frequency code, salary type, IMSS registration, establishment, workday code. Also MX employee creation is itself dormant-gated (employee_validation.py:2432-2446 _dormant_strategy; MXEmployeeValidation :1572-1611).
5. Preview: ANY MX block refuses the WHOLE preview with HTTP 400, at the first blocked employee (service.py:21757-21785, :21986-21993, :22134-22143). GUARD_CODES (MX_DORMANT, MX_ORG_NOT_MEXICAN, MX_RUN_ORG_MISMATCH, MX_RUN_TYPE_UNKNOWN, MX_PAY_DATE_MISSING; mexico_run_service.py:44) re-raise raw; others go through preview_block naming the employee and all reasons. Why: the shared preview response has no blocked-row shape and zero rows would fabricate figures (OOS-9). Real run generation is the opposite: non-guard blocks give a per-employee FAILED sentinel item plus PayrollMxPreflightException BLOCK rows and the loop continues (service.py:29102-29130); guard codes abort. Approval: MX_PREFLIGHT_BLOCKED, MX_WARNINGS_UNACKNOWLEDGED, MX_PAYSLIP_STALE; MX_RUN_NOT_SUPPORTED still refuses AUTHORIZED/PAID/CLOSED (mexico_run_service.py:1148-1154). Preview silently excludes non-ACTIVE employees and DOJ after period start (service.py:21476-21483). Real generation also applies the country-entitlement gate (billing/jurisdiction_entitlement.py:463).
Note: preview_block's comment says it raises an HTTPException; it actually raises MXBlock (400 via global handler).

## 2. NEW ZEALAND

### 2.0 Mechanics
Blocks: NZCalculationBlockedError via NzPack.block(); keyed codes like NZ_TABLE_EMPTY:paye_main_method. NZ exception codes (not blocks) stop approval: NZ_MIN_WAGE_FAIL, NZ_MIN_WAGE_UNDETERMINABLE, NZ_CS_SHORTFALL. Paths relative to BE (engine/countries/new_zealand.py, engine/jurisdictions/new_zealand/*).

### 2.1 Table
| code | trigger | category | enter today | gap? | source |
|---|---|---|---|---|---|
| NZ_EMPLOYER_PROFILE_MISSING | no ACTIVE employer profile | ORG/EMPLOYER SETUP | org admin NZComplianceCentreTab.jsx:53-135; second-person approval | no | engine/countries/new_zealand.py:53-61; new_zealand_service.py:536-586,:1117 |
| NZ_TAX_PROFILE_MISSING / NZ_PROFILE_NOT_ACTIVE:<name> | no approved tax profile / kiwisaver profile not active | EMPLOYEE FACT | org admin NewZealandStatutoryProfilePanel.jsx (EmployeeDetailPanel.jsx:820); NOT in form/import | gap for import | new_zealand.py:53-61; kiwisaver.py:51 |
| NZ_PAY_DATE_MISSING | no pay date. Raises BadRequestException in calc_inputs, so aborts WHOLE preview | ORG (run input) | run form | no | new_zealand_service.py:1251-1257 |
| NZ_FREQUENCY_UNSUPPORTED | frequency not weekly/fortnightly/four-weekly/monthly | EMPLOYEE FACT | NOWHERE: PayrollEmployee.pay_frequency (models.py:448) defaults "Monthly", no form or schema field | GAP (effectively always Monthly; weekly/fortnightly cannot be entered) | new_zealand.py:64-84 |
| NZ_CURRENCY_UNSUPPORTED, NZ_PAYMENT_KIND_UNSUPPORTED | currency not NZD; unsupported payment kind | ORG / SPEC GAP | org currency | no | new_zealand.py:64-84 |
| NZ_NON_RESIDENT_UNSUPPORTED | residency not RESIDENT (DB default RESIDENT) | EMPLOYEE FACT + SPEC GAP | tax profile panel | non-residents: SPEC GAP | new_zealand.py:64-84 |
| NZ_TAX_CODE_UNSUPPORTED / NZ_TAX_CODE_REFUSED:<code> | code unknown, or CAE/EDW/NSW/WT | EMPLOYEE FACT / SPEC GAP | tax profile panel | CAE/EDW/NSW/WT unsupported | paye.py:44,:46 |
| IRD state MISSING/INVALID needs ND code and tax_code_source=NO_NOTIFICATION | IRD number state vs code | EMPLOYEE FACT | panel plus vault IRD field NZIrdNumberField (panel line 155); IRD vault-only (employee_validation.py:2356-2378) | no | paye.py:49,:51 |
| NZ_STC_OUT_OF_WINDOW | special tax code outside certificate window; needs cert ref, rate, start | EMPLOYEE FACT | tax profile panel | no | paye.py:102; new_zealand_service.py:619-683 |
| NZ_TABLE_EMPTY:paye_main_method, NZ_ROW_MISSING (method, secondary, ND, IETC) | authority tables empty. Shipped pack has NO paye_main_method rows, so every M/ME employee blocks | PACK VALUE | Super Admin via NZAuthorityTablesTab.jsx (addNzTableRow; registered newZealandComplianceConfig.jsx:36); needs IRD source values | gap: values not sourced | paye.py:79,:90,:124,:129,:132; pack.py:136,:182,:194; new_zealand_content.py:487-512 |
| NZ_ROUNDING_PENDING:<key> | rounding row pending | PACK VALUE | Super Admin | open | pack.py:165 |
| NZ_KS_RATE_UNSUPPORTED | employee rate not in 3.5/4/6/8/10 | EMPLOYEE FACT | KiwiSaver election in panel | no | kiwisaver.py:67,:80 |
| NZ_KS_AGE_UNKNOWN | CONTRIBUTING member without date of birth | EMPLOYEE FACT | DOB on EmployeeForm.jsx:30/:287; NOT in import COLUMN_MAP | gap for import | kiwisaver.py:84 |
| NZ_KS_EMPLOYER_RATE_BELOW_MINIMUM | employer rate under 3.5% | EMPLOYEE FACT (election) / PACK | panel | no | kiwisaver.py:94 |
| NZ_KS_SUSPENSION_UNEVIDENCED, NZ_KS_PAYE_ALTERNATIVE_UNSUPPORTED | suspension w/o evidence; unsupported alternative | EMPLOYEE FACT / SPEC GAP | panel | no | kiwisaver.py:53,:62 |
| (no election) | NOT_MEMBER with zero deduction, NO block; contradicts "a zero deduction is never inferred" (NZ-009) | EMPLOYEE FACT | panel | silent; policy question | kiwisaver.py |
| NZ_ESCT_RATE_UNRESOLVED | contributing member aged 16-65 without ESCT rate/basis/basis amount, basis unrecognised, or stored rate != band rate | EMPLOYEE FACT | panel (ESCT fields in KiwiSaver election) | no | esct.py:31,:33,:36 |
| NZ_SL_CERTIFICATE_INVALID | student loan certificate invalid (SL flag comes from tax code suffix "M SL") | EMPLOYEE FACT | panel | no | student_loan.py:38,:40 |
| NZ_ACC_ACCUMULATOR_MISSING | ACC earner accumulator absent; service supplies zeros when a pack is in force | PACK STATUS/GATE (effectively) | n/a | fires only with no pack | acc_earner_levy.py:33; new_zealand_service.py:1139-1154 |
| NZ_CS_NOTICE_INVALID / NZ_CS_VARIATION_CODE_MISSING / protected-net row | child support notice or tables | EMPLOYEE FACT / PACK VALUE | panel notices (NZNoticeSection); cs_variation_codes: Super Admin | tables empty | child_support.py:46,:59,:65,:78 |
| NZ_EARNING_CLASS_REVIEW / _MISSING, NZ_COMPONENTS_INVALID, NZ_LUMP_SUM_* | seeded classes are REVIEW except _DECIDED. ctx.nz_components never populated, so OTHER_EARNINGS = gross - basic - overtime; any HRA/allowance/additional pay triggers NZ_EARNING_CLASS_REVIEW:PAYE:OTHER_EARNINGS. BONUS/LUMP_SUM use lump-sum path | PACK VALUE + SPEC GAP | Super Admin on authority tables | GAP | components.py:34-98; new_zealand_content.py:532-555; new_zealand.py:104-153 |
| NZ_ROW_MISSING:lump_sum_method, NZ_EXTRA_PAY_HISTORY_MISSING, NZ_ADVANCE_METHOD_INVALID | extra pay | PACK VALUE / EMPLOYEE FACT | Super Admin; history: panel opening balances | open | extra_pay.py:49-120 |
| NZ_PRECEDENCE_PENDING | deduction precedence not decided | SPEC GAP | nobody | GAP | deduction_precedence.py:32-37 |
| NZ_NEGATIVE_NET | net negative | EMPLOYEE FACT | n/a | no | new_zealand.py:206 |
| Leave/final pay: NZ_HOL_GROSS_UNREVIEWED, NZ_LEAVE_EVIDENCE_MISSING:*, NZ_PAYG_NOT_ELIGIBLE, NZ_CASHUP_LIMIT, NZ_LEAVE_TYPE_UNSUPPORTED | holiday-pay facts | EMPLOYEE FACT / PACK VALUE | panel work pattern/opening balances; holiday tables Super Admin | holiday_pay_advance_method, public_holidays tables empty | leave_pay.py; holidays_act.py |
| Approval-only: NZ_MIN_WAGE_FAIL / _UNDETERMINABLE, NZ_CS_SHORTFALL (exceptions); NZ_NO_PACK_IN_FORCE, NZ_SNAPSHOT_MISSING, NZ_EMPLOYER_NOT_VERIFIED, NZ_REMITTANCE_CLASS_MISMATCH, NZ_LEAVE_PAY_UNCALCULATED, NZ_FINAL_PAY_OPEN; fingerprint mismatch | stops approval, not preview | mixed | employer verify: org admin | no | minimum_wage.py; new_zealand_service.py:1382-1425 |
| NZ_PACK_UNSIGNED, NZ_ENGINE_NOT_BUILT | defined, never raised | n/a | n/a | dead codes | engine/jurisdictions/new_zealand/errors.py |

### 2.2 Answers
- Tax code, IRD state, STC, SL certificate, residency, min-wage category, KiwiSaver (rate/opt-out/employer rate/ESCT), work pattern, notices, opening balances, IRD number: all in NewZealandStatutoryProfilePanel (org admin, second-person approval for employer, tax profile, KiwiSaver election). Form/import collect NONE: NZ FIELD_SPECS = {} (employee_validation.py:2356-2378) and countryFieldSpecs.js:708 `NZ: []`. DOB is on the form but not in import.
- Pay frequency: no UI (see table). Secondary-tax flag: expressed via tax code (SB/S/SH/ST/SA); no separate flag found. ACC employer classification is not used by the engine; ACC earner levy runs from pack with zero accumulators.
- Org facts: employer profile, verify, employer IRD number, ACC classification unit (NZComplianceCentreTab.jsx:53-135).
- Pack: new_zealand_content.py:73 PACK_STATUS="Draft", NZ_2026_27 at :78. nz_pack_activation_refusal is structural only (:258). Empty tables: paye_main_method, paye_secondary_rates, paye_nd_rate, ietc_parameters, cs_variation_codes, lump_sum_method, holiday_pay_advance_method, ird_official_examples, public_holidays (acc_employer_classifications is employer content). NZ pack rows are not editable except via authority tables UI (service.py:8312-8320). GATE_REMOVAL.md:16 (PLANNED registry blocks registration), :32 (PAYE and lump-sum tables still blocked), :43-44 (rollout steps).
- Preview vs run: preview turns an NZ block into a per-employee blocked row via _preview_failure_row (service.py:22136-22145, :21365); missing pay_date aborts all. Run generation re-raises non-MX MissingComplianceConfigurationError at service.py:29108, so one NZ block aborts the generate call (per code read; no later NZ handler read).

## 3. UI label leaks
- FE utils/jurisdictionLabels.js getPayrollLabels :188-212 defaults for MX and NZ: :195 "Provident Fund (PF)", :196 "Employee State Insurance (ESI)", :197 "Employer PF", :198 "Employer ESI", :208 "Professional Tax", :209 "Workplace Pension" (UK), :210 "National Insurance" (UK); :202 "Employer Pension" is generic (KiwiSaver unnamed).
- FE utils/jurisdictionLabels.js IDENTITY_FIELD (:259): MX :295 fine; NO NZ entry, fallback :300 `IDENTITY_FIELD[c] || IDENTITY_FIELD.IN` shows India's PAN for NZ.
- FE modules/payroll/PayRollRuns/reviewDeductions.js:18-28 GENERIC_DEDUCTION_FIELDS (PF, ESI, Professional Tax, National Insurance, Workplace Pension, Student Loan Deduction) via getPayrollLabels (:45, :53); only visible when non-zero.
- FE service/payrollService.js:1465-1516 CONTRIBUTION_COLUMNS_BY_COUNTRY has no MX/NZ keys: no leak, but mx_employee_total / nz_employee_total fall into "Other deductions".
- BE service.py PDF payslip income_tax_labels (:36664-36688) lacks NZ and MX, so NZ PAYE shows "TDS" (:36724); MX has own Recibo path (:36955). Analytics income_tax_labels (:41472-41488) has MX (:41486) but no NZ, NZ falls back to "TDS" (:41515); zero lines hidden :41518-41521. PDF pf_esi labels (:36738) only when non-zero.
- OK: INCOME_TAX_LABELS NZ :49, MX :53; TAX_ID_LABELS NZ :229, MX :231; STATE_RULE_NOTES MX :250.

## Open questions
1. Is MX_RUN_NOT_SUPPORTED (mexico_run_service.py:1148-1154) stale now that CFDI and payments exist?
2. Is the NZ pack Draft or Active in production, and is the NZ registry AVAILABLE? Docs do not say.
3. Why does NZ run generation abort whole on one blocked employee (service.py:29108) while preview gives a blocked row?
4. Should KiwiSaver "no election" silently mean NOT_MEMBER, or block?
5. MX_SALARY and allowance classifications have no org-admin route; who is meant to create them?
6. What IRD sources fill the NZ PAYE method and other authority tables?
7. How will the MX pack get VERIFIED sources, D-01/D-02/D-03/D-17/D-19 answers and golden vectors?
8. Should NZ pay frequency and DOB be added to form/import? Should MX opening balance and hours get UI?
9. Spec .docx not read; INFONAVIT credit-notice entry UI not verified.


---

# Appendix C — JP + all-country pass

# Requirements inventory: JAPAN (full) + 28 other registration countries (breadth)

Read-only. Repo root: `d:\zoiko_payroll_platform\Zoiko-payroll-platform`. Paths below are relative to it. "BE/" = `backend/app/modules/payroll/engine`, "FE/" = `frontend/src`.
Spec ids: code cites `ZP-JP-ENG-001` (japan_service.py:4,26; japan.py:1) and finding ids JP-002/003/004/006/007/009/010/012/018 (comments in japan_content.py, social_insurance.py:168, japan.py:304). I did not find the spec document itself in the repo, so section numbers ("spec §2/§3/§5/§6/§8") are as quoted in code comments only.

---------------------------------------------------------------------
## PART 1: JAPAN
---------------------------------------------------------------------

### 1.0 How a JP block surfaces (blast radius)

| Path | Behaviour | Cite |
|---|---|---|
| Exception types | `JapanCalculationBlockedError(MissingComplianceConfigurationError)` with `key` + `reason` (BE/jurisdictions/japan/errors.py:1-11). `JapanLabourBlockedError(ValueError)` (labour.py:33-37) is always re-wrapped into a JapanCalculationBlockedError by `japan.py:357-358,366-367,390-391,420-421` (`pack.block(exc.key, exc.reason)`). | |
| Run PREVIEW | One blocked JP employee = one blocked row, others unaffected. `blockedReasonCode` = key upper-cased with non-alnum -> `_` (so `jp_earning_class:OT_BASE:SALARY` shows as `JP_EARNING_CLASS_OT_BASE_SALARY`). Employee-level. | service.py:22136-22141 (catch), 21381-21386 (code derivation), `_preview_failure_row` 21362+ |
| Run GENERATION (payslip batch) | No JP handler in the batch loop (only Mexico and Germany build FAILED sentinels: service.py:29101-29135). A JP block therefore RAISES out of the batch: HTTP 400 `MISSING_COMPLIANCE_CONFIGURATION` (main.py:171-195). Net effect: ONE blocked JP employee refuses payslip generation for the WHOLE run. (Inferred from reading the loop; not executed.) | service.py:29060-29135; main.py:171-195 |
| Preview vs run `as_of` | Preview resolves JP inputs as of `period_end` (service.py:21721-21725); the run resolves as of `run.pay_date` (japan_service.py:503-507). NZ preview uses payday. If pay_date is after period_end and an effective-dated row starts in between, preview and run can disagree. Flag, see Open questions. | |
| Approval/pay gates (409/400, whole run) | see section 1.4 | japan_service.py:735-787 |
| Simple calc mode | refused for JP | engine/resolver.py:147-154 |

### 1.1 Applicability / identity-of-pay blocks (`japan.py::resolve_applicability`, `calculate`)

| code/key | exact trigger condition | category | where it can be entered TODAY | gap? | source |
|---|---|---|---|---|---|
| `pay_date` | `ctx.pay_date is None` | SPEC GAP (platform input) | Run create form (pay date) - not JP-specific | no | japan.py:180-181 |
| `jp_supported_pay_frequencies` (row) + `pay_frequency` | pack row missing, or run `pay_frequency` not in `MONTHLY` | PACK VALUE (row) / SPEC GAP (weekly/biweekly/daily not built) | row: Super Admin pack editor (generic; JP tabs are read-only, see 1.5). Frequency: run setting. | yes for non-monthly: nobody can fix, by design ("monthly only" scope) | japan.py:182-187; japan_content.py:51-53 (scope text) |
| `currency` | `ctx.currency` set and != `JPY` | ORG/EMPLOYER SETUP (org currency) | org currency / compliance details (generic). Not verified that a JP org can have a non-JPY currency set. | unverified | japan.py:189-191 |
| `jp_employer_registration` | no ACTIVE `payroll_jp_employer_registration` row in force on pay date (`ctx.jp_employer_registration is None`) | ORG/EMPLOYER SETUP | Compliance Centre > Japan > "Employer registration": FE/modules/payroll/Compliances/JPComplianceCentreTab.jsx:97-121; POST `/api/payroll/japan/employer` (org admin) japan_org_router.py:98-104; approve by a DIFFERENT org admin (four-eyes, service.py:16890-16906; japan_service.py:1244-1279) | yes if org has one admin only (cannot approve own draft) | japan.py:193-196; japan_service.py:1192-1199, 440-442 |
| `jp_employer_registration` (status/date) | row status != ACTIVE, `effective_from > pay_date` ("not yet effective") or `effective_to < pay_date` ("expired") | ORG/EMPLOYER SETUP | same screen (new version with correct dates) | no | japan.py:167-176 |
| (ambiguity) | 2+ ACTIVE versions in force for registration / work conditions / profile / enrolment / EI profile -> `BadRequestException` (HTTP 400, NOT a JapanCalculationBlockedError; in preview falls into the generic `except Exception` -> per-employee row, UNEXPECTED_ERROR/blocked) | ORG/EMPLOYER SETUP | cannot normally happen (approve supersedes), data-repair only | no | japan_service.py:181-194; service.py:22142-22144 |
| `jp_worker_tax_profile` | no ACTIVE worker tax profile for the employee in force | EMPLOYEE FACT | Employee detail > Japan panel > "Worker tax profile": FE/modules/payroll/Payroll_Employees/JapanStatutoryProfilePanel.jsx:101-122 (opened from EmployeeDetailPanel.jsx:510-530, 817); POST `/japan/employees/{id}/tax-profiles` org admin japan_org_router.py:199-218; second admin approves | yes if single admin | japan.py:198-201; japan_service.py:1215-1221 |
| `jp_tax_residency` | profile `residency_status` empty | EMPLOYEE FACT | same panel field "Residency" (RESIDENT / NON_RESIDENT) JapanStatutoryProfilePanel.jsx:115. NOT marked required in the UI (only effective_from is), so a profile can be saved without it. | partial: UI allows saving an unusable profile | japan.py:202-204 |
| `JP_NON_RESIDENT_UNSUPPORTED` | residency != `RESIDENT` | SPEC GAP (non-residents out of scope; no NTA rows by design) | selectable, but nobody can make it calculate | yes, spec gap, nobody | japan.py:205-207; japan_content.py:60-62 |
| `jp_declaration_class` | profile `declaration_class` not `PRIMARY` or `SECONDARY` (PRIMARY = kou/main column with dependant declaration; SECONDARY = otsu column) | EMPLOYEE FACT | panel field "Withholding column" JapanStatutoryProfilePanel.jsx:116; optional in UI; uses PRIMARY/SECONDARY, not kou/otsu wording | partial (label/jargon; optional in UI) | japan.py:208-211; content.DECLARATION_CLASSES japan_content.py:177 |
| `jp_dependants_count` | value is not an int or < 0 (None is treated as 0) | EMPLOYEE FACT | panel field "Dependants (0-7)" :118 | no | japan.py:212-216 |
| `jp_wht_dependants` | dependants not whole number, or > 7 or < 0 at the withholding step (NTA table is 0-7) | EMPLOYEE FACT / SPEC GAP (8+ dependants have no table path) | same field; UI label says 0-7 but does not enforce | yes (8+ blocks, nobody can fix) | withholding.py:226-230; bonus.py:41-46 |
| `jp_wht_declaration_class` | same check re-done inside withholding | EMPLOYEE FACT | as above | no | withholding.py:221-224; bonus.py:36-40 |
| `jp_social_insurance_enrollment` | no ACTIVE SI enrolment for the employee | EMPLOYEE FACT | panel "Social-insurance enrolment" JapanStatutoryProfilePanel.jsx:124-150; POST `/japan/employees/{id}/social-insurance` org admin (router :230-239) | yes if single admin | japan.py:218-221 |
| `jp_employment_insurance_profile` | no ACTIVE EI profile for the employee | EMPLOYEE FACT | panel "Employment insurance" :184-200; POST `/japan/employees/{id}/employment-insurance` (router :320-329) | yes if single admin | japan.py:223-226 |
| `jp_payment_kind` | kind not SALARY/BONUS; BONUS payment with salary components; BONUS payment with no bonus amount | SPEC GAP / EMPLOYEE FACT | Run `jp_payment_kind` exists only in backend schema (schemas.py:1174-1183, models.py:1568). `grep jpPaymentKind FE/` = no hit: NOWHERE in the UI. | yes: no UI to create a BONUS run | japan.py:533-546; japan_service.py:470-473 |
| `jp_components` | key not in SALARY/OVERTIME/ALLOWANCE/COMMUTING_ALLOWANCE/BONUS/OTHER_EARNINGS; components exceed gross; negative component | EMPLOYEE FACT | source is `employee.compliance_fields["jp_components"]` (japan_service.py:467). JP employee strategy has `FIELD_SPECS = {}` and `validate()` keeps only spec'd keys (employee_validation.py:2394-2396, 149-185), so it can NEVER be stored: NOWHERE in UI/import. Consequence: components derive from `ctx.basic`, `ctx.overtime` and everything else = `OTHER_EARNINGS` (japan.py:244-260) | yes: nobody | japan.py:243-264; japan_service.py:467-469 |

### 1.2 Earning classification (the big silent blocker)

Seeded in `JP_EARNING_CLASSES` (japan_content.py:527-565). Only SALARY is INCLUDED for WHT/SI/EI and BONUS is BONUS_PATH for WHT/SI. EVERYTHING else is `REVIEW`, including **`OT_BASE:SALARY` and `MIN_WAGE:SALARY`**.
`obligation_base()` blocks when a REVIEW component is non-zero (japan.py:275-278). `_labour_check` runs for every SALARY payment and computes OT_BASE and MIN_WAGE bases over the salary components (japan.py:352-353), so **every salary payslip with a non-zero SALARY component blocks with `jp_earning_class:OT_BASE:SALARY`** until a Super Admin changes those two rows to INCLUDED. (Derived by reading; not executed.)

| code/key | trigger | category | where entered TODAY | gap? | source |
|---|---|---|---|---|---|
| `jp_earning_class:{WHT\|SI\|EI\|OT_BASE\|MIN_WAGE}:{component}` (no row) | `classes.get((obligation, component))` is None | PACK VALUE | Super Admin earning-class matrix (EarningClassMatrix, wired in FE/config/jurisdictions/japanComplianceConfig.jsx imports :4) | no | japan.py:271-274 |
| same key (REVIEW) | treatment REVIEW and amount != 0 (OVERTIME, ALLOWANCE, COMMUTING_ALLOWANCE, OTHER_EARNINGS for WHT/SI/EI; ALL components for OT_BASE and MIN_WAGE incl. SALARY) | PACK VALUE / SPEC GAP ("needs signed evidence"; spec §1/§6 undecided) | Super Admin only; nobody at org level | yes for org admins; Super Admin must decide | japan.py:275-279; japan_content.py:527-565 |
| same key (BONUS_PATH on non-bonus) | `BONUS_PATH` treatment with non-zero non-BONUS component | PACK VALUE (misconfig) | Super Admin | no | japan.py:280-286 |
| same key (invalid treatment) | treatment not INCLUDED/EXCLUDED/BONUS_PATH/REVIEW | PACK VALUE | Super Admin | no | japan.py:291-293 |
| `jp_earning_class:OT_BASE:OVERTIME` / `MIN_WAGE:OVERTIME` | OVERTIME is INCLUDED in its own premium base / minimum-wage base | PACK VALUE (misconfig guard) | Super Admin | no | japan.py:346-351 |
| `jp_earning_class:{WHT\|SI\|EI}:BONUS` | bonus treatment not allowed (WHT/SI must be BONUS_PATH; EI INCLUDED or EXCLUDED; seeded EI:BONUS is REVIEW so every bonus blocks) | PACK VALUE | Super Admin | yes (until set) | japan.py:464-481; japan_content.py:554 (EI BONUS REVIEW) |

### 1.3 Labour / working-time / minimum-wage blocks (salary payments only)

| code/key | trigger | category | where entered TODAY | gap? | source |
|---|---|---|---|---|---|
| `jp_work_conditions` (+ status/date) | no ACTIVE work-conditions row in force | ORG/EMPLOYER SETUP (company-wide, NOT per employee) | Compliance Centre > "Work conditions and calendar" JPComplianceCentreTab.jsx:122-146; POST `/japan/work-conditions` org admin, second admin approves (router :124-140) | single-admin orgs stuck | japan.py:311-313 |
| `jp_working_time_system` | `working_time_system != STANDARD` | SPEC GAP (only STANDARD certified; the UI offers only STANDARD) | n/a | yes by design (flex-time, discretionary etc. unsupported) | japan.py:315-317 |
| `jp_week_start_day` | not int 0..6 | ORG SETUP | work-conditions "Week starts" (required) :137 | no | japan.py:318-320; labour.py:189 |
| `jp_workplace_prefecture` | prefecture empty | ORG SETUP / SPEC GAP: single company-wide prefecture; an employer with workplaces in several prefectures cannot express it (minimum wage is looked up by this prefecture) | work-conditions "Workplace prefecture (JIS 01-47)" free text :143 | yes for multi-prefecture employers | japan.py:321-323 |
| `jp_scheduled_daily_minutes` | missing or <= 0 | ORG SETUP | work-conditions :141 | no | japan.py:325-327 |
| `jp_scheduled_monthly_hours` | missing / not number / <= 0 (hourly base = base / this) | ORG SETUP | work-conditions :142 | no | japan.py:324,355; labour.py:265-268 |
| `jp_premium_base` | premium or minimum-wage base negative | EMPLOYEE FACT (pay data) | pay structure | no | labour.py:271 |
| `jp_statutory_hours_per_day`, `jp_statutory_hours_per_week`, `jp_overtime_60h_threshold_hours` | pack row missing / no amount | PACK VALUE (seeded 8/40/60: INVENTORY section A) | Super Admin | no | japan.py:329-331 |
| `jp_statutory_hours` | any of the three <= 0 | PACK VALUE | Super Admin | no | japan.py:332-333; labour.py:193 |
| `jp_night_window` | row missing, or not `HH:MM-HH:MM` | PACK VALUE (seeded 22:00-05:00) | Super Admin | no | japan.py:334-338 |
| `jp_overtime_premium_pct`, `jp_overtime_over_60h_premium_pct`, `jp_statutory_holiday_premium_pct`, `jp_night_premium_pct` | row missing / no total (seeded 25/50/35/25) | PACK VALUE | Super Admin | no | japan.py:339-344 |
| `jp_premium_combination_rule` | >1 of {overtime, statutory holiday, night} apply and rule missing, `PENDING_G1`, or not `ADDITIVE` | PACK VALUE (seeded ADDITIVE 2026-11-25) | Super Admin | no (seeded) | japan.py:406-416 |
| `jp_holiday_substitute_rule` | listed as "stays blocked" (PENDING_G1). I did NOT find a code path that reads it in japan.py/labour.py (grep) | PACK VALUE / SPEC GAP | Super Admin | unverified whether it ever blocks | japan_content.py:405; GAPS doc "Still blocked" |
| `jp_minimum_wage` | no `JP_MIN_WAGE` row in force for the workplace prefecture; 2+ rows start same day; amount <= 0 | PACK VALUE (authority table, EMPTY by design: `minimum_wage`, source S15) | Super Admin pack editor; JP tab "Prefectural minimum wages" is a read-only table JPPackRowsTab.jsx:30-49 | yes, nobody has data in repo; 47 prefectures x intervals needed | japan.py:362-367; labour.py:343-356; japan_content.py:495-499 |
| `jp_minimum_wage:{prefecture}` | hourly wage (MIN_WAGE base / scheduled monthly hours) < prefectural minimum | EMPLOYEE FACT (pay level) | raise pay | no | labour.py:361-370 |
| `jp_hours_approved` | attendance rows exist but no APPROVED, fingerprint-matching approval; overtime paid but no hours; overtime minutes present but not approved | EMPLOYEE FACT (attendance + approval) | attendance records (Attendance module) + panel "Attendance approvals" JapanStatutoryProfilePanel.jsx:229+, request POST `/japan/employees/{id}/attendance-approvals` (operator) and approve (org admin, router :144-171); changing attendance after approval makes it stale | no, but single-admin stuck | japan.py:369-372,393-399; japan_service.py:349-363 |
| `jp_hours:{field}` / `jp_hours:date` / `jp_hours:weekly` | non-numeric/negative hours, bad/duplicate/undated attendance dates, weekly overtime falling on days outside the period | EMPLOYEE FACT (attendance data) | attendance module | no | labour.py:106,110,122,197,201,241 |
| `jp_public_holidays_off` | worked on a national holiday that is also a scheduled day, and work conditions do not record whether holidays are days off | ORG SETUP | work-conditions "National holidays are days off" (optional bool) :140 | no | labour.py:135; japan_service.py:400-405 |
| `jp_scheduled_weekdays` | scheduled weekdays not recorded while attendance exists | ORG SETUP | work-conditions "Scheduled work days" (optional) :138 | UI marks optional, engine needs it: partial | labour.py:141 |
| `jp_statutory_day_off_weekday` | statutory weekly day off not recorded / holiday flag passed instead | ORG SETUP | work-conditions "Statutory day off" (optional) :139 | same | labour.py:148-151 |
| `jp_overtime_premium` (key default) | paid OVERTIME component < computed statutory premium floor | EMPLOYEE FACT (pay) | raise overtime pay | no | labour.py:302-308; japan.py:417-421 |
| public holidays table (`JP_HOLIDAY`) | empty => no holiday can be classified; holiday lookups return `[]` (no block of its own) | PACK VALUE (EMPTY by design: `public_holidays`, source S14) | Super Admin | yes | japan_content.py:500-503; japan_service.py:839-853 |

### 1.4 Social insurance, employment insurance, withholding, resident tax, bonus, year-end

| code/key | trigger | category | where entered TODAY | gap? | source |
|---|---|---|---|---|---|
| `JP_SI_EXEMPTION_PENDING` | any non-REJECTED MATERNITY_EXEMPTION / CHILDCARE_EXEMPTION event overlapping the pay month (even unapproved). Month rules not certified. | SPEC GAP | event entry: panel "Social-insurance events" JapanStatutoryProfilePanel.jsx:152-182 | yes: nobody can unblock while event exists | japan.py:548-556; smr_lifecycle.py:238-256 |
| `jp_smr_health` / `jp_smr_pension` | employee needs health SMR (health_eligible OR care COVERED OR child_support COVERED) or pension SMR (pension_eligible) and enrolment has neither `smr_*_amount` nor a grade that resolves in `JP_SMR_GRADE` table | EMPLOYEE FACT (SMR amount/grade) + PACK VALUE (grade table EMPTY by design, source S7) | enrolment fields "Health SMR (JPY)" / "Pension SMR (JPY)" / grades JapanStatutoryProfilePanel.jsx:139-143 (typed manually; "never derived from pay"); grade table: Super Admin | amounts: org admin can type them (no gap); table: yes | social_insurance.py:167-186, 350-354; japan_content.py:476-481 |
| `jp_health_rate` | insurer type not KYOKAI_KENPO/HEALTH_INSURANCE_SOCIETY; Kyokai without prefecture JIS code; society without insurer code; no `JP_HEALTH_RATE` row for (type, prefecture/code) in force; Kyokai rate outside `jp_kyokai_health_total_min/max` (9.21-10.55) | ORG/EMPLOYER SETUP (insurer type/prefecture/code) + PACK VALUE (rate table EMPTY, source S10) | employer registration fields "Health insurer / Kyokai prefecture / Society insurer code" JPComplianceCentreTab.jsx:113-115 (prefecture is free text, no format check); per-employee `health_insurer_code` on enrolment (societies). Rate rows: Super Admin | yes: Kyokai prefectural rates not in repo; society rates must be typed per society | social_insurance.py:189-211, 234-239 |
| `jp_epi_total`, `jp_epi_split_rule` | pack row missing / no value / split not EQUAL (rule PENDING_G1 blocks) | PACK VALUE (seeded 18.3 / EQUAL) | Super Admin | no | social_insurance.py:225-228, 93-127 |
| `jp_health_split_rule`, `jp_care_split_rule`, `jp_child_support_split_rule` | same | PACK VALUE (seeded EQUAL) | Super Admin | no | social_insurance.py:240,265,280 |
| `jp_si_employee_share_rounding` | row missing / PENDING_G1 / unsupported (seeded HALF_DOWN) | PACK VALUE | Super Admin | no | social_insurance.py:136-149, 308 |
| `jp_date_of_birth` | care_state == COVERED and no date of birth | EMPLOYEE FACT | `employee.date_of_birth`: Employee form "Date of birth (optional)" FE/modules/payroll/Payroll_Employees/EmployeeForm.jsx:285-287; NOT in the import template (employeeImportTemplate.js: no birth column, grep) | partial: optional on form, absent from import | social_insurance.py:258-260; japan_service.py:487 |
| `jp_kyokai_care_total`, `jp_care_min_age`, `jp_care_max_age` | row missing; or care COVERED with a non-Kyokai insurer (society care rate not in register, JP-009) | PACK VALUE / SPEC GAP (societies) | Super Admin | yes for society-insured employees | social_insurance.py:253-266 |
| (NOT a block) care age band | Care premium only charged if `care_state == COVERED` AND age 40-64 (pack `jp_care_min_age/max_age`). If admin leaves `care_state` empty/NOT_COVERED for a 40-64 employee the engine charges nothing and does not block. Nothing derives COVERED from DOB. | EMPLOYEE FACT / SPEC GAP | enrolment "Care insurance" select JapanStatutoryProfilePanel.jsx:146 | yes: silent under-deduction risk | social_insurance.py:244-266 (care_state read at 220, 253) |
| `jp_kyokai_child_support_total` | child_support_state COVERED with non-Kyokai insurer, row missing, no value. Same silent behaviour if state not set to COVERED. | PACK VALUE (seeded 0.23, effective from Apr 2026) / EMPLOYEE FACT | enrolment "Child support" select :147 (only COVERED / EXEMPT offered) | partial (no "derive from age"; no NOT_COVERED option) | social_insurance.py:267-281 |
| `jp_sba`, `jp_sba_rounding`, `jp_ytd_health_sba`, `jp_month_pension_sba`, `jp_epi_sba_monthly_cap`, `jp_health_sba_annual_cap` | bonus path only: negative bonus; rounding/unit rows disagree; priors missing/negative; caps missing | PACK VALUE / system-derived priors | priors are derived from prior PAID/CLOSED payslips (japan_service.py:248-291); caps seeded | no | social_insurance.py:364-423 |
| `jp_ei_industry_class` | EI profile `insured` is not False and `industry_class` not GENERAL / AGRICULTURE_SAKE / CONSTRUCTION | EMPLOYEE FACT | panel "Employment insurance" select (required) :195 | no | employment_insurance.py:131-137 |
| `jp_ei_general` | row missing, outside effective window (FY2026 = 2026-04-01..2027-03-31, japan_content.py:288), or pair incomplete. **Jan-Mar 2026 pay dates have no EI row; Apr 2027+ has none until the FY2027 rates are entered.** | PACK VALUE | Super Admin | yes (date gap) | employment_insurance.py:138-146; japan_content.py:81,288 |
| `jp_ei_agriculture_sake`, `jp_ei_construction` | class chosen but employee/employer split row is empty by design (only totals given by spec) -> every AGRICULTURE_SAKE / CONSTRUCTION employee blocks | PACK VALUE / SPEC GAP | Super Admin must supply split | yes | employment_insurance.py:13-17,138-146; japan_content.py:448-452 |
| `jp_ei_employee_share_rounding` | row missing/PENDING_G1/unsupported (seeded HALF_DOWN) | PACK VALUE | Super Admin | no | employment_insurance.py:97-113 |
| `jp_withholding_method` | row missing / PENDING_G1 / not COMPUTER_PRIMARY_TABLES_OTHERS or TABLES_ONLY (seeded COMPUTER_PRIMARY_TABLES_OTHERS) | PACK VALUE | Super Admin | no | japan.py:575-576; withholding.py:233-236 |
| `jp_wht_rounding` | row missing/PENDING_G1 (seeded PENDING_G1 and "stays blocked", INVENTORY B) | PACK VALUE / SPEC GAP | Super Admin | **yes: blocks every monthly withholding until a value is entered** | withholding.py:86-100; japan_content.py:~395 |
| `JP_WHT_MONTHLY` (table) | no row for (column, dependants) or no band covers base | PACK VALUE (EMPTY by design, source S1) | Super Admin pack rows | yes | withholding.py:159-169 |
| `JP_WHT_CMP_EID`, `JP_WHT_CMP_RATE`, `jp_wht_cmp_basic_deduction`, `jp_wht_cmp_dependant_deduction` | PRIMARY column on the computer method with empty tables/scalars | PACK VALUE (EMPTY by design) | Super Admin | yes | withholding.py:172-211 |
| `jp_wht_base` | withholding base negative after SI/EI | EMPLOYEE FACT (pay vs SI) | n/a | no | japan.py:571-574 |
| `JP_RESIDENT_TAX_NOTICE_MISSING` | profile collection != NOT_APPLICABLE and no APPROVED/SUPERSEDED notice chain covers the month, or notice has no amount for the month | EMPLOYEE FACT | panel "Resident-tax notices" JapanStatutoryProfilePanel.jsx:201-226 (12 amounts, municipality code, notice year/id, source SHA-256 all required); approve (IMPORTED -> APPROVED) by another admin | partial: SHA-256 of the notice file is a required manual input; first-year-in-Japan => set profile "Resident tax = NOT_APPLICABLE" | resident_tax.py:93,115,119 |
| `JP_RESIDENT_TAX_NOTICE_AMBIGUOUS` | 2+ notice chains (different municipality/year) cover the month, or 2+ APPROVED in a chain, or two versions same start | EMPLOYEE FACT | same panel | no | resident_tax.py:96,106,111 |
| `JP_RESIDENT_TAX_NOTICE_INVALID` / `jp_resident_tax_pay_month` | negative amount / bad pay month | EMPLOYEE FACT | same | no | resident_tax.py:68,123 |
| `JP_NEGATIVE_NET` | net < 0 after statutory deductions | EMPLOYEE FACT (pay) | n/a | no | japan.py:612-614 |
| `jp_prior_month_pay_after_si`, `JP_WHT_BONUS_SPECIAL`, `jp_wht_bonus_special_multiple`, `JP_WHT_BONUS`, `jp_bonus_report_days`, `jp_bonus_wht_base` | bonus only: no prior-month salary payslip; prior = 0; bonus > multiple x prior (multiple EMPTY by design); no bonus-rate row; days not whole | EMPLOYEE FACT (history) / PACK VALUE (tables EMPTY) | prior derived from last PAID/CLOSED payslip; first-ever month => blocks forever for a new hire's first bonus | yes | bonus.py:76-120 |
| `jp_year_end_difference`, `jp_yea_case_id`, `jp_yea_declaration`, `JP_YEA_SPOUSE/DEPENDANT/BASIC/RATE` | YEA difference with bonus payment, without reviewed case, bad declaration, empty YEA tables (EMPTY by design, source S3; `jp_yea_income_limit`, `jp_yea_earthquake_cap` EMPTY) | SPEC GAP / PACK VALUE | panel "Year-end declarations" JapanStatutoryProfilePanel.jsx:248+ | yes (tables) | japan.py:597-604; year_end.py:60-180 |

### 1.5 Pack gates / status / org-level prerequisites

| item | requirement | category | where | gap? | source |
|---|---|---|---|---|---|
| Pack exists + Active | `JP-PAYROLL-2026 v1.0`, seeded by `seed_japan_pack` as **Draft** only; pack window 2026-01-01..2026-12-31 (so **pay dates in 2027 have no pack in force**). Pack must be activated (structural check only: needs >= 1 canonical row) | PACK STATUS/GATE | Super Admin activates; approver != last editor and no overlap (GR-4) | yes for 2027 (new pack year) | japan_service.py:31-133, 823-836; japan_content.py:80; docs/japan/JAPAN_GAPS_AND_DECISIONS.md GR-1..GR-4 |
| Release gates G0-G8, evidence, sign-offs, parallel-run | REMOVED 2026-11-25 (owner decision); `docs/japan/release-gates/*` and RUNBOOK_GO_LIVE.md are marked superseded. No signing gate remains in code. | PACK STATUS/GATE | n/a | no | docs/japan/JAPAN_GAPS_AND_DECISIONS.md:1-40; release-gates/README.md; japan_service.py:823-826,1007-1024 |
| `[PENDING G1]` label | no longer written or checked; a value that is empty or literally `PENDING_G1` still blocks | PACK STATUS/GATE | n/a | no | japan_service.py:27-28, 92-96 |
| Org must be assigned the pack | JP is NOT in `_CANONICAL_PACK_ONLY_COUNTRIES` (SG, HK, SA, NL, MX, BR, ZA, PL, MY, BE, AE, ES only: service.py:1675). For JP the engine only reads canonical rows if `CompanyComplianceDetails.active_pack_id` points at a tax pack (Super Admin "Apply Tax & Sync Rates"); otherwise `rate_map` is the org's own cached rows (empty) and the FIRST block is `jp_supported_pay_frequencies` | ORG/EMPLOYER SETUP (Super Admin action per org) | Super Admin Compliance "Apply Tax & Sync Rates" | yes: org admin cannot do it | service.py:1187-1210, 1760-1796 |
| Org country JP | all `/api/payroll/japan/*` return 404 unless the org's payroll jurisdiction is JP | ORG/EMPLOYER SETUP | org registration | no | japan_org_router.py:32-44 |
| Service registry | JP availability must be AVAILABLE for onboarding (PLANNED/NOT_AVAILABLE refuses); transition needs only reason + a named Super Admin | PACK STATUS/GATE | Super Admin service-registry transition | no | tax_resolver.py:407-414; japan_service.py:1007-1024 |
| Run approval 409s | (a) payslip missing `jp_calculation_snapshot`; (b) employer registration `withholding_payer_status == SMALL_EMPLOYER_SPECIAL` (twice-yearly remittance not certified) blocks APPROVE and PAID; (c) applied year-end case not carried by payslip; (d) fingerprint changed after approval blocks AUTHORIZED/PAID | ORG SETUP / SPEC GAP | employer registration field "Withholding payment" (STANDARD / SMALL_EMPLOYER_SPECIAL) JPComplianceCentreTab.jsx:109 | yes for small employers (spec gap) | japan_service.py:742-787; japan_filing.py:71-83; japan_year_end.py:330-345; japan_org_router.py:374-418 (preflight codes JP_SNAPSHOT_MISSING, JP_FINGERPRINT_CHANGED, JP_NOT_APPROVED) |
| Resident-tax remittance | PAID writes obligations; resident tax > 0 without notice municipality -> BadRequest | EMPLOYEE FACT | notice municipality_code (required in UI) | no | japan_filing.py:126-130 |
| Four-eyes everywhere | approver must differ from creator for registration, work conditions, tax profile, enrolment, EI, notices, attendance, My Number reveal | ORG SETUP | needs 2 org admins | yes for 1-admin orgs | service.py:16890-16906 |

### 1.6 What each employee/employer fact is and whether form/import collects it

| fact | engine key | current form/import | verdict |
|---|---|---|---|
| Dependants | `jp_dependants_count` | NOT on employee form or import (JP specs `[]`: countryFieldSpecs.js:706-707; JPEmployeeValidation FIELD_SPECS={} employee_validation.py:2394-2396). Only on Employee detail > Japan panel, org admin, two-person | collected, wrong place for bulk import; no import path |
| Withholding class (kou/otsu) | `declaration_class` PRIMARY/SECONDARY | same panel only | same; wording is PRIMARY/SECONDARY |
| Residency | `residency_status` | same panel | same |
| Resident-tax method | `resident_tax_collection` SPECIAL/NOT_APPLICABLE | same panel (default SPECIAL in engine japan.py:582) | ok |
| Standard monthly remuneration (health + pension, separate) | `smr_health_amount/grade`, `smr_pension_amount/grade` | panel "Social-insurance enrolment" (typed) | collected; grade table absent in pack |
| Insurance flags (health/pension eligible) | `health_eligible`, `pension_eligible` | panel (required, bool) | ok |
| Care / child-support state | `care_state`, `child_support_state` | panel selects | collected; no age derivation |
| Date of birth (care age 40-64) | `employee.date_of_birth` | form optional; NOT in import | partial |
| EI insured + class | `insured`, `industry_class` | panel | ok |
| Residence-tax amount | monthly notice amounts | panel "Resident-tax notices" | ok |
| My Number | vault only | `JPMyNumberField.jsx`, org admin, `/japan/employees/{id}/my-number` | by design not an employee field |
| Residence prefecture / dependant_facts / my_number_vault_id on tax profile | model fields in `JP_PROFILE_FIELDS` (japan_service.py:1054-1059) | not in the panel (panel fields JapanStatutoryProfilePanel.jsx:112-121) | not used by engine; no gap for calculation |
| Employer: insurer type/prefecture/code, EI class, corporate number, labour numbers | `JP_EMPLOYER_FIELDS` | Compliance Centre form (JPComplianceCentreTab.jsx:105-121) | ok. `ei_industry_class`, `workers_comp_rate_class`, office numbers are NOT read by the calculation (only the per-employee EI profile class is) |
| Workers' comp rate class | `workers_comp_rate_class` | field exists on model, not in the UI list; workers_comp_rates table EMPTY (source None) | spec gap; not needed for run calc |

### 1.7 UI labels that leak other countries' terms for JP

| where | leak | file:line |
|---|---|---|
| Identity on payslip views | `IDENTITY_FIELD` has no `JP`; `IDENTITY_FIELD[c] \|\| IDENTITY_FIELD.IN` returns label **"PAN"** (India) with a blank value | FE/utils/jurisdictionLabels.js:299-302 (IN entry at ~:253) |
| Default PF/ESI/"Employer ESI"/"Social Security"/"Medicare"/"Professional Tax"/"Workplace Pension"/"National Insurance"/"Employer Pension"/"Employer Payroll Tax" labels | `getPayrollLabels("JP")` falls through every `X_LABELS[c] \|\| default` to India/UK/US terms (no JP entries in any of those maps): shown only if a generic field is non-zero. JP SI/EI/resident tax travel in `jp_employee_total` (standard.py:383), not pf/esi, so on the review screen they land in the generic "Other deductions" column (reviewDeductions.js residual) | FE/utils/jurisdictionLabels.js:193-210; FE/modules/payroll/PayRollRuns/reviewDeductions.js (residual "Other deductions") |
| JP absent from `CONTRIBUTION_COLUMNS_BY_COUNTRY` (IN, US, UK, AU, DE, CA only) | no SI/EI/resident-tax columns; only "Other deductions" lump | FE/service/payrollService.js:1465-1507 (map), 1509-1517 (`getContributionColumns`) |
| State-rule note | no JP in `STATE_RULE_NOTES`; default "Statutory deductions can vary by state/province." (Japan has prefectures; wording generic) | FE/utils/jurisdictionLabels.js:~236-249, default at :306 |
| Backend payslip PDF income-tax label | `income_tax_labels` has no "JP" key; `income_tax_labels.get(country, "TDS")` prints **"TDS"** (India) for a Japan payslip. No JP SI/EI lines in this PDF block (they are in `jp_employee_total`/snapshot) | backend/app/modules/payroll/service.py:36664 (dict, no JP), 36724 (`.get(country,"TDS")`); PF/ESI defaults 36682-36686 |
| OK (not leaks) | income tax label JP = "Withholding Income Tax" (FE jurisdictionLabels.js:47); TAX_ID JP (:228) | |
| JPY symbol ambiguity | `CURRENCY_MASTER.JPY.symbol = '\u00A5'` (same as CNY) FE/utils/currency.js:46 vs CNY :39; `JPPayslipBreakdown.jsx:13` and `createCurrencyFormatterForCode` use `Intl ja-JP` which renders **full-width "￥" (U+FFE5)** (verified with node 24: `"￥1,235"`) | FE/utils/currency.js:46; FE/modules/payroll/PayRollRuns/JPPayslipBreakdown.jsx:13 |

---------------------------------------------------------------------
## CROSS-COUNTRY: non-Latin / RTL / ambiguous currency symbols
---------------------------------------------------------------------
Source: `CURRENCY_MASTER` FE/utils/currency.js:31-95; country->currency `JURISDICTION_TO_CURRENCY` :1-29. "In registration set" = country is in countryFieldSpecs.js COUNTRIES. Rendering verified with `node` Intl (v24.16) on the master's locale.

Non-Latin SCRIPT symbols:
| currency | symbol (file:line) | script / direction | registration country? | note |
|---|---|---|---|---|
| AED | `\u062F.\u0625` currency.js:32 | Arabic RTL | AE (yes) | known |
| SAR | `\u0631.\u0633` :62 | Arabic RTL | SA (yes) | known. `Intl ar-SA` also gives Arabic-Indic digits `‏١٬٢٣٤٫٥٠ ر.س.‏` (only `createCurrencyFormatterForCode` is affected; `formatCurrency` forces `-u-nu-latn`, currency.js:121-135) |
| BHD | `\u062F.\u0628` :35 | Arabic RTL | no (BH) | `Intl ar-BH`: Arabic-Indic digits |
| KWD | `\u062F.\u0643` :49 | Arabic RTL | no | same |
| OMR | `\u0631.\u0639` :57 | Arabic RTL | no | same |
| QAR | `\u0631.\u0642` :60 | Arabic RTL | no | same |
| BDT | `\u09F3` :34 | Bengali (symbol) | no | `Intl bn-BD` gives Bengali digits |

Non-Latin currency SIGNS (glyphs, not words; mostly fine but not Latin letters):
- INR `\u20B9` (:45) - IN is registered; renders fine in `Intl en-IN`.
- JPY `\u00A5` (:46) - AMBIGUOUS with CNY `\u00A5` (:39); `Intl ja-JP` renders full-width `￥`. JP is registered.
- KRW `\u20A9` (:48), THB `\u0E3F` (:65, Thai Baht; same glyph as Bitcoin sign), NGN `\u20A6` (:53), GHS `\u20B5` (:43; `Intl en-GH` prints `GH₵`) - none registered.
- LKR, NPR, PKR all share `\u20A8` (₨) (:50, :55, :58) - ambiguous with each other; none registered. (`Intl` prints `Rs`/Sinhala/Devanagari text for them, i.e. different from the master.)

Ambiguous Latin (not non-Latin, for completeness): `kr` shared by DKK/NOK/SEK (:40,:54,:63; SE registered; `Intl sv-SE` prints `1 234,50 kr`, da-DK `kr.`); `R` ZAR vs `R$` BRL (both Latin); `$` USD with `PR` mapped to USD (:23 area); EUR countries all `€`.
Registration countries affected overall: AE, SA (Arabic RTL); JP (¥ ambiguity + full-width in Intl paths); IN (₹ sign). No other registration country has a non-Latin symbol: CHF, ZAR, BRL, MYR, PLN, SEK, HKD (`HK$`), SGD (`S$`), AUD, CAD, BBD..TTD all Latin. (`CNY` etc. are not registration countries.)

---------------------------------------------------------------------
## PART 2: OTHER REGISTRATION COUNTRIES (breadth; excludes FR, AE, MX, NZ, JP)
---------------------------------------------------------------------
Preview/generation blast radius (applies to every country below unless stated): preview = per-employee blocked row for any `MissingComplianceConfigurationError` subclass (service.py:22136-22141) or an exception whose class name ends `BlockedError`/`CalculationError` with str `code` and `message` (service.py:21362,21385); generation = only MX and DE get FAILED sentinels, every other block raises out of the batch (service.py:29101-29135; main.py:171-195 returns 400 for MissingCompliance subclasses; for non-MissingCompliance bases such as `IrelandCalculationBlockedError(ValueError)` the generic handler applies: unverified status code).
Categories abbreviated: EF=EMPLOYEE FACT, OS=ORG/EMPLOYER SETUP, PV=PACK VALUE, PS=PACK STATUS/GATE, SG=SPEC GAP. "UI=" where the fact can be entered. Anything not read line-by-line is marked unverified.

### No blocking at all in the engine (generic/simple; `raise` count 0 in the engine file)
IN (india.py), US (us.py), UK (uk.py), BB (barbados.py), KY (cayman_islands.py), DO (dominican_republic.py), GY (guyana.py), JM (jamaica.py), BS (bahamas.py), TT (trinidad_and_tobago.py), PR (puerto_rico.py): no engine block codes. Statutory-key fail-fast is dormant (`_VALIDATION_ENABLED_COUNTRIES` empty; service.py:1612-1629). Missing rate rows therefore produce silently-low/zero figures rather than a block (unverified for each country; SG/HK etc. differ). Employee fact collection for these: countryFieldSpecs.js IN :267, US :271, UK :342, BB :425, KY :430, DO :434, GY :438, JM :443, BS :447, TT :451, PR :456 (identifiers/banking, plus US/UK tax facts). IN/US/UK have additional modals (Statutory forms, NI relief, court orders) - unverified that they cover every field the engine reads. Org: needs pack/org rates only.

### AU (Australia)
(a) Exception `MissingComplianceConfigurationError` (shared) raised from australia.py:508-510, 605-607; `AuScheduleNotYetImplementedError(Exception)` australia.py:903-904 (no MissingCompliance base -> in preview becomes `UNEXPECTED_ERROR` row unless code/message attrs: unverified). Also plain `ValueError` at :890,1032,1403.
(b) keys: `PAYG Schedule 1 coefficient band for {scale}` (no band in force for pay date / for that weekly equivalent); `STSL Schedule 8 coefficient band for {family}`; special-payment schedule not implemented (every special payment type).
(c) PV (coefficient bands, entered/signed in Active AU pack by Super Admin; no band for a pay date outside the pack's dates, e.g. June 2026 before 2026-07-01 pack), SG (special payment schedules unbuilt).
(d) Form collects tfn, tfn_status, residency_status, tax_free_threshold_claimed, medicare_levy_exemption, withholding_variation_pct, extra_pay_calendar, work_state, help_stsl_debt, super fund (countryFieldSpecs.js:351-364): covers the facts the PAYG/STSL path reads (unverified line-by-line).
(e) Org: Active AU pack covering the pay date.

### CA (Canada)
(a) `MissingComplianceConfigurationError` canada.py:1132-1134. (b) `provincial income tax brackets for {province}` when a province that levies tax has no provincial brackets in the pack. (c) PV. (d) province, td1 amounts, cpp_qpp election, remote work facts collected (countryFieldSpecs.js:365-379). (e) Active province pack (H1/H2 packs may both be Draft: service.py:1820-1840 comment).

### DE (Germany)
(a) `GermanyCalculationError(Exception)` family with `code` + `message` + `trace` (jurisdictions/germany/pap/core.py:114-229); service converts to `GermanyCalculationBlockedException` (service.py:27076) and writes a FAILED sentinel per employee in batch (service.py:29121-29150). Not a MissingCompliance subclass.
(b) codes: GERMANY_STATUTORY_PROFILE_MISSING, GERMANY_PAP_NOT_AVAILABLE, GERMANY_PAP_INVALID, GERMANY_HEALTH_FUND_NOT_AVAILABLE, GERMANY_CEILING_NOT_AVAILABLE, GERMANY_PV_CONFIGURATION_NOT_AVAILABLE, GERMANY_INVALID_EMPLOYMENT_CLASSIFICATION, GERMANY_MINIJOB_THRESHOLD_VIOLATION, GERMANY_MIDIJOB_THRESHOLD_VIOLATION, GERMANY_MIDIJOB_PV_CHILDLESS_SAXONY_NOT_SPECIFIED, GERMANY_VOCATIONAL_TRAINEE_MIDIJOB_EXCLUSION, GERMANY_MIDIJOB_BASE_UNAVAILABLE, GERMANY_MINIJOB_MIDIJOB_NOT_IMPLEMENTED, GERMANY_ELSTAM_DATA_UNAVAILABLE, GERMANY_DEUV_UNAVAILABLE, GERMANY_ELSTER_UNAVAILABLE, GERMANY_INTERNAL_TARIFF_NOT_AVAILABLE.
(c) EF (statutory profile: Steuerklasse, health fund etc.), PS (PAP asset PUBLISHED; per project memory PAP gates 0/8 official), PV (ceilings, PV config, Krankenkasse rates), SG (minijob/midijob combos, DEUV/ELSTER).
(d) form: steuer_id, rv_nummer, steuerklasse, krankenkasse, iban, bic (:380-387) + GermanyStatutoryProfilePanel (EmployeeDetailPanel.jsx:793) via `createEmployeeStatutoryProfile` (payrollService.js:341-343). Facts in the effective-dated profile are entered in the panel (field-by-field coverage unverified).
(e) Published PAP asset, health-fund rates, ceilings.

### IE (Ireland)
(a) `IrelandCalculationBlockedError(ValueError)` with `.code`/`.message` (ireland.py:73-78): NOT a MissingCompliance subclass.
(b) IE_STATUTORY_CONTENT_NOT_CONFIGURED, IE_PAY_DATE_MISSING, IE_PAYE_BASIS_UNSUPPORTED, IE_PAYE_BASIS_MISSING, IE_PERIODS_ELAPSED_MISSING, IE_PERIODS_ELAPSED_INVALID, IE_WEEK1_RPN_ALLOCATION_MISSING, IE_EMERGENCY_WEEK_MISSING, IE_EMERGENCY_INCREMENT_INVALID, IE_PRSI_CLASS_MISSING, IE_PRSI_CLASS_UNSUPPORTED, IE_MFF_STATUS_MISSING, IE_LPT_RATE_MISSING, IE_SECTOR_RATE_ORDER_UNCONFIGURED, IE_NMW_HOURS_EVIDENCE_MISSING, IE_NMW_HOURS_EVIDENCE_INVALID, IE_NMW_BREACH (ireland.py:159-809).
(c) PV (statutory content, sector order rates, emergency increment), EF (PRSI class, contracted weekly hours, MFF status), SG/EF-from-Revenue (RPN snapshot facts: basis, periods elapsed, Week-1 allocation, LPT rate, emergency week - these come from a frozen RPN, not the form).
(d) form collects ppsn, prsi_class, usc_status, contracted_weekly_hours, sector_wage_order, pension refs (countryFieldSpecs.js:395-424). NOT on the form: NAERSA MyFutureFund status (IE_MFF_STATUS_MISSING) and the RPN data. Where those are entered: unverified (admin tabs exist: FE/components/jurisdiction/ireland/IEPayeTab.jsx, IELptTab.jsx, IEEmergencyTab.jsx are Super Admin pack tabs, not per-employee entry). Possible gap for MFF status and RPN.
(e) Active IE pack with 2026 content.

### SE (Sweden)
(a) `SwedenCalculationBlockedError(MissingComplianceConfigurationError)` sweden.py:149.
(b) worker_tax_profile, se_tax_status, se_income_role, se_tax_table, se_tax_column, se_decision_value, se_sink_status, se_annual_income, se_one_time_payment_table, date_of_birth, pay_date, pay_frequency (sweden.py:382-560; keys extracted by regex, others unverified).
(c) EF for tax table/column/status/income role/SINK/decision/annual income; PV for tables.
(d) The employee form collects only swedish_id_number, employer_reference, residence_municipality_code (countryFieldSpecs.js:464-468). `se_tax_table/se_tax_column/se_tax_status/se_income_role/se_sink_status` live on the shared EmployeeStatutoryProfile (models.py:952, schemas.py:298; validated at service.py:29830-29831), and **no Sweden panel exists** in EmployeeDetailPanel.jsx imports (lines 12-25) and `grep` for `seTaxColumn|se_tax_table` in FE/ finds no component: facts enterable only via API -> GAP (nobody in the UI).
(e) Active SE pack/tables.

### IT (Italy)
(a) `ItalyCalculationBlockedError(MissingComplianceConfigurationError)` italy.py:175. (b) keys (italy.py): it_ccnl_weekly_hours, it_contract_type, it_contributory_cap_cohort, it_contributory_days, it_fringe_amount, it_fund_status, it_inps_classification, it_irpef_brackets, it_istat_foi_increase, it_mensilita, it_months_of_service, it_part_time_hours, it_pension_fund, it_prior_year_avg_headcount, it_service_start, it_tax_domicile_comune, it_tax_domicile_region, it_tfr_accrued_prior, it_tfr_destination, it_tfr_divisor, it_tfr_revaluation_months, it_tfr_taxable, it_wedge_*, it_work_days_in_year, it_worker_class, it_ytd_*, italy_statutory_profile, pay_date, pay_frequency. (c) mostly EF (worker class, contract, domicile, TFR destination, mensilita) + PV (IRPEF brackets, ISTAT, divisor); OS employer profile (prior-year headcount). (d) form: codice_fiscale only (:469-471); the rest via ItalyStatutoryProfilePanel (EmployeeDetailPanel.jsx:790) and ITEmployerProfileTab (Compliances/); field-by-field coverage unverified. (e) employer profile (headcount), Active pack.

### SG (Singapore)
(a) `SingaporeCalculationBlockedError(MissingComplianceConfigurationError)` singapore.py:173. (b) keys: sgp_cpf_residency_status, sgp_spr_effective_date, sgp_cpf_contribution_arrangement, sgp_work_pass_type, sgp_shg_funds, sgp_aw_ledger, employment_class, employment_type, employment_period, ea_work_pattern, ea_rest_day, payroll_period, no_pay_leave_dates, salary_deductions, aw_wage_month, date_of_birth, pay_date, pay_frequency, ytd_cpf_accumulator, statutory_fact_change, cpf_age_band_semantics, cpf_age_band_within_month, cpf_cohort_within_month, cpf_leap_day_birthday_basis, shg_funds_within_month; dynamic `cpf:{cohort}:{age_band}`, `cpf_formula:{label}`, `cpf_wage_classification:{key}`, `iras_classification:{key}`, `shg:{fund}`. (c) EF (residency, work pass, SHG, EA facts, class, DOB), PV (CPF rate rows, wage/IRAS classification), SG (mid-month cohort/age transitions, leap-day, unsupported classes PLATFORM_WORKER/SEAFARER/EOR). (d) the form collects all `sgp_*` source fields (NRIC, residency, SPR date, arrangement, work pass + dates + reason, SHG, EA facts, PWM, employment_class, statutory_change_effective_date: countryFieldSpecs.js:472-504). Date of birth: optional on the form. (e) Active SG canonical pack (SG is canonical-pack-only: service.py:1675; missing => `active statutory pack`).

### CH (Switzerland)
(a) `SwitzerlandCalculationBlockedError(MissingComplianceConfigurationError)` switzerland.py:76. (b) ch_alv_proration_rule, ch_annual_salary, ch_date_of_birth, ch_payroll_date, ch_period_hours, ch_weekly_hours, ch_qst_canton, ch_qst_children, ch_qst_church_tax, ch_qst_model, ch_qst_tariff_code, ch_qst_tariff_file, ch_qst_tariff_file_sha256, ch_qst_subject_review, ch_other_employment_pct, ch_fak_canton, ch_fak_scheme, ch_fak_below_federal_minimum, ch_scheme_admin_cost_pct, ch_wage_floor_shortfall, `ch_bvg_plan:{not_assigned|rules_missing|bands_missing|no_matching_band|band_rate_missing|employer_share_invalid}`, `ch_ktg_policy:{rules_missing|rate_missing|share_missing}`, `ch_uvg_policy:{not_assigned|rules_missing}`, `ch_uvg_risk_class:{not_found|bu_rate_missing|nbu_rate_missing}`, dynamic `ch_classification:{obl}:{earning}`, `ch_qst_treatment:`, `ch_absence_*`, `ch_fak_*`, `ch_wage_floor_*`. (c) EF (canton, QST model/children/church, DOB), OS (BVG/KTG/UVG policy assignment, FAK scheme: CHEmployerProfileTab), PV (QST tariff FILE must be ACTIVE: service.py comment 1599-1604, bands), SG (wage-floor types). (d) form only ahv_number/iban/bic (:505-521); rest in SwitzerlandStatutoryProfilePanel (EmployeeDetailPanel.jsx:832), CHFamilyAllowancePanel, CHAbsenceEventsPanel; coverage unverified. (e) employer profile tab, tariff file upload.

### SA (Saudi Arabia)
(a) `SACalculationBlockedError(MissingComplianceConfigurationError)` saudi_arabia.py:116. (b) sa_statutory_profile, sa_cohort, sa_cohort_evidence_ref, sa_worker_class, sa_scope, sa_contributory_wage, sa_deductions, sa_overtime, sa_overtime_underpaid, sa_gosi_branch, sa_gosi_below_minimum, sa_gosi_rate_transition, sa_rounding_precision, `sa_earning_class:{component}`, pay_date, pay_frequency. (c) EF (cohort Saudi/non-Saudi, worker class, evidence), PV (GOSI rates, earning class, minimum), SG (rate transition). (d) form: identity_type, national_id_iqama, iban (:522-528) + SaudiArabiaStatutoryProfilePanel (EmployeeDetailPanel.jsx:811); coverage unverified. (e) Active SA pack (canonical-only).

### ZA (South Africa)
(a) `ZACalculationBlockedError(MissingComplianceConfigurationError)` south_africa.py:101. (b) za_statutory_profile, za_employer_registration, za_employment_type, za_tax_residency, za_tax_number, za_tax_directive, za_override, za_override_stale, za_medical_dependants, za_retirement_fund_contribution, za_uif_excluded, za_uif_exclusion_reason, za_voluntary_additional_paye, za_variable_remuneration_basis, za_paye_band, za_paye_tax_year_date_basis, za_components, za_rounding_precision, za_scope, `za_earning_class:{obligation}:{component}`, date_of_birth, pay_date, pay_frequency. (c) EF (profile, tax number, directive), OS (employer registration: ZAComplianceCentreTab), PV (PAYE bands, earning class). (d) form: national_id, passport_number, tax_number, bank (:569-580) + SouthAfricaStatutoryProfilePanel (EmployeeDetailPanel.jsx:473-508, 814); DOB: base form optional. (e) employer registration, Active pack.

### BR (Brazil)
(a) `BrazilCalculationBlockedError(MissingComplianceConfigurationError)` brazil.py:114 (alias BRBlock). (b) BR_MISSING_INPUT (brazil_inputs.{competence_month, rat_pct, fap_factor, third_party_pct, cprb_opted, financial_sector, esocial_category, earnings} brazil.py:498-528, 586-590), BR_UNSUPPORTED_CATEGORY (esocial_category not 101/103), BR_CONTENT_YEAR_UNAVAILABLE, BR_BELOW_MINIMUM_WAGE, BR_ENGINE_RUBRIC_UNKNOWN, BR_ENGINE_INCIDENCE_UNSUPPORTED; plus `labor.py` ValueError days_worked. (c) OS (rat_pct, fap_factor, third_party_pct, cprb, financial sector = employer facts), EF (esocial_category, earnings rubrics), PV (content year). (d) form: cpf, pis_nis, rg, ctps, pix/bank (:550-568) + BrazilStatutoryProfilePanel (EmployeeDetailPanel.jsx:336,409,808) and BRComplianceCentreTab/BRReadinessPanel; coverage of the employer fact set unverified.

### NL (Netherlands)
(a) `NetherlandsCalculationBlockedError(MissingComplianceConfigurationError)` netherlands.py:71 (alias NLBlock; wage_tax.py defines its own NLBlock: unverified base) plus `NLError(Exception)`. (b) (message-style keys, netherlands.py:108,168,179 and jurisdictions/netherlands/*): nl_payroll_period, nl_period_max, wage-tax table colour not recorded on employee, no matching wage-tax/special-remuneration row, nl_anonymous_rate_pct, nl_aow_age_years + employee_date_of_birth, Zvw path not recorded / no certified strategy (NL-019), premium rates (Aof/Whk) not configured (NL-018), nl_sick_pay_pct, nl_vacation_allowance_pct, nl_transition_payment_cap/_month_frac, WKR treatment missing (NL-022), company car first-admission/vehicle class/cap (NL-024/025), expat threshold/allowance (NL-026), minimum-wage hours/age (NL-041), sick-pay policy below statutory (NL-042), VCR stale snapshot, GREEN-table payments not certified (NL-001). (c) EF (table colour, Zvw path, DOB), PV (tables, rates, caps), OS (pension scheme, sick-pay policy), SG (GREEN table). (d) form: bsn, iban, bic (:529-536) + NetherlandsStatutoryProfilePanel (EmployeeDetailPanel.jsx:366, 802); coverage unverified. (e) Wage-tax table files imported (not TaxSlab; service.py:1609), NLComplianceCentreTab.

### PL (Poland)
(a) `PLCalculationBlockedError(MissingComplianceConfigurationError)` jurisdictions/poland/errors.py:13. (b) PL_SIMPLE_MODE_UNSUPPORTED, PL_PACK_UNSIGNED, PL_ROW_MISSING, PL_TABLE_EMPTY, PL_ROUNDING_PENDING, PL_POLICY_PENDING, PL_PAY_DATE_MISSING, PL_PROFILE_MISSING, PL_PROFILE_NOT_ACTIVE, PL_REGISTRATION_MISSING, PL_REGISTRATION_NOT_ACTIVE, PL_CONTRACT_UNSUPPORTED, PL_FREQUENCY_UNSUPPORTED, PL_NON_RESIDENT_UNSUPPORTED, PL_MULTI_TITLE_UNSUPPORTED, PL_A1_UNSUPPORTED, PL_FACT_MISSING, PL_COVERAGE_UNKNOWN, PL_ACCIDENT_RATE_MISSING, PL_FUND_APPLICABILITY_UNKNOWN, PL_FUND_EXEMPTION_UNSIGNED, PL_PPK_STATE_MISSING, PL_PPK_RATE_INVALID, PL_PPK_DECLARATION_INVALID, PL_COMPONENTS_UNMAPPED, PL_COMPONENTS_MISMATCH, PL_COMPONENT_UNKNOWN, PL_EARNING_CLASS_REVIEW, PL_EARNING_CLASS_MISSING, PL_YTD_MISSING, PL_PIT2_INVALID, PL_PIT0_PARTIAL_UNSIGNED, PL_HIGHER_RATE_UNSIGNED, PL_DECLARATION_CONFLICT, PL_OVERTIME_EVENTS_MISSING/_EVENT_INVALID/_DOUBLE_PREMIUM/_MISMATCH, PL_PERIOD_MISSING, PL_SICKNESS_EPISODE_MISSING/_INVALID, PL_BENEFIT_BASE_MISSING, PL_SICK_PAY_MISMATCH (errors.py:29-68; `keyed()` adds `:detail`). Non-block exceptions (NEGATIVE_NET, ANNUAL_CAP_CROSSED, PPK_ANOMALY, MIN_WAGE_*, PAY_DATE_LATE) ride on `pl_result["exceptions"]` and stop run approval, not calculation.
(c) EF (profile, PIT-2, PPK declaration, coverage, contract type), OS (registration, accident rate, fund applicability), PV (rows/tables/rounding/policy, PACK_UNSIGNED), PS (pack signed/Active), SG (non-resident, multi-title, A1, higher-rate). (d) form: passport_number, iban only (:581-587) + PolandStatutoryProfilePanel (EmployeeDetailPanel.jsx:552,823) and PLComplianceCentreTab; coverage unverified. NB Poland/Malaysia/Belgium still reference signing (`*_PACK_UNSIGNED`) whereas JP, ES had gates removed: unverified current behaviour.

### MY (Malaysia)
(a) `MYCalculationBlockedError(MissingComplianceConfigurationError)` jurisdictions/malaysia/errors.py:19. (b) MY_ENGINE_NOT_BUILT, MY_SIMPLE_MODE_UNSUPPORTED, MY_PAY_DATE_MISSING, MY_PERIOD_MISSING, MY_PROFILE_MISSING, MY_PROFILE_NOT_ACTIVE, MY_REGISTRATION_MISSING, MY_REGISTRATION_NOT_ACTIVE, MY_UNSUPPORTED_CONTRACT, MY_UNSUPPORTED_DOMESTIC, MY_PAY_FREQUENCY_UNSUPPORTED, MY_COMPONENTS_UNMAPPED, MY_COMPONENT_UNKNOWN, MY_COMPONENTS_MISMATCH, MY_OBLIGATIONS_BLOCKED, MY_PACK_UNSIGNED, MY_ROW_MISSING, MY_TABLE_EMPTY, MY_SCHEDULE_ROW_MISSING, MY_POLICY_PENDING, MY_POLICY_NOT_SUPPORTED, MY_EARNING_CLASS_MISSING, MY_EARNING_CLASS_REVIEW, MY_FACT_MISSING, MY_FACT_CONFLICT, MY_EPF_AGE_TRANSITION, MY_EPF_VOLUNTARY_EXCESS_UNSUPPORTED, MY_EPF_ABOVE_SCHEDULE, MY_HRD_CATEGORY_NOT_IN_FORCE, MY_PCB_SPEC_NOT_ARCHIVED, MY_TERRITORY_UNRESOLVED/_CONFLICT/_TRANSFER, MY_OVERTIME_EVENTS_MISSING/_EVENT_INVALID/_DOUBLE_EVENT/_MISMATCH (errors.py:39-81). Exceptions (non-blocking): MIN_WAGE_BREACH, MIN_WAGE_NOT_EVALUATED, NEGATIVE_NET.
(c) EF (profile, residency/EPF category, DOB for EPF age), OS (registration; HRD category), PV (schedules/rows), SG (PCB spec not archived, voluntary excess, domestic). (d) form: passport_number, swift_bic, bank_account (:588-596) + MalaysiaStatutoryProfilePanel (EmployeeDetailPanel.jsx:573,826) + MYComplianceCentreTab; coverage unverified.

### BE (Belgium)
(a) `BECalculationBlockedError(MissingComplianceConfigurationError)` jurisdictions/belgium/errors.py:15. (b) BE_SIMPLE_MODE_UNSUPPORTED, BE_ENGINE_NOT_BUILT, BE_CONTENT_PENDING, BE_FEATURE_BLOCKED, BE_ROW_MISSING, BE_TABLE_EMPTY, BE_ROUNDING_KEY_INVALID, BE_BSSC_PENDING, BE_PACK_MISSING, BE_REGISTRATION_MISSING/_NOT_ACTIVE/_UNVERIFIED, BE_EMPLOYER_CATEGORY_UNSUPPORTED, BE_PROFILE_MISSING/_NOT_ACTIVE, BE_WORKER_CATEGORY_UNSUPPORTED, BE_WORKER_CODE_UNSUPPORTED, BE_SPECIAL_STATUS_UNSUPPORTED, BE_FACT_MISSING, BE_CONTRACT_UNSUPPORTED, BE_FREQUENCY_UNSUPPORTED, BE_PAY_BASIS_UNSUPPORTED, BE_CLASSIFICATION_MISSING/_NOT_ACTIVE, BE_JOINT_COMMITTEE_MISSING, BE_AGREEMENT_INVALID, BE_UNIT_INVALID, BE_SCHEDULE_MISSING/_AMBIGUOUS, BE_MID_PERIOD_CLASSIFICATION_CHANGE, BE_SECTOR_AGREEMENT_MISSING, BE_SCALE_INPUT_MISSING, BE_PAY_DATE_MISSING, BE_FORMULA_INVALID, BE_BAND_NOT_FOUND, BE_COMPONENT_UNKNOWN, BE_COMPONENTS_MISMATCH, BE_EARNING_CLASS_MISSING/_REVIEW/_CONFLICT, BE_SOURCE_PERIOD_MISSING, BE_MULTI_LINE_UNSUPPORTED, BE_NON_RESIDENT_UNSUPPORTED, BE_YTD_MISSING, BE_DECLARATION_INVALID, BE_SPECIAL_160_UNKNOWN, BE_COMPONENT_UNMAPPED, BE_REDUCTION_UNSUPPORTED, BE_BENEFIT_IN_KIND_UNSUPPORTED, BE_ONSS_RATE_TABLE_MISSING / _FILE_UNATTESTED / _UNSIGNED / _ROW_MISSING / _FLAT_UNSUPPORTED / _PERSONAL_UNSUPPORTED / BE_ONSS_FACT_MISSING / BE_ONSS_TYPE_UNRESOLVED / _AMBIGUOUS / BE_ONSS_RATE_MARKERS_MIXED, BE_SECTOR_MINIMUM_UNVERIFIED, BE_SCALE_ROW_MISSING, BE_MINIMUM_WAGE_BREACH, BE_INDEXATION_ABOVE_LIMIT (errors.py:33-115); exceptions BE_NEGATIVE_NET, BE_REDUCTION_CAPPED.
(c) EF (profile, worker category/code, joint committee, classification), OS (employer registration, employer category, ONSS employer facts), PV (ONSS rate files, sector scales, tables), PS (rate file attested/signed; Block M engine on hold per project memory), SG (BIK, reductions, multi-line, non-resident). (d) form: iban (:597-602) + BelgiumStatutoryProfilePanel (EmployeeDetailPanel.jsx:595,829) + BEComplianceCentreTab; coverage unverified.

### ES (Spain)
(a) `ESCalculationBlockedError(MissingComplianceConfigurationError)` jurisdictions/spain/errors.py:12. (b) ES_SIMPLE_MODE_UNSUPPORTED, ES_RATE_MISSING (e.g. `:irpf`), ES_EMPLOYEE_FACT_MISSING:{contract_type | contribution_group (1-11) | extra_pay_policy | extra_pay_annual_amount | extra_pay_months | overtime_kind | days_in_alta | date_of_joining | period | pay_date | <field> not an amount}, ES_OUT_OF_SCOPE, ES_PART_TIME_NOT_SUPPORTED, ES_DAILY_GROUP_NOT_SUPPORTED (groups 8-11), ES_AT_EP_RATE_MISSING, ES_BELOW_SMI (errors.py:29-36; spain.py:65-128; bases.py:29-45; extra_pay.py:24-37; social_security.py:29-71).
(c) EF (contract type, contribution group, extra pay policy/amount/months, overtime kind, DOJ), OS (AT/EP premium tariff is the EMPLOYER's own tariff but is collected per employee: `at_ep_rate`), PV (IRPF/SS rows), SG (part-time hourly bases G-04, daily groups G-05).
(d) YES: the employee form collects contract_type, contract_end_date, contribution_group, work_pattern, extra_pay_policy/_annual_amount/_months, overtime_kind, at_ep_rate, family situation, children, disability, irpf_voluntary_rate (countryFieldSpecs.js:649-695), i.e. the facts ES blocks on. Part-time (G-04) blocks by design.
(e) Active ES pack (canonical-only, service.py:1675).

### HK (Hong Kong)
(a) `HongKongCalculationBlockedError(MissingComplianceConfigurationError)` jurisdictions/hong_kong/common.py:16 (service writes per-employee blocked rows with code `HK_{KEY}`: service.py:21985-21990 area). (b) statutory_profile, pay_date, earning_classification, `earning_classification:{component}`, `earning_code:{code}`, `earning_sources:{family}`, date_of_birth, date_of_joining, employment_relationship, mpf_age_boundary, mpf_contribution_day_deferral, mpf_exemption_code, mpf_exemption_evidence, salaries_tax_allowance/_deduction/_election/_rates, smw_hourly_rate, smw_hours_record_cap_monthly, smw_rate_overlap, annual_leave_scale, statutory_holiday_calendar, eo_* (maternity/paternity/continuous contract), average_wage_*, termination_* , sp_lsp_daily_rated_days, pre_transition_wage, offset_type, pay_basis; plus codes HK_IDENTITY_MISSING, HK_PACK_INCOMPLETE, HK_OVERTIME_RATE_NOT_RECORDED, HK_IRD_TIMING_INCOMPLETE (preflight). (c) EF (profile, DOB/DOJ, MPF exemption evidence, termination facts), PV (SMW rates, allowance tables, leave scale, holiday calendar), PS (pack complete: HK_PACK_INCOMPLETE; HK refuses ambiguous overlapping Active packs: service.py:1676-1684), OS (employer ID/IRD timing).
(d) form: hkid, passport, mpf_member_account, bank code/branch (:697-706) + HKStatutoryProfilePanel (EmployeeDetailPanel.jsx:309,638,796) + HK Compliance Centre; coverage unverified.

---------------------------------------------------------------------
## Open questions
---------------------------------------------------------------------
1. Is the live production JP pack seeded and Active, and are the authority tables (NTA withholding, Kyokai rates, SMR grades, minimum wages, public holidays) loaded? In the repo they are EMPTY by design (japan_content.py:460-512) and `jp_wht_rounding` is PENDING_G1. If not loaded, no JP salary payslip can calculate whoever fills the employee data. I could not check any database.
2. Does `OT_BASE:SALARY` / `MIN_WAGE:SALARY` REVIEW in the seeded earning classes really block every salary payslip? Derived from japan.py:348-353 and japan_content.py:547-565; a re-seed or Super Admin edit may already have changed those rows. Not executed.
3. How are `ctx.basic` / `ctx.overtime` / `ctx.gross` produced for a JP employee (CTC split into basic/HRA/special allowance)? If HRA or special allowance is non-zero it becomes `OTHER_EARNINGS`, which is REVIEW for WHT/SI/EI and blocks. Not traced in service.py.
4. Preview resolves JP rows as of `period_end`; the run as of `pay_date`. Intentional? (service.py:21721-21725 vs japan_service.py:503-507.)
5. Run generation: confirmed by reading that no JP-specific catch exists; one blocked JP employee refuses the whole generation (400). Should JP get FAILED sentinels like DE/MX? Not tested.
6. Is a BONUS run creatable anywhere in the UI? `jpPaymentKind` has no frontend hit; the schema allows it (schemas.py:1174). Also `jp_components` cannot be stored on an employee (JP FIELD_SPECS empty), so BONUS/ALLOWANCE/COMMUTING components cannot be fed in from the UI at all.
7. Where is `workers_comp_rate_class` entered (model has it, UI list does not)? Not needed by the run calc.
8. Care insurance: should `care_state` be derived from DOB (40-64) instead of being a manual flag that silently charges nothing when left empty? Same for child-support (no NOT_COVERED option, empty = not charged).
9. Single-admin orgs cannot approve any JP record (four-eyes). Is the expected org always at least two admins?
10. JP not in `_CANONICAL_PACK_ONLY_COUNTRIES` (service.py:1675): does every new JP org get `active_pack_id` set automatically, or must Super Admin run "Apply Tax & Sync Rates" per org? I did not find an automatic step.
11. Pack year: JP-PAYROLL-2026 ends 2026-12-31 and today is 2026-12-04, so January 2027 payroll has no pack; EI FY2026 rows end 2027-03-31.
12. Is the generic Super Admin pack editor able to add JP rows (JP tabs are read-only per japanComplianceConfig.jsx:9-10 comment "Read-only views")? Not verified how the 47-prefecture tables would be loaded in practice.
13. Part 2 unverified items: field-by-field comparison of each statutory-profile panel against the engine's required facts (done only for ES, SG, SE, AU, CA, IE); NL/BE/PL/MY/ZA/SA/CH/BR/IT/HK/DE listed only by "panel exists"; IE MyFutureFund status and RPN entry point; what generic handler returns for `IrelandCalculationBlockedError`/`AuScheduleNotYetImplementedError` in generation; whether the no-block countries (IN, US, UK, Caribbean, PR) have service-level preflight blocks.
