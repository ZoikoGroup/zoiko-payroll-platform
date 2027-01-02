"""South Africa engine (ZP-ZA-ENG-001 Phase 3) — the rules the golden vectors
cannot express as single result fields: F4's PAYE inclusion, independent bases,
ETI never touching the employee, the dispatch / simple-mode boundary, the
tax-year and age helpers and a JSON-safe trace. "ZA" is South Africa."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.payroll.engine.countries import south_africa as za
from app.modules.payroll.engine.countries import south_africa_content as content
from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError, _VALIDATION_ENABLED_COUNTRIES
from app.modules.payroll.hmrc_golden_harness import build_context

F1 = Path(__file__).resolve().parent / "fixtures" / "za_golden" / "f1_monthly_salary_age_40.json"


def _f1_context(**overrides):
    case = json.loads(F1.read_text(encoding="utf-8"))["context"]
    case.update(overrides)
    return build_context(case)


def _classes():
    return za._classes(_f1_context().slabs)


# ── F4: fixed travel allowance PAYE inclusion (ZA-008) ──────────────────────
@pytest.mark.parametrize("pct, included", [(Decimal("80"), Decimal("4000")), (Decimal("20"), Decimal("1000"))])
def test_f4_travel_allowance_enters_paye_at_the_configured_share(pct, included):
    pack = za._Pack({}, None)
    out = za.obligation_base("PAYE", [("TRAVEL_FIXED", Decimal("5000"))], _classes(), pack, travel_pct=pct)
    assert out["base"] == included


def test_travel_rule_is_paye_only():
    pack = za._Pack({}, None)
    classes = dict(_classes())
    classes[("UIF", "TRAVEL_FIXED")] = "TRAVEL_RULE"
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.obligation_base("UIF", [("TRAVEL_FIXED", Decimal("5000"))], classes, pack)
    assert exc.value.key == "za_earning_class:UIF:TRAVEL_FIXED"


def test_business_use_flag_selects_the_twenty_percent_inclusion():
    ctx = _f1_context(basic="20000", gross="25000", za_components={"TRAVEL_FIXED": "5000"},
                      za_statutory_profile={**_f1_context().za_statutory_profile.__dict__,
                                            "za_travel_business_use_80": True})
    pack = za._Pack(ctx.rate_map, None)
    components = za.pay_components(ctx, pack)
    pct = pack.require_pct("za_travel_inclusion_business_pct", "employee")
    assert za.obligation_base("PAYE", components, za._classes(ctx.slabs), pack, travel_pct=pct)["base"] == \
        Decimal("21000")


# ── independent bases and component checks (spec §4) ────────────────────────
def test_components_exceeding_gross_block():
    ctx = _f1_context(za_components={"BONUS": "60000"})
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_components"


def test_unknown_component_blocks():
    ctx = _f1_context(gross="51000", za_components={"SHARE_OPTIONS": "1000"})
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_components"


def test_unclassified_other_earnings_block_paye_first():
    # gross above basic with no named component -> OTHER_EARNINGS, REVIEW for PAYE. Strict mode (pack verification) still blocks.
    ctx = _f1_context(gross="52000")
    ctx.za_standard_values = False
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_earning_class:PAYE:OTHER_EARNINGS"


def test_other_earnings_still_under_review_are_taxed_as_ordinary_pay_by_default():
    # Skip-and-continue (2026-12-14): the R2,000 remainder is ordinary remuneration for PAYE / UIF / SDL, with a note.
    plain = za.calculate(_f1_context(gross="50000"))
    out = za.calculate(_f1_context(gross="52000"))
    assert out["za_result"]["za_paye_remuneration"] == "52000"
    assert out["za_result"]["za_sdl_base"] == "52000"
    assert out["tds"] > plain["tds"]
    assert any("OTHER_EARNINGS treated as ordinary remuneration for PAYE" in f for f in out["za_result"]["fallbacks"])
    assert plain["za_result"]["fallbacks"] == []


# ── section 7B timing is derived from structured earned periods (ZA-006) ────
def _variable_context(earned_from, earned_to, amount="10000", item_amount=None):
    return _f1_context(
        gross="60000", basic="50000", za_components={"BONUS": "10000"},
        period_start="2026-09-01", period_end="2026-09-30",
        za_variable_items=[{"component": "BONUS", "amount": item_amount or amount,
                            "earned_from": earned_from, "earned_to": earned_to}],
    )


def test_section_7b_same_period_is_derived_not_claimed():
    ctx = _variable_context("2026-09-01", "2026-09-30")
    pack = za._Pack(ctx.rate_map, None)
    components = za.pay_components(ctx, pack)
    out = za.check_variable_remuneration(ctx, components, pack)
    assert out["samePeriod"] is True
    assert out["items"][0]["earnedFrom"] == "2026-09-01"
    assert out["items"][0]["earnedTo"] == "2026-09-30"


def test_section_7b_outside_period_blocks_while_the_basis_is_still_pending_g1():
    # The narrow "value not yet provided" block: a basis that is still the
    # literal PENDING_G1 blocks variable pay earned outside the pay period.
    ctx = _variable_context("2026-08-01", "2026-08-31")
    ctx.rate_map["za_variable_remuneration_basis"].text_value = "PENDING_G1"
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_variable_remuneration_basis"
    assert "value not yet provided" in exc.value.reason and "sign" not in exc.value.reason


def test_section_7b_outside_period_passes_the_timing_check_under_payment_date():
    # The owner-approved content value (PAYMENT_DATE, s7B accrues when paid):
    # a prior-month bonus is timed by its payment, not blocked.
    assert {r[0]: r for r in content.ZA_SCALAR_CONTENT}["za_variable_remuneration_basis"][5] == "PAYMENT_DATE"
    ctx = _variable_context("2026-08-01", "2026-08-31")
    assert ctx.rate_map["za_variable_remuneration_basis"].text_value == "PAYMENT_DATE"
    pack = za._Pack(ctx.rate_map, None)
    out = za.check_variable_remuneration(ctx, za.pay_components(ctx, pack), pack)
    assert (out["basis"], out["samePeriod"]) == ("PAYMENT_DATE", False)


def test_section_7b_empty_basis_still_blocks():
    ctx = _variable_context("2026-09-01", "2026-09-30")
    ctx.rate_map["za_variable_remuneration_basis"].text_value = None
    ctx.za_standard_values = False                       # strict (pack verification)
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_variable_remuneration_basis"
    # Default: the published PAYMENT_DATE basis is used, and a bonus counts for UIF / SDL under the standard values
    # (owner decision 2026-12-31: extra pay is calculated like in other countries, never stopped on a REVIEW row).
    ctx.za_standard_values = True
    out = za.calculate(ctx)
    assert out["employer_payroll_tax"] == Decimal("600.00")          # SDL 1% of R60,000 (salary + bonus)
    assert out["employee_esi"] == Decimal("177.12")                  # UIF at the ceiling


def test_section_7b_item_without_an_earned_period_blocks():
    ctx = _f1_context(gross="60000", basic="50000", za_components={"BONUS": "10000"},
                      period_start="2026-09-01", period_end="2026-09-30",
                      za_variable_items=[{"component": "BONUS", "amount": "10000"}])
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_variable_remuneration_basis"


def test_section_7b_items_must_account_for_the_paid_component():
    ctx = _variable_context("2026-09-01", "2026-09-30", item_amount="9000")
    ctx.za_standard_values = False                       # strict (pack verification)
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_variable_remuneration_basis"


def test_extra_pay_without_an_earned_period_is_earned_in_the_pay_period():
    # Standard values (2026-12-31): overtime / bonus entered like in other countries carry no 7B item; the
    # unrecorded part is earned in this pay period (taxed when paid) and the payslip is calculated.
    ctx = _variable_context("2026-09-01", "2026-09-30", item_amount="9000")
    pack = za._Pack(ctx.rate_map, None, standard=True, pay_date=ctx.pay_date)
    out = za.check_variable_remuneration(ctx, za.pay_components(ctx, pack), pack)
    assert sorted(Decimal(i["amount"]) for i in out["items"]) == [Decimal("1000"), Decimal("9000")]
    assert out["samePeriod"] is True
    assert za.calculate(ctx)["employer_payroll_tax"] == Decimal("600.00")


@pytest.mark.parametrize("component", ["BONUS", "LEAVE_PAYOUT"])
def test_an_annual_payment_is_taxed_by_the_sars_bonus_method(component):
    # R50,000 salary: R600,000 a year -> R132,907 after the primary rebate (F1). With a R10,000 annual payment:
    # R610,000 -> R125,599 + 36% x R79,800 = R154,327 - R17,820 = R136,507; the payment's PAYE is R3,600.00,
    # not the R3,660.50 an annualised month would charge.
    ctx = _f1_context(gross="60000", basic="50000", za_components={component: "10000"},
                      period_start="2026-09-01", period_end="2026-09-30")
    out = za.calculate(ctx)
    assert out["tds"] == Decimal("14675.58")
    assert out["za_result"]["trace"]["paye"]["annualPaymentTax"] == "3600.00"


def test_regular_extra_pay_is_annualised_with_the_salary():
    # Commission and overtime are regular pay: R60,000 a month is taxed as R720,000 a year.
    ctx = _f1_context(gross="60000", basic="50000", za_components={"COMMISSION": "10000"},
                      period_start="2026-09-01", period_end="2026-09-30")
    assert za.calculate(ctx)["tds"] == Decimal("14736.08")


def test_fortnightly_pay_uses_26_periods_and_the_fortnightly_uif_ceiling():
    # R24,000 a fortnight = R624,000 a year -> R141,547 after the rebate / 26 = R5,444.12; UIF ceiling R8,174.77.
    out = za.calculate(_f1_context(pay_frequency="Fortnightly", gross="24000", basic="24000"))
    assert out["tds"] == Decimal("5444.12")
    assert out["employee_esi"] == Decimal("81.75")
    assert out["employer_payroll_tax"] == Decimal("240.00")


def test_weekly_medical_credit_and_retirement_cap_are_per_week():
    out = za.calculate(_f1_context(pay_frequency="Weekly", gross="12000", basic="12000", za_statutory_profile={
        "za_employment_type": "STANDARD", "za_tax_residency": "RESIDENT", "za_is_director": False,
        "za_medical_scheme_member": True, "za_medical_dependants": 0, "za_uif_excluded": False}))
    paye = out["za_result"]["trace"]["paye"]
    assert paye["medicalCreditApplied"] == "86.77"          # R376 x 12 / 52
    assert out["tds"] == Decimal("2635.29")                 # R2,722.06 - R86.77


def test_weekly_pay_still_blocks_in_strict_pack_verification():
    ctx = _f1_context(pay_frequency="Weekly", gross="12000", basic="12000")
    ctx.za_standard_values = False                          # the pack row lists MONTHLY only
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "pay_frequency"


def test_attendance_bonus_is_named_bonus_inside_gross_and_never_beyond_it():
    ctx = _f1_context(gross="60000", basic="50000", za_attendance_bonus="10000")
    pack = za._Pack(ctx.rate_map, None, standard=True, pay_date=ctx.pay_date)
    assert dict(za.pay_components(ctx, pack)) == {"SALARY": Decimal("50000"), "BONUS": Decimal("10000")}
    # A payslip entered by hand has no attendance extras in gross: the bonus is capped at what gross leaves unnamed.
    ctx = _f1_context(gross="50000", basic="50000", za_attendance_bonus="10000")
    assert dict(za.pay_components(ctx, pack)) == {"SALARY": Decimal("50000")}


# ── ETI and employer-only levies never reach the employee (ZA-010) ──────────
def _eti_slabs():
    from types import SimpleNamespace

    return [SimpleNamespace(rule_type=content.ZA_ETI_BAND_RULE, filing_status=period,
                            tax_regime=formula, min_amount=lo, max_amount=hi,
                            rate_pct=rate, flat_amount=flat)
            for period, formula, lo, hi, rate, flat, _l, _s in content.ZA_ETI_BANDS]


def _eti_context(**overrides):
    base = _f1_context()
    registration = {**base.za_employer_registration.__dict__, "eti_registered": True}
    profile = {**base.za_statutory_profile.__dict__, "za_eti_eligible": True}
    case = {
        "date_of_birth": "2000-01-01", "date_of_joining": "2026-01-15",
        "za_eti_paid_hours": "160", "za_eti_qualifying_month_no": 1,
        "za_statutory_profile": profile,
        "za_employer_registration": registration,
    }
    case.update(overrides)
    ctx = _f1_context(**case)
    ctx.slabs = list(ctx.slabs) + _eti_slabs()
    return ctx


def test_eti_is_not_an_employee_line_and_sdl_is_employer_only():
    ctx = _f1_context(za_statutory_profile={**_f1_context().za_statutory_profile.__dict__, "za_eti_eligible": True})
    out = za.calculate(ctx)
    assert out["za_result"]["trace"]["eti"]["status"] == "NOT_REGISTERED"
    assert out["za_result"]["za_eti_amount"] == "0.00"
    employee_keys = {"tds", "employee_esi", "employee_pension"}
    assert out["employer_payroll_tax"] == Decimal("500.00")
    assert Decimal(out["za_result"]["za_employee_total"]) == sum(out[k] for k in employee_keys)


def test_eti_eligible_r5000_incentive_is_r1500_and_pay_is_unchanged():
    ctx = _eti_context(gross="5000", basic="5000")
    out = za.calculate(ctx)
    assert out["za_result"]["za_eti_amount"] == "1500.00"
    assert out["za_result"]["trace"]["eti"]["status"] == "ELIGIBLE"
    assert out["tds"] == Decimal("0.00")
    assert out["employee_esi"] == Decimal("50.00")
    assert Decimal(out["za_result"]["za_employee_total"]) == out["tds"] + out["employee_esi"]


def test_eti_broken_configuration_never_stops_the_employee_pay():
    # ETI-registered and eligible, but the hours fact is missing -> ETI BLOCKED,
    # while PAYE / UIF / SDL still calculate (the incentive is not employee pay).
    ctx = _eti_context(za_eti_paid_hours=None)
    out = za.calculate(ctx)
    assert out["za_result"]["trace"]["eti"]["status"] == "BLOCKED"
    assert out["za_result"]["za_eti_amount"] == "0.00"
    assert out["tds"] == Decimal("11075.58")


# ── tax directives (ZA-007) ─────────────────────────────────────────────────
def _directive(**overrides):
    row = {"id": 1, "directive_number": "D-2026-001", "directive_type": "FIXED_PERCENTAGE",
           "rate_pct": "25", "amount": None, "status": "APPROVED", "employee_id": 7,
           "tax_year": "2027", "effective_from": "2026-03-01", "effective_to": "2027-02-28"}
    row.update(overrides)
    return row


def test_approved_fixed_percentage_directive_replaces_paye_and_trace_records_both():
    ctx = _f1_context(za_employee_id=7, za_directives=[_directive()])
    out = za.calculate(ctx)
    assert out["tds"] == Decimal("12500.00")
    assert out["za_result"]["za_paye"] == "12500.00"
    assert out["za_result"]["za_paye_computed"] == "11075.58"
    directive_trace = out["za_result"]["trace"]["directive"]
    assert directive_trace["computedPaye"] == "11075.58"
    assert directive_trace["paye"] == "12500.00"
    assert directive_trace["applied"]["type"] == "FIXED_PERCENTAGE"


def test_directive_survives_the_json_trace():
    ctx = _f1_context(za_employee_id=7, za_directives=[_directive()])
    trace = json.loads(json.dumps(za.calculate(ctx)["za_result"]["trace"]))
    assert trace["directive"]["applied"]["directiveNumber"] == "D-2026-001"


def test_trace_is_json_safe_and_explains_every_step():
    out = za.calculate(_f1_context())
    trace = json.loads(json.dumps(out["za_result"]["trace"]))
    paye = trace["paye"]
    assert paye["method"] == "ANNUALISED_MONTHLY"
    assert Decimal(paye["annualTaxable"]) == Decimal("600000")
    assert Decimal(paye["annualTaxBeforeRebates"]) == Decimal("150727")
    assert paye["ageAtTaxYearEnd"] == 40
    assert set(trace["bases"]) == {"PAYE", "UIF", "SDL"}
    assert trace["uif"]["ceilingApplied"] is True and trace["taxYearEnd"] == "2027-02-28"


def test_medical_credit_never_makes_paye_negative():
    ctx = _f1_context(gross="7000", basic="7000",
                      za_statutory_profile={**_f1_context().za_statutory_profile.__dict__,
                                            "za_medical_scheme_member": True, "za_medical_dependants": 2})
    out = za.calculate(ctx)
    assert out["tds"] == Decimal("0.00")
    assert out["za_result"]["trace"]["paye"]["medicalCreditApplied"] == "0.00"


def test_dependants_without_membership_block():
    ctx = _f1_context(za_statutory_profile={**_f1_context().za_statutory_profile.__dict__,
                                            "za_medical_dependants": 2})
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_medical_dependants"


# ── dates (ZA-006) ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("on, end", [
    (date(2026, 3, 1), date(2027, 2, 28)), (date(2027, 2, 28), date(2027, 2, 28)),
    (date(2027, 3, 1), date(2028, 2, 29)), (date(2026, 2, 28), date(2026, 2, 28)),
])
def test_tax_year_end(on, end):
    assert za.tax_year_end(on) == end


def test_age_65_reached_on_the_last_day_of_the_tax_year_earns_the_secondary_rebate():
    born = date(1962, 2, 28)
    assert za.age_on(born, date(2027, 2, 28)) == 65
    assert za.age_on(date(1962, 3, 1), date(2027, 2, 28)) == 64


def test_payment_date_basis_resolves_a_cross_year_payment():
    # The owner-approved content value is carried by the fixture as-is.
    ctx = _f1_context(pay_date="2027-03-01", period_end="2027-02-28")
    assert ctx.rate_map["za_paye_tax_year_date_basis"].text_value == "PAYMENT_DATE"
    out = za.calculate(ctx)
    assert out["za_result"]["trace"]["taxYearEnd"] == "2028-02-29"


def test_cross_year_payment_blocks_while_the_basis_is_still_pending_g1():
    ctx = _f1_context(pay_date="2027-03-01", period_end="2027-02-28")
    ctx.rate_map["za_paye_tax_year_date_basis"].text_value = "PENDING_G1"
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_paye_tax_year_date_basis"
    assert "value not yet provided" in exc.value.reason


def test_empty_tax_year_basis_blocks():
    ctx = _f1_context()
    ctx.rate_map["za_paye_tax_year_date_basis"].text_value = ""
    ctx.za_standard_values = False                       # strict (pack verification)
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_paye_tax_year_date_basis"
    ctx.za_standard_values = True
    out = za.calculate(ctx)
    assert out["tds"] == za.calculate(_f1_context())["tds"]
    assert any("za_paye_tax_year_date_basis = PAYMENT_DATE" in f for f in out["za_result"]["fallbacks"])


def test_a_row_still_labelled_pending_g1_calculates_when_its_value_is_present():
    # Packs seeded before the gate removal (2026-11-25) still carry the
    # "[PENDING G1]" label marker; the marker no longer blocks — only the value
    # is read.
    from types import SimpleNamespace

    plain = za.calculate(_f1_context())
    ctx = _f1_context()
    ctx.rate_map = {key: SimpleNamespace(**vars(row), label=f"{key} [PENDING G1]")
                    for key, row in ctx.rate_map.items()}
    marked = za.calculate(ctx)
    assert marked["tds"] == plain["tds"] == Decimal("11075.58")
    assert marked["employee_esi"] == plain["employee_esi"] == Decimal("177.12")


# ── platform wiring ─────────────────────────────────────────────────────────
def test_dispatch_and_fail_closed_registration():
    from app.modules.payroll.engine import standard

    assert standard._COUNTRY_CALC["ZA"] is za.calculate
    assert "ZA" in _VALIDATION_ENABLED_COUNTRIES
    assert issubclass(za.ZACalculationBlockedError, MissingComplianceConfigurationError)
    assert za.ZA_PARAMETER_KEYS is content.ZA_PARAMETER_KEYS


def test_simple_mode_runs_without_statutory():
    from app.modules.payroll.engine.resolver import calculate_payroll

    # Owner decision 2026-12-10: Simple Payroll is available in every country (gross minus unpaid leave).
    assert calculate_payroll(_f1_context(), "simple").tds == 0


def test_standard_strategy_carries_the_za_result():
    from app.modules.payroll.engine.resolver import calculate_payroll

    result = calculate_payroll(_f1_context(), "standard")
    assert result.za_result["za_paye"] == "11075.58"
    assert result.sa_result is None


# ── Skip-and-continue (2026-12-14): missing data uses a stated default, listed in za_result["fallbacks"] ──
def test_an_employee_with_no_records_at_all_calculates_on_the_published_defaults():
    ctx = _f1_context()
    for name in ("za_statutory_profile", "za_employer_registration", "date_of_birth"):
        setattr(ctx, name, None)
    ctx.za_has_tax_number = None
    ctx.rate_map = {}
    ctx.slabs = [s for s in ctx.slabs if s.rule_type == za.ZA_EARNING_CLASS_RULE]
    out = za.calculate(ctx)
    complete = za.calculate(_f1_context())
    assert out["tds"] == complete["tds"] == Decimal("11075.58")        # same SARS 2026-27 tables, primary rebate only
    assert out["employee_esi"] == complete["employee_esi"]
    notes = " | ".join(out["za_result"]["fallbacks"])
    for code in ("ZA_PROFILE_DEFAULTED", "ZA_DATE_OF_BIRTH_DEFAULTED", "ZA_TAX_NUMBER_MISSING",
                 "ZA_EMPLOYER_REGISTRATION_DEFAULTED", "ZA_STANDARD_PAYE_BANDS", "za_uif_monthly_ceiling = 17712"):
        assert code in notes, code
    assert complete["za_result"]["fallbacks"] == []                    # a complete employee is unchanged


def test_march_2027_uses_the_carried_2026_27_values_and_says_so():
    ctx = _f1_context(pay_date="2027-03-31")
    ctx.rate_map = {}
    out = za.calculate(ctx)
    assert out["tds"] == Decimal("11075.58")
    assert any("carried until the 2027-28 value is added" in f for f in out["za_result"]["fallbacks"])


def test_wrong_data_still_blocks_with_the_defaults_on():
    ctx = _f1_context()
    ctx.za_statutory_profile.za_medical_scheme_member = False
    ctx.za_statutory_profile.za_medical_dependants = 2                 # dependants without membership: contradictory
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(ctx)
    assert exc.value.key == "za_medical_dependants"
    with pytest.raises(za.ZACalculationBlockedError) as exc:
        za.calculate(_f1_context(za_components={"MYSTERY": "100"}, gross="50100"))
    assert exc.value.key == "za_components"


# ── South Africa reports P1 (2026-12-30): the specimen pack's worked example ────────────────────────────────────────
def test_specimen_thabo_r42000_matches_the_2026_27_pack():
    """Specimen: R42,000 a month, medical scheme with one dependant, R3,150 (7.5%) retirement fund -> PAYE R6,576.25,
    UIF R177.12 each side (capped), SDL R420.00. The report forms read exactly these payslip figures."""
    retirement = json.loads((F1.parent / "retirement_contribution_within_limits.json").read_text(encoding="utf-8"))
    profile = {**_f1_context().za_statutory_profile.__dict__, "za_medical_scheme_member": True,
               "za_medical_dependants": 1}
    out = za.calculate(_f1_context(gross="42000", basic="42000", za_statutory_profile=profile,
                                   za_retirement_fund_contribution="3150",
                                   slabs=retirement["context"]["slabs"]))
    assert out["tds"] == Decimal("6576.25")
    assert out["employee_esi"] == Decimal("177.12") and out["employer_esi"] == Decimal("177.12")
    assert out["employer_payroll_tax"] == Decimal("420.00")
    assert out["employee_pension"] == Decimal("3150")
