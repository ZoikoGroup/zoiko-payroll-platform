# Payroll readiness: browser checklist (per country)

Not yet run in a real browser: tests and builds pass, but nothing here has been proven by eye (see the browser-first lesson). Use a test
organization, an org admin and a second payroll admin (for approvals). Screenshot each numbered step.

## Everywhere
1. Employees page: employees with missing payroll data show an amber "Missing payroll data (n)" badge; hover lists each item and reason.
2. Payroll > Runs > new run > review step: the Readiness panel appears above the attendance panel. Items say "Waiting on Zoiko compliance"
   (pack), "Your organization setup" (with a "Fix it here" link) or list the employee; "Not in this run" lists inactive / late joiners.
3. Create a run with a blocked employee ticked: the run is refused and names the employee and reason. Untick them: the run is created and
   the run detail shows "Left out of this run".
4. Amounts: AED / SAR / JPY show the ISO code ("AED 1,234.50"), never the Arabic symbol or a bare yen sign.

## France
5. Employer statutory > France > PAS rates: enter a personalised rate (rate, DGFiP id, CRM reference, date received, start within 60 days).
   Row shows AWAITING APPROVAL and "A different user must approve" for the preparer.
6. Sign in as a second payroll admin: Approve. Row becomes ACTIVE; the employee's readiness item disappears.
7. Import CSV with one bad row: the report names the row and reason; the good rows are entered.
8. Labels: payslip / run detail say "PAS (income tax at source)"; no "TDS", "PAN", "PF", "ESI". Identity shows NIR.
9. Employee form: Cadre, Short contract, Apprentice, Monthly hours, IDCC minimum are present; import template has the same columns and no German IBAN sample.

## UAE
10. Employee form: a GCC national with no pension scheme is refused with the field named. Import row likewise.
11. Payslip: "No personal income tax is withheld from this pay in the UAE." (no Hong Kong / IRD text). No "Salaries Tax", "Workplace Pension" or "PAN". Identity shows Emirates ID.
12. Super Admin > Compliance > Pack completeness (country UAE): lists missing pack items and any rate row that looks like a percentage; the UAE rate form shows percent and says rates are stored as fractions.

## Mexico
13. Preview with a blocked employee: one blocked row with every reason (not a refusal of the whole preview).
14. Employee form / import: daily salary, seniority date, work state (CDMX only), pay frequency code, salary type create the Mexico statutory profile, which takes effect immediately (it has no draft / approval step, same as the Mexico panel). An employee who already has a profile is left unchanged.

## New Zealand and Japan
15. Employee form / import: NZ tax code, code source, IRD number state, pay frequency, KiwiSaver; JP declaration class, residency, dependants (0-7), health / pension eligibility, SMR grades, care and child-support state. Each creates a DRAFT; the readiness list calls it missing until approved.
16. Labels: no PF, ESI, Professional Tax, Workplace Pension or National Insurance on NZ / JP screens; identity shows no PAN.

## Super Admin
17. Compliance landing page > Pack completeness: switch country; the pack-window list names every Active pack ending before 2027-01-31 (FR and JP end 2026-12-31).
