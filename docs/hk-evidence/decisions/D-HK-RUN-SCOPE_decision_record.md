# D-HK-RUN-SCOPE — Which BLOCKs stop approval of a Hong Kong run (DRAFT decision note)

**Status:** DRAFT — prepared for the owners. **No decision has been taken and no code has changed.**
**Owners:** product owner + Rugvedh (compliance review). **Raised:** 2026-12-08, from the HK master prompt item 3.

## Today's behaviour (code as of this date)

* `hong_kong_service._hk_before_run_transition` runs `hk_payroll_preflight` when a run that has HK payslips moves to APPROVED. **Any** BLOCK check refuses approval of the whole run (HTTP 409, naming up to 10 codes with employee codes).
* `hk_payroll_preflight` iterates `_hk_run_employees`: **every active HK employee of the organisation** (joined on or before the period start, plus mid-period joiners, minus those who left before the period). It does **not** restrict to the employees who actually have a payslip in this run.
* Consequences: (1) an employee who was not ticked into the run, or whose payslip could not be calculated, still contributes BLOCK checks and stops approval of every employee who did calculate; (2) org- and pack-level BLOCKs (pack not active, registration gaps, pack incomplete) also stop the whole run, which is intended.
* The code comment states the intent: a BLOCK is a statutory exception that must be resolved before the money is committed.

## Proposed option (for decision)

1. **Org / pack BLOCKs stay run-wide** (no run may be approved without an active pack, complete timing rows, etc.).
2. **Employee BLOCKs apply only to employees paid in this run** (those with a non-failed HK payslip in the run).
3. **Employees excluded from the run** (not ticked, or not calculated) are shown as an **acknowledged warning**: the approver sees who is left out and the open obligations that continue regardless (MPF contribution and enrolment deadlines, wage payment deadline under the Employment Ordinance, IR56G / final-pay holds), and must acknowledge before approving.
4. The approval audit records the exclusion list and the acknowledging user.

## Risks

* **Statutory exposure:** a partial run leaves excluded employees' wages and MPF contributions due on their own deadlines; approving the run could be read as "payroll is done". Mitigation: the acknowledgement lists those obligations; the exclusion is audited.
* **Silent omission:** if the acknowledgement is easy to click through, an employee could be left unpaid unnoticed. Mitigation: show the count and names; require a reason for excluding a BLOCKED employee.
* **Preflight / gate divergence:** the preflight panel, readiness and the approval gate must apply the same scoping, or the UI will show BLOCK for employees the gate no longer checks (the readiness parity tests, `tests/test_hong_kong_readiness_parity.py`, would need to be re-scoped).
* **Other jurisdictions:** this is HK-specific; other countries' gates are not changed by this note.
* **Release gates G1–G7** for real organisations are unaffected.

## Not decided here

Whether an employee with a BLOCK that is itself a statutory exception (for example IR56G not yet filed, or an overtime rate missing for hours already worked) may be excluded at all, or must always stop the run.

## Decision (to be completed by the owners — leave blank until decided)

Selected option: ________
Reason: ________
Effective from: ________
