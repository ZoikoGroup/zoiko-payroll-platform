# Year-end 2027 pack checklist (for the compliance team)

Written 2026-12-04. January 2027 payroll starts about four weeks after this date and most packs end on **2026-12-31**. This checklist is in
order of urgency. It contains **no statutory values**: every value is entered from the official source by the compliance team and approved by
a second person. Anything marked "confirm" must be checked against the live data first.

## 0. Check where we are (read only)

```
python backend/scripts/report_pack_windows.py --as-of 2026-12-04            # every country, most urgent first
python backend/scripts/report_pack_windows.py --as-of 2027-01-02 --csv      # what January looks like today
```

Both run in one READ ONLY transaction and print nothing secret. The same list is in Super Admin > Compliance > **Pack completeness**.
Statuses: BLOCKED NOW, NO PACK, OVERLAP, SUCCESSOR NEEDED, GAP, ACTIVATE SUCCESSOR, CHECK SUCCESSOR DATES, NO END DATE, OK.

## 1. The four ways a country gets fixed

| Status | What to do |
|---|---|
| **SUCCESSOR NEEDED** | Create the 2027 pack (new version from the 2026 pack, then change what changed), enter every changed value from the official source, approve, activate, effective the day after the 2026 pack ends. |
| **ACTIVATE SUCCESSOR** | The pack exists (Approved or Draft). Finish and approve it, then activate it before the current one ends. |
| **GAP** | A pack exists but starts too late. Correct its start date to the day after the current pack ends, or add a bridging pack. |
| **CHECK SUCCESSOR DATES** | A successor's dates are wrong (it starts before the current one ends or more than 12 months later). Correct the dates, then treat it as ACTIVATE SUCCESSOR. |
| **BLOCKED NOW** | Approve and activate the pack that already exists (or create it). Nothing can be paid until then. |
| **OVERLAP** | Two Active packs cover one date. The engine refuses this (Hong Kong): end-date one. |
| **NO END DATE** | Never blocks, but confirm the values are still current for 2027; if not, end-date and replace. |

## 2. The two-person approval steps in Super Admin

