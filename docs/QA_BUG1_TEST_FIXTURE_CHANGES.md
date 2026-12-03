# QA Bug 1 (commit 410f44a3): test fixtures and oracle changed

Purpose: let a reviewer confirm **no correct tax amount changed**. Every fixture change below
either adds a zero-rate row (so a test about something else computes exactly what it did before)
or reflects an intended behaviour change (blocking / itemising). No expected tax figure in any
existing test was edited.

Production finding (QA June 2026 run): the one AU employee who had PAYG ($799, Ruby Thompson, id 702) is a
`WORKING_HOLIDAY_MAKER` (TFN provided, tax-free threshold not claimed). $799 = 15 % of $5,333.33, the WHM flat rate, which needs
no Schedule 1 band - so it kept working while 12 residents got $0 (no band in force before the 2026-27 pack starts on 2026-07-01).
Covered by `test_june_2026_working_holiday_maker_still_gets_15_percent_while_a_resident_blocks`.

Behaviour changes that forced them:
1. **CA**: a province that withholds income tax, with no `MARGINAL_RATE`/`FORMULA` brackets in `state_slabs`, now raises
   `MissingComplianceConfigurationError` (was: provincial tax silently 0).
2. **AU**: no matching `AU_PAYG_COEFFICIENT` band for the employee's scale now raises (was: PAYG silently 0). Scale 4
   (no TFN) and working-holiday-maker are flat rates and are unaffected.
3. **Payslip lines**: CA itemises Federal / Provincial / Territorial / TD1X (was one "Federal Tax" = `tds`); AU's MLS field is
   labelled "Medicare Levy Surcharge (MLS)" (was "Medicare Levy"); AU child-support/garnishee total gets a line.

| File | Old | New | Effect on amounts |
|---|---|---|---|
| `conftest.py` | – | new fixture `au_zero_payg_bands(db, organization)`: org-scoped zero-rate band (a=0, b=0) for Scale 1/2/3/5/6 | none; reproduces the old silent 0 for tests not about PAYG |
| `test_au_draft_run_delete_sg_liability.py`, `test_au_payday_super_integration.py`, `test_au_state_payroll_tax_integration.py`, `test_au_statutory_deductions_integration.py` | AU employees with no PAYG bands | `pytestmark = usefixtures("au_zero_payg_bands")` | none (PAYG stayed 0 before and after) |
| `fixtures/au_golden/nsw_payroll_tax_threshold_boundary.json`, `sg_mcb_crossing.json`, `wa_payroll_tax_taper_boundary.json` | no `slabs` | + one `AU_PAYG_COEFFICIENT` SCALE_2 band `0..∞, a=0, b=0`. (File also re-indented by the JSON writer: whitespace only.) | none; `expected` blocks untouched |
| `test_au_schedule5_special_payment.py::test_au_schedule5_unconfigured_bands_yield_zero_not_a_guess` | asserted `$0` withholding with no bands | renamed `..._block_instead_of_a_silent_zero`; asserts it raises "No Australian PAYG bands in force" | intended: silent 0 → block |
| `test_engine_standard.py` helper `calc()` | CA: `state_slabs=[]`; AU: `slabs=[]` | CA province without brackets gets one 0 % bracket; AU with no `AU_PAYG_COEFFICIENT` rows gets zero bands | none; all 494 tests pass with original expected values |
| `test_engine_standard.py::test_au_calculation_trace_records_unconfigured_band_and_no_stsl_obligation` | asserted `payg.band_configured is False` and `$0` | renamed `..._and_an_unconfigured_band_blocks`; asserts the raise, then asserts the other trace sections with a configured band | intended: silent 0 → block |
| `test_engine_standard.py::test_australia_statutory_deductions_reduce_net_pay` | `slabs=[]` | one zero SCALE_1 band | none (asserts 500 deduction, net 4500, unchanged) |
| `test_engine_standard.py::test_au_lito_offset_not_applied_for_foreign_resident` | Scale 1 + LITO slabs only | + zero SCALE_3 band (foreign resident uses Scale 3) | none (asserts LITO = 0) |
| `test_ca_bc_mb_nl_levy_service_integration.py`, `test_ca_org_eht_service_integration.py`, `test_ca_qc_hsf_labour_standards_service_integration.py` | CA employees in BC/MB/NL/ON/QC with no provincial brackets | `_make_ca_employee` first seeds one 5 % `MARGINAL_RATE` bracket for the province (`_ensure_provincial_brackets`) | **employer levy assertions unaffected** (EHT/HE levy/HSF are employer-side and independent of provincial tax); no employee-tax figure is asserted in these files |
| `test_ca_associated_employer_group.py::test_ca_apply_levy_exemption_allocation_end_to_end_via_calculate` | `state_slabs` = ON_EHT_BAND only | + one ON `MARGINAL_RATE` row | none (asserts `employer_eht` 0 and 975.00, unchanged) |
| `_legacy_payslip_line_items.py` (parity oracle for `payslip_line_items`) | CA: one line `("Federal Tax", tds)`; AU medicare label "Medicare Levy" | CA: Federal Income Tax / Provincial Income Tax / Territorial Payroll Tax / Additional Tax (TD1X) when the split is persisted; AU "Medicare Levy Surcharge (MLS)" | **labels / line split only**; sum of lines still equals `tds` (asserted by new tests) |
| `test_belgium_dormancy_proof.py::test_other_countries_are_identical_with_empty_or_full_belgian_tables` | built an AU payslip with no PAYG bands (silent $0) | requests the `au_zero_payg_bands` fixture | none: the test compares AU/PL/MY results with empty vs full Belgian tables; PAYG stays 0 in both |
| `test_engine_jurisdiction_upgrade.py` helper `calc()` (4 AU tests: `test_australia_help_*`, `test_opt_in_fields_are_zero_without_explicit_employee_data`) | AU with only STSL slabs (no PAYG band) | AU with no `AU_PAYG_COEFFICIENT` rows gets zero bands | none; HELP / opt-in assertions unchanged |
| `conftest.py` | – | new fixture `ca_zero_provincial_brackets(db)`: 0 % canonical `MARGINAL_RATE` bracket per income-tax province | none |
| `test_engine_jurisdiction_db_integration.py`: `..._ei_reduced_rate_is_country_level_not_state_scoped`, `..._persists_poe_snapshot_for_ca`, `..._regenerate_replays_original_wcb_rate_after_employer_profile_edited` | CA employees in ON/BC with no provincial brackets | request `ca_zero_provincial_brackets` | none; EI rate, POE snapshot and WCB replay assertions unchanged |
| `test_payslip_single_employee_parity.py` (3 Ontario run tests) and `test_payslip_chord_tasks.py::test_dispatcher_falls_back_to_sequential_when_org_accumulator_at_risk` | Ontario employees with no provincial brackets (found by GitHub CI, job 143422930534) | request `ca_zero_provincial_brackets` | none; parity, accumulation and idempotency assertions unchanged |

New tests added (no pre-existing value changed): `test_ca_associated_employer_group.py` (Ontario with and without brackets, payslip split
adds up, total deductions and net unchanged), `test_engine_standard.py` (AU resident monthly 5,000 PAYG > 0 and listed; AU band block; garnishee line),
`test_engine_jurisdiction_db_integration.py` (AU June 2026 blocks / July 2026 PAYG > 0 against a 2026-27 pack; no-TFN flat rate; preflight script).
