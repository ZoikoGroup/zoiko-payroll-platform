# France PAS data runbook

Audience: compliance / Super Admins who must make France payroll calculate. Applies to Bug 10 (France preview).

## 1. What was code and what is data

| | |
|---|---|
| **Code (fixed)** | The France run preview returned HTTP 500. A France employee with no PAS record is *correctly* blocked (`PAS_NOT_RESOLVED`), but the blocked row failed the endpoint's response validation. It now returns HTTP 200 with each employee blocked and a run-level reason. |
| **Data (this runbook)** | Production has the active pack `FR-PAYROLL-2026` with 152 contribution rates but **0** `FR_PAS_NEUTRAL` tax-slab rows (no neutral grid) and **0** `payroll_fr_pas_rates` rows (no employee has a PAS record). Until both exist, every France employee stays blocked, which is the legally correct outcome: nobody may be guessed a PAS rate (FR-008, FR-009, ZP-FR-ENG-001 §4). |

Nothing in the repository contains the official neutral grid or any PAS rate. No loader or seed existed for the grid
(`scripts/seed_france_canonical_packs.py` seeds contribution rates only), so one was added: `scripts/load_fr_pas_neutral_grid.py`.

## 2. What data is needed, and who enters it

1. **The neutral PAS grid** (pack content): `FR_PAS_NEUTRAL` rows in table `payroll_tax_slabs`, attached to the France tax pack.
   Entered by a Super Admin (loader script below, or Super Admin > Compliance > France > Tax Slabs).
2. **A PAS record per employee** (worker data), table `payroll_fr_pas_rates`: either
   - `PERSONALIZED`: the rate the DGFiP sent in its CRM message, with provenance, or
   - `NEUTRAL`: no percentage; the engine takes the band from the grid by the pay date. (An employee with **no** record is blocked
     with `PAS_NOT_RESOLVED` even when the grid exists: the grid alone does not unblock anyone.)
3. **Establishment data** (only if missing): employer profile, establishments (SIRET) and establishment rate packs (AT/MP rate,
   versement mobilité, FNAL / CFP class). A missing one blocks with `ESTABLISHMENT_INCOMPLETE`. Check before assuming it is fine.

Read-only checks (pgAdmin, safe):
```sql
-- grid rows in the active France pack
SELECT p.pack_id, p.version, p.status, count(s.*) FILTER (WHERE s.rule_type = 'FR_PAS_NEUTRAL') AS grid_rows
FROM payroll_jurisdiction_packs p LEFT JOIN payroll_tax_slabs s ON s.jurisdiction_pack_id = p.id
WHERE p.jurisdiction_country = 'FR' GROUP BY 1,2,3;
-- PAS records per organisation
SELECT organization_id, rate_type, status, count(*) FROM payroll_fr_pas_rates GROUP BY 1,2,3;
-- establishment data per organisation
SELECT organization_id, count(*) FROM payroll_fr_establishment_rate_packs GROUP BY 1;
```

## 3. Step A: obtain the official 2026 neutral grid

Compliance obtains the **barème des taux neutres de prélèvement à la source** for 2026 from the DGFiP / BOFiP publication and records its
exact document identifier and publication date. `engine/countries/france.py` (FR-009) expects the grid to change on **1 May 2026**, so
there are normally two periods: 1 Jan to 30 Apr 2026 and 1 May to 31 Dec 2026. Do not type the figures from memory or from a third-party page.
The platform stores the document id and date next to every row.

## 4. Step B: prepare the file

CSV (UTF-8, header row) or a JSON list of objects:

```
min_amount,max_amount,rate_pct,effective_from,effective_to
<band lower bound>,<band upper bound or empty for the last band>,<rate as a percentage number>,<ISO date>,<ISO date>
```
One block of rows per period. Bands are on the **monthly PAS base**: they start at 0, are contiguous, and the last one has an empty `max_amount`.

## 5. Step C: load it (run where the database is reachable)