1. **Preparer** (Super Admin A): Compliance > the country > create the new pack version as **Draft**; set `effective_from` to the day after the current pack's `effective_to` (for a calendar-year pack: 2027-01-01); enter or import every row with its **source** (document, edition, retrieval date). Never copy last year's value forward without checking it.
2. Check **Pack completeness** for the country: it must show "the pack has everything payroll needs from it" (the engine's own required-key list) and no SPEC GAP you can fix.
3. **Approver** (Super Admin B, a different person; the approver may not be the last editor): review the sources, **Approve**.
4. **Activate** (country gates apply: Singapore and Mexico need their G1-G8 sign-offs, Japan its gate list, see the country's runbook). Set the 2026 pack's `effective_to` to 2026-12-31 so exactly one Active pack covers any date (Hong Kong refuses two).
5. Do not delete or edit an Active pack. Rolling back means moving the previous version back to Active.

## 3. In order of urgency

### Now
- **ES (Spain)**: ES-PAYROLL-2026 is still **Draft**: BLOCKED NOW. Approve and activate it, then create the 2027 pack. Source: Seguridad Social contribution bases and rates (annual order) and AEAT withholding rules. Confirm the edition in the Spain source register (`docs` Spain notes / pack sources).

### Before 2026-12-31 (payroll for January 2027)
| Country | Action | Official source (confirm the edition in the country's source register) |
|---|---|---|
| **CH** | **GAP 2027-01-01 to 2027-06-30**: the successor is Draft from 2027-07-01. Fix its start date or add a Jan-Jun pack. | ESTV / AHV-IV-EO-ALV contribution rates (BSV); cantonal withholding tariffs |
| **BE** | BE-PAYROLL-2027 is **Approved**, not Active: record the approver, activate before 2026-12-31. Supply the values still waiting for source documents (46). | SPF Finances (Annex III withholding), ONSS/RSZ (see `docs/belgium`) |
| **US, CA** | 2027 pack | IRS Pub. 15 / 15-T and SSA wage base; CRA T4127 and provincial authorities |
| **DE** | 2027 pack plus the statutory ceilings (RV_ALV, GKV_PV, ...) | BMF Programmablaufplan, BMAS social-insurance figures (`docs/GERMANY_PAP_SOURCE_PROVENANCE.md`, `docs/GERMANY_PAP_ACTIVATION_RUNBOOK.md`) |
| **FR** | 2027 pack; load the neutral PAS grid (0 rows today); organisations enter PAS rates from the DGFiP rate return | DGFiP neutral grid, URSSAF rates (`docs/FRANCE_PAS_DATA_RUNBOOK.md`) |
| **IE, PL, NL** | 2027 pack. NL also needs the 2027 wage-tax table files. PL: 7 pending items. | Revenue (Ireland); ZUS / Ministry of Finance (Poland); Belastingdienst tables and UWV premiums (Netherlands) |
| **MX** | 2027 pack (the UMA is also updated every February). Two packs are Active today: make sure exactly the intended one is. | SAT (ISR tables), IMSS, INEGI/DOF (UMA); see `docs/mexico` |
| **JP** | 2027 pack plus the entries still empty today: NTA withholding tables, health insurance rates, standard monthly remuneration (16 pending), earning classes at REVIEW. | NTA withholding tables, health-insurance association rates, MHLW pension (`docs/japan`; list in matrix section 11) |
| **MY** | 2027 pack plus the 18 pending items. **PCB is a spec gap**: waiting on the HASiL specification; nobody can enter it. | HASiL PCB computerised calculation specification; KWSP, PERKESO, HRD Corp |
| **SA** | 2027 pack (6 required policy keys) | GOSI |
| **BR** | **Engineering item first: see section 3A.** The catalog has no 2027 rows, so Brazil blocks for any 2027 date until they are added in code; then renew the pack. | Receita Federal (IRRF), INSS table and Portaria, FGTS law, minimum-wage decree (`docs/brazil/sources`) |
| **SE, SG** | Successor is already Active from 2027-01-01: verify with the report. SG: record the **employment class** on every SG employee first (each one without it blocks the Singapore run). | Skatteverket; CPF Board and IRAS (`docs/SINGAPORE_*`) |

### Spring 2027
| Deadline | Country | Action |
|---|---|---|
| **2027-02-28** | **ZA** | Pack for the tax year starting 2027-03-01 (12 pending special cases). Source: SARS tax tables, UIF/SDL. |
| **2027-03-31** | **HK** | No successor, one Active pack today: create it. Check the two packs never overlap. Source: IRD, MPFA (`docs/hk-evidence`). |
| **2027-03-31** | **NZ** | The Draft successor is dated **2028-08-06** (likely an entry error): fix the dates. PAYE tables are empty today (matrix section 11). Source: IRD payroll specification. |
| **2027-03-31** | **IN** | The successor is Draft from 2027-04-01: finish, approve, activate. |
| **2027-04-05** | **UK** | No successor: create the pack for 2027-04-06. Source: HMRC rates and thresholds. |
| **2027-06-30** | **AU** | 9 packs end here: create the successor. Source: ATO schedules and the super guarantee rate. |

### No end date: confirm 2027 values
AE, BB, BS, DO, GY, KY, PR, TT never block, but may silently keep applying 2026 values. Confirm each value is still current for 2027; AE also needs `ae_gcc_sa` rates (no source given: spec gap). IT and JM: confirm with the report.

## 3A. ENGINEERING ITEM (separate from the compliance work): Brazil 2027 content catalog, due before 2027-01-01

**BR 2027 content catalog rows (INSS / FGTS / CPP etc.) must be added in code from official sources, plus the BR 2027 pack, before 2027-01-01.**
This is a code change and a release, not a Super Admin data entry: the Brazil engine reads every statutory value from the catalog
`backend/app/modules/payroll/engine/countries/brazil_content.py` (`BR_CONTENT_ROWS`), not from the pack, and every row there is dated
2026-01-01 to 2026-12-31. With no 2027 rows the engine blocks every Brazilian calculation dated 2027 with `BR_CONTENT_YEAR_UNAVAILABLE`
(correct and safe, but it means no Brazil payroll). Brazil has 0 active employees in production today, so nothing is paid wrongly; this is about
being ready. Source files already saved for 2026 are in `docs/brazil/sources/` (with `SOURCES_MANIFEST.csv`); each 2027 value needs the
2027 edition saved there the same way, reviewed by a human (the G1 review), and cited by source code.

Catalog entries that need 2027 rows (rule type: keys; source code, document, official source):

| Rule type | Keys | Source in the catalog | Official source for 2027 |
|---|---|---|---|
| `BR_INSS_BAND` | B1, B2, B3, B4 (bands, rates, ceiling) | S1 INSS monthly contribution table; A4 | INSS monthly contribution table for 2027 and the annual Portaria Interministerial MPS/MF that sets it |
| `BR_IRRF_TABLE` | T1 to T5, `DEDUCTION_DEPENDENT`, `DEDUCTION_SIMPLIFIED` | S2 Receita Federal Tributacao 2026 | Receita Federal IRRF table for 2027 |
| `BR_IRRF_REDUCTION` | `ZERO_BAND`, `PHASE_OUT` | A1 Lei 15.270/2025 (art. 3-A, Lei 9.250); S3 worked examples | Lei 15.270/2025 as applied for 2027; confirm whether the parameters change |
| `BR_MIN_WAGE` | MONTHLY, DAILY, HOURLY | S4 Decreto 12.797/2025 | The 2027 minimum-wage decree |
| `BR_SAL_FAMILIA` | QUOTA and the remuneration ceiling | S5 INSS salario-familia limit | INSS salario-familia limit and quota for 2027 |
| `BR_FGTS_RATE` | ORDINARY, APPRENTICE | A3 Lei 8.036/1990 art. 15 | The same law: confirm the rates are unchanged, then add dated 2027 rows |
| `BR_CPP_RATE` | STANDARD, FINANCIAL_ADDON, `CPRB_2026`, `CPRB_2026_REVENUE_FACTOR` | A2 Lei 8.212/1991 art. 22; S8 Lei 14.973/2024 | Lei 8.212 art. 22 (standard and financial add-on); the Lei 14.973/2024 CPRB transition schedule for the 2027 step (the `CPRB_2026*` keys become the 2027 step) |
| `BR_VT_RATE` | MAX_DEDUCTION | A5 Lei 7.418/1985 art. 4 | Same law: confirm unchanged, add a dated 2027 row |
| `BR_LABOR` | OVERTIME_50, OVERTIME_100, NIGHT_PREMIUM, NIGHT_HOUR_MINUTES, DSR | A6 CLT (Lei 5.452/1943); A7 Lei 605/1949 | Same laws: confirm unchanged, add dated 2027 rows |
| `BR_RAT_FAP` | RAT_LEVE, RAT_MEDIO, RAT_GRAVE, FAP_MIN, FAP_MAX | A2 Lei 8.212 art. 22; S11 eSocial S-1.3 layouts | Lei 8.212 art. 22 and the eSocial layout / FAP publication for 2027 (these rows only validate what each employer enters) |

Also in the same release:
- **Module-level constants pinned to 2026** in `brazil_content.py` (`_AS_OF_2026`, `INSS_2026_BRACKETS`, `MINIMUM_WAGE_*`, `INSS_CEILING`, `MAX_INSS_CONTRIBUTION`, the FGTS / CPP / salario-familia / IRRF deduction constants, `BRAZIL_TAX_YEAR`, `BRAZIL_EFFECTIVE_DATE`) and the import-time check of the INSS maximum against the published figure must move to the 2027 rows; `CONTENT_HASH` changes with them.
- **Unsourced constants hardcoded in code** (against the "no hardcoded statutory values" rule): `CPRB_2026_SERVICE_RETENTION` (0.035), `FGTS_TERMINATION_FINE_RATE` (0.40) and `FGTS_MUTUAL_TERMINATION_FINE_RATE` (0.20) are marked UNSOURCED in the file; they need a source and a dated row, or must stay out of any calculation.
- **Tests and certification:** the tests that pin 2026 values (golden vectors, `tests/test_brazil_*`) need 2027 counterparts.
- **The Brazil pack:** create, approve (second Super Admin) and activate `BR-PAYROLL-2027` effective 2027-01-01 after the catalog release (the database pack mirrors the catalog; the engine reads the catalog).
- **Each Brazilian employer** (an organization action, once 2027 content exists) must record its 2027 RAT / FAP risk assignment, otherwise that employer's employees block with `BR_RAT_MISSING`.

## 4. Verify afterwards

1. `python backend/scripts/report_pack_windows.py --as-of 2027-01-02`: the country must show **OK** (or NO END DATE with values confirmed).
2. Super Admin > Compliance > Pack completeness > the country: "the pack has everything payroll needs from it", and no OVERLAP.
3. On a **test organization** of that country: Payroll Runs > new run for a January 2027 pay date. The Readiness panel shows nothing under "Waiting on Zoiko compliance"; Preview shows calculated rows, not blocked ones.
4. `python backend/scripts/report_payroll_readiness.py --org-id <TEST ORG> --country <CC> --pay-date 2027-01-29`.
5. For Brazil also run `python backend/scripts/report_br_zero_contributions.py` (a payslip with INSS or FGTS at zero must never exist).

## 5. Things code cannot fix

Official values and their approval (compliance), the HASiL PCB specification (Malaysia), Mexico decisions D-01, D-02, D-03, D-17, D-19, and the SG-002 / SG-043 owner decisions. Engineering is needed for countries whose content lives in a code catalog (Brazil, France, UAE, New Zealand, Japan, Mexico): a 2027 release must ship the sourced 2027 rows next to the pack data.
