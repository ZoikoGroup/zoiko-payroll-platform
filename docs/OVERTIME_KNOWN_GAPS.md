# Overtime from attendance: how it works and what it does not cover yet

Code: `backend/app/modules/payroll/overtime.py` (pure calculation), `overtime_service.py` (policy, attendance, approvals, carry-over).
Tests: `backend/tests/test_overtime_calculation.py`, `test_overtime_run_integration.py`.

## How it works (summary)
- Runs only when Payroll Policy > Leave & Overtime > **Enable Overtime** is on, and only for countries whose engine has no overtime path of its own.
  Engine-managed countries (never computed here, so nothing is counted twice): SG, HK, MX, DE, JP, BE, BR, MY, PL, NZ, SA.
- The rule (basis daily / weekly / both, thresholds, multipliers, monthly-hours divisor) comes from the country pack's own keys
  (`ot_*`, plus ZA `za_bcea_*` and AE `ae_ot_*`); where the pack has no multiplier the Policy's explicit "Overtime rate" is used;
  where neither exists no overtime is paid and Readiness shows "Overtime rule not configured for <country>". Nothing is assumed.
- Hourly rate = base / divisor, divided once at full precision; only the total is rounded (half-up, 2 dp).
- Base: Policy "Overtime base" (monthly gross / Basic / Basic + DA). Defaults: India Basic + DA when the pay structure has a DA component
  (policy allowance component with key `da` or a label containing "dearness"), else Basic; every other country monthly gross; UAE is fixed to Basic.
- Approval Required: only approved minutes are paid (Attendance > Overtime). Later attendance edits can only lower the payable minutes.
- A week belongs to the run that contains its Sunday. Overtime whose owning run is already Approved/Authorized/Paid/Closed and did not pay it,
  or that falls in a period with no run (for an employee already paid by an earlier run), is paid in the next open run, labelled with the original
  period ("Overtime — Nov 2026 — 4 h x rate x multiplier"), once. Overtime from before an employee's first run is never back-paid.

## Known gaps (documentation only; no code yet)
1. **ZA — employees who ordinarily work Sundays.** BCEA pays 1.5x (not 2.0x) where the employee ordinarily works on Sundays. The ZA pack holds ONE
   Sunday multiplier (`za_bcea_sunday_multiplier`, 2.0), so every Sunday that is a policy weekly-off day is priced at 2.0x. Needs a per-employee
   "ordinarily works Sundays" fact and a second pack value.
2. **ZA — public-holiday "greater of" rule.** For an employee who ordinarily works on that public holiday the BCEA pays the greater of double the
   daily wage or the pay for the hours worked at the ordinary rate; the generic path applies the single public-holiday multiplier (2.0x) to all
   hours worked, on top of salary. Needs the "ordinarily works that day" fact and the comparison.
3. **AE — night overtime (9pm–4am, +50%).** `ae_ot_night` exists in the pack but attendance has no night-hours split, so night overtime is paid at
   the ordinary premium (and rest-day premium on a weekly-off day). Needs clock-in/out time bands on the attendance record.
4. **PR — `calculate_pr_overtime` is unused.** `engine/countries/puerto_rico.py` holds a hardcoded daily >8 h / weekly >40 h at 1.5x function that
   nothing calls. PR currently uses the generic path (Policy rate required). Decision pending: wire it, delete it, or move its values to pack keys.
5. **FR — the pack has no overtime keys.** It carries only `fr_fulltime_monthly_hours` (151.67). Until the FR spec supplies
   `ot_weekly_threshold_hours`, `ot_tier1_multiplier`, `ot_tier2_multiplier` and `ot_tier2_after_weekly_hours`, a French org with overtime enabled
   reads "Overtime rule not configured for FR" and pays none. (The FR figures in the tests are fixtures, not statutory values.)
6. Premium-day (ZA Sunday / public holiday, AE rest day) hours are paid at the full multiplier on top of salary; whether salary already covers part of
   that day is not modelled.