The production database cannot be reached from a developer laptop (the connection times out). Run the loader from **GCP Cloud Shell**
(or a one-off Cloud Run job / a VM in the database's network; with Cloud SQL use the Cloud SQL Auth Proxy and point the URL at it):

```bash
git clone <repository> zoiko && cd zoiko/backend && git checkout <the released commit>
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
export PAYROLL_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:PORT/DBNAME'   # from Secret Manager; never commit it

# 1. file shape only (no database)
python -m scripts.load_fr_pas_neutral_grid --file fr_pas_grid_2026.csv --source "<BOFiP/DGFiP document id>, <date>" --validate-only
# 2. DRY RUN against the real pack (default; reads, writes nothing): shows the bands, the pack, the mode
python -m scripts.load_fr_pas_neutral_grid --file fr_pas_grid_2026.csv --source "<BOFiP/DGFiP document id>, <date>"
# 3. APPLY. The Active pack is never edited in place: --new-version creates the next Draft through the governed flow
python -m scripts.load_fr_pas_neutral_grid --file fr_pas_grid_2026.csv --source "<BOFiP/DGFiP document id>, <date>" \
    --apply --actor-email <super admin email> --new-version 1.1
```
What `--apply` does: validates the grid again; creates Draft `FR-PAYROLL-2026 v1.1` (cloning the live contribution rates), writes each band through
`service.upsert_canonical_tax_slab` (rule type `FR_PAS_NEUTRAL`, the band bounds in `min_amount` / `max_amount`, the rate in `rate_pct`,
the period in `effective_from` / `effective_to`, the source in `tax_formula`), and records the actor and the source in the audit trail
(`payroll_tax_configuration_audit`). It is idempotent (re-running skips identical rows) and refuses if the pack is not editable and no
`--new-version` is given. It never approves or activates anything.

## 6. Step D: approve and activate (Super Admin > Compliance > France)

1. A **different** Super Admin from the one who ran the loader reviews v1.1 and presses **Approve** (four-eyes: the approver may not be the last editor).
2. Two Active versions with overlapping dates are refused ("supersede it before activating a new version"), so move v1.0 to a
   non-Active status and set v1.1 **Active** straight after, in one sitting. While neither is Active France previews block.
3. France is not on the "source evidence + golden" gated list, but record the source document on the pack as usual.

## 7. Step E: PAS records per employee (entered and approved by the organisation's Org Admin / Payroll Admin)

**Where:** Payroll > Employer statutory > France > **PAS rates** (org admin or payroll admin). Source document: the employee's DGFiP rate return / CRM message.

- Enter one rate per employee (**Save & approve**), or **Import PAS rates** (template in Excel or CSV; a check of every row is shown before anything is stored, then **Approve all N rates**). A refused row is reported with its row and column; the other rows still go in.
- **Approval rule (changed 2026-12-07; requires ZP-PRIV review, Rugvedh):** an Org Admin or Payroll Admin of the organisation approves each rate, **including a rate they entered themselves** (self-approval). Another admin may approve instead; both paths work. Employee, viewer and Super Admin cannot approve (Super Admin PAS routes stay retired).
- Every approval needs a confirmation dialog showing the employee, the rate %, the applies-from date and the DGFiP reference, with the tick **"I have checked this against the DGFiP rate return"**. The server refuses a self-approval without the tick (the refusal is audited). Approving someone else's entry does not need the tick. Rejecting needs a reason.
- A rate is stored **AWAITING_APPROVAL** and is used by **no payroll** until it is approved (either mode). Rates already waiting show **Approve** and **Approve all N**.
- **Audit and record:** `payroll_fr_pas_rates` keeps `created_by_id` (entered by), `approved_by_id`, `approved_at`, `approval_mode` (`SELF_APPROVED` or `SECOND_USER`) and `approval_confirmed` (the tick); the same fields go to the audit row. The list shows a **Self-approved** badge.
- **Sanity range:** a rate above the legal maximum is refused. The maximum is read from the Active France pack's `FR_PAS_NEUTRAL` grid (its highest band), never typed in code. A rate above 75% of that maximum is shown with a warning. While the pack has no grid, only 0 to 100% is enforced and the screen says the legal maximum could not be read.
- **Dates** are shown as `1 December 2026` and entered as day + month name + year (screen) or `YYYY-MM-DD` / `1 Dec 2026` (import). A slash date such as `12/01/2026` is refused as ambiguous: it used to be read as 12 January when 1 December was meant. To list existing rows whose date may have been swapped (read only): `python -m scripts.report_pas_date_swaps` from `backend/`.
- Every entry, approval, rejection and refused attempt is written to the tax audit trail (`payroll_tax_configuration_audit`, entity `france_pas_rate`).
- Corrections: pick "Corrects an earlier rate"; the earlier row becomes `CORRECTED` only when the correction is approved. A plain new rate closes the previous one (`STALE`, still valid for its own past window) on approval.
- Flagged for **ZP-PRIV review (Rugvedh)**: PAS rates are personal tax data; the screen and routes are org-scoped, org admin / payroll admin only, never reachable by a JIT support grant. The self-approval rule above is a maker-checker relaxation for this one data type; the review should confirm it.

History: the Super Admin route `POST /api/super-admin/compliance/france/pas-rates` (and its GET) is **retired** and stays retired (commit `3c853256`, ZP-PRIV-VERIFY-001, 2026-10-19; PAS rates are per-employee tax data). A JIT grant does not unblock it. The tenant routes are `GET/POST /api/payroll/france/pas-rates`, `POST .../import`, `POST .../{id}/decision`.

Validation rules (service `ingest_france_pas_rate`, unchanged):

- `employeeId`, `rateType` (`PERSONALIZED` | `NEUTRAL`), `effectiveFrom` (required), `effectiveTo` (optional).
- `PERSONALIZED` also needs `ratePct` (0 to 100), `dgfipRateId`, `crmReference` and `receivedDate`. The rate must start no earlier than the CRM receipt and no more than **60 days** after it.
- `NEUTRAL` carries **no** percentage and no DGFiP id; `source` is derived (`CRM` / `NEUTRAL_GRID`), never chosen.

Employees without a CRM rate need a `NEUTRAL` record (from the date the grid should apply), otherwise they stay `PAS_NOT_RESOLVED`. The readiness report (`GET /api/payroll/readiness`, `scripts/report_payroll_readiness.py`) lists each such employee and treats an entry that is still awaiting approval as missing (an approved rate, in either mode, counts).

## 8. Step F: verify

1. Payroll > Runs > new run for the France organisation > Recalculate.
2. Expected before the data: HTTP 200, every employee **Blocked** with "France PAS rate not available ...", banner "N employees blocked: ...".
3. Expected after the grid, approval/activation and the per-employee records: employees calculate (PAS inside the France employee total), and **Approve & Continue** enables.
4. A blocked employee that remains names the reason (`PAS_NOT_RESOLVED`, `PAS_NEUTRAL_GRID_MISSING` when a NEUTRAL record exists but no band covers the pay date, `ESTABLISHMENT_INCOMPLETE` ...). Fix that reason and Recalculate.

## 9. Safety

- Nothing here writes without `--apply` and a named Super Admin; every row carries its source and actor.
- The loader never edits an Active pack and never approves or activates. Rolling back is moving the previous version back to Active (Super Admin) or deleting the Draft.
- Never put the database URL in a file in the repository.
