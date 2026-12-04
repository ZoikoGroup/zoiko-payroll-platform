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
| **BR** | **Needs engineering as well as the pack.** The engine reads its INSS / FGTS / CPP / IRRF content from the code catalog `brazil_content` (2026 only); with no 2027 rows Brazil blocks for any 2027 date. Add sourced 2027 rows, then renew the pack. | Receita Federal (IRRF), the INSS ceiling ordinance, FGTS law, the minimum-wage decree (`docs/brazil`) |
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

## 4. Verify afterwards

1. `python backend/scripts/report_pack_windows.py --as-of 2027-01-02`: the country must show **OK** (or NO END DATE with values confirmed).
2. Super Admin > Compliance > Pack completeness > the country: "the pack has everything payroll needs from it", and no OVERLAP.
3. On a **test organization** of that country: Payroll Runs > new run for a January 2027 pay date. The Readiness panel shows nothing under "Waiting on Zoiko compliance"; Preview shows calculated rows, not blocked ones.
4. `python backend/scripts/report_payroll_readiness.py --org-id <TEST ORG> --country <CC> --pay-date 2027-01-29`.
5. For Brazil also run `python backend/scripts/report_br_zero_contributions.py` (a payslip with INSS or FGTS at zero must never exist).

## 5. Things code cannot fix

Official values and their approval (compliance), the HASiL PCB specification (Malaysia), Mexico decisions D-01, D-02, D-03, D-17, D-19, and the SG-002 / SG-043 owner decisions. Engineering is needed for countries whose content lives in a code catalog (Brazil, France, UAE, New Zealand, Japan, Mexico): a 2027 release must ship the sourced 2027 rows next to the pack data.
