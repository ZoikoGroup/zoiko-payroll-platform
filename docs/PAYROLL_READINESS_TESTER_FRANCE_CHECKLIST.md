# Tester_france: from "blocked" to "payroll calculated" (browser checklist)

Production, December 2026: 19 France employees blocked. The only causes: (1) the company's establishment facts (SIRET, AT/MP rate, FNAL class,
CFP class), (2) every employee's cadre / short contract / apprentice (+ monthly hours if part-time), (3) no PAS rate for any employee. The
France pack also has no neutral PAS grid: that one is **Zoiko compliance's**, not yours, and does not block employees that have a personalised
PAS rate.

Not yet run in a real browser by the author: do it and screenshot each numbered step. Step 4 can be done by one Org Admin (self-approval with the confirmation) or by two users (a preparer and another admin).

## A. Make Tester_france fillable (once, by a Super Admin)

The filler script refuses every organization that is not marked as a TEST organization. Mark it (audited, reason required):

```
PUT /api/super-admin/organizations/<ORG_ID>/test-flag        {"isTestOrg": true, "reason": "Tester_france sandbox"}
GET /api/super-admin/organizations/test-flags                 (lists the marked organizations)
```

(A direct `UPDATE organizations SET is_test_org = true WHERE id = <ORG_ID>` also works but writes no audit row: use the endpoint.)

## B. Fill it from the screens (real data path)

1. **The panel shows 3 grouped tasks.** Payroll > Runs > new run > France > Review. The "What payroll still needs" panel shows a progress line
   "3 tasks left before FR payroll can run" and three cards, not 19 repeated messages:
   - "Company setup: 4 details missing" (siret, at mp rate pct, fnal class, cfp class) with **Fill in**;
   - "19 employees: missing: cadre, short contract, apprentice" with **Bulk edit** and **Download fill-in sheet**;
   - "19 employees: no PAS rate for 2026-12" with **Import PAS rates**;
   - and, separately, "Waiting on Zoiko compliance: ..." (information only).
   "Show employees (19)" expands each card. The blocked rows and their tooltips say only "Missing: cadre, short contract, apprentice" /
   "No PAS rate for the pay date".
2. **Fill in the establishment.** Click **Fill in**: the France tab opens on Establishments with the form already open. Enter the real SIRET
   (a mistyped digit is refused: "check digit fails the Luhn test"), save; then the rate-period form (AT/MP from the Urssaf decision, FNAL / CFP
   class, versement mobilite). The card count drops.
3. **Bulk edit the facts.** Click **Bulk edit**: select all, set Cadre / Short contract / Apprentice for everyone, override one employee, Save.
   A suggestion (a permanent contract suggests short contract = NO) only fills the form; nothing is saved until Save. Alternative: **Download
   fill-in sheet** (one row per affected employee, only the missing columns), fill it in, then **Upload the filled sheet**: only those fields
   change, no employee is created, bad rows are listed with their reason.
4. **Import PAS rates and a second user approves.** Click **Import PAS rates**: download the template (Excel or CSV, one row per employee), fill in
   each rate from the DGFiP return (rate %, effective from, DGFiP reference, CRM reference, date received), upload. Write dates as 2026-12-01 or
   1 Dec 2026: a slash date such as 12/01/2026 is refused as ambiguous. A "Check before saving" preview shows every row with its dates in words
   (problems name their row and column; a rate above the legal maximum is refused, a high one warned). Then **Approve all N rates**: a dialog lists
   employee, rate, applies-from date and DGFiP reference and needs the tick "I have checked this against the DGFiP rate return". (The single form
   is **Save & approve**, same dialog.) Rates already waiting show **Approve** / **Approve all N**. The list shows a **Self-approved** badge when
   you approved your own entry; a second admin approving instead shows **Second user**. Super Admin and non-admin roles cannot approve.
5. **Recalculate.** Back in the run: **Recalculate**. Expected: 0 blocked, every employee Ready, the PAS line in the payslip, and **Approve &
   Continue** enabled. The panel says nothing is left for you (and lists only what waits on Zoiko, if anything).

## C. Or fill it with synthetic TEST data (so payroll runs today)

Only for a marked test organization. Run from Cloud Shell (the script uses the database in `PAYROLL_DATABASE_URL`; it never prints it):

```
python backend/scripts/fill_test_org_payroll_data.py --org-id <ORG_ID> --country FR                      # dry run: prints the plan, writes nothing
python backend/scripts/fill_test_org_payroll_data.py --org-id <ORG_ID> --country FR --apply --approver-email <SECOND_SUPER_ADMIN_EMAIL>
```

It writes: a synthetic Luhn-valid test SIRET, a TEST rate period (AT/MP 1.00% marked TEST, FNAL / CFP class from the headcount), cadre / short
contract / apprentice = NO (full-time hours where asked), and a 0% personalised PAS rate per employee referenced `TEST-<employee id>`, approved by
the second Super Admin. It never writes pack data (listed as "needs Zoiko compliance") or personal identifiers (listed as "needs real data").
Every write is in the audit trail as "TEST DATA — not for real payroll". It ends with a read-only preview: "N calculated, M blocked".
Then repeat step 5. The same command works for AE, MX, NZ and JP employee facts (organization setup screens and pack gaps are listed, not filled).

## D. What to look at in the result

- Payslip: the PAS line shows rate type PERSONALIZED, rate 0%, reference TEST-<id> (a test marker, never a real DGFiP reference).
- Run totals: gross, deductions and net equal the sum of the payslips; the preview totals equal the run totals.
- Audit trail (Super Admin > tax configuration audit): every filler write appears with the TEST DATA reason.
- Remove the test marker when finished: `PUT .../test-flag {"isTestOrg": false, "reason": "finished testing"}`.
