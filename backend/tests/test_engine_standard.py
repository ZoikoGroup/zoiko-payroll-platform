"""
tests/test_engine_standard.py
------------------------------
Boundary/regression coverage for engine/standard.py's per-country
calculators (Phase 29): below/at/above threshold, bracket boundaries,
zero/high income, and the rate_map-parameter-with-fallback mechanism
Milestone 3 introduced (Super Admin can override a government constant;
absent that override, behavior is unchanged from the hardcoded default).
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

import pytest

from app.modules.payroll.engine.base import PayrollContext
from app.modules.payroll.engine.standard import StandardStrategy, evaluate_tax_formula, _calculate_annual_tax
from app.modules.payroll.engine.enterprise import EnterpriseStrategy
from app.modules.payroll.engine.countries import canada as _canada
from app.modules.payroll.engine.countries import us as _us
from app.modules.payroll.engine.countries.canada import _resolve_ca_bpaf
from app.modules.payroll.engine.countries.india import calculate_gratuity
from app.modules.payroll.engine.countries.uk import calculate_ssp, calculate_class_1a_1b_charge, calculate_apprenticeship_levy_period_amount, calculate_employment_allowance_net_liability, calculate_statutory_family_pay, calculate_family_pay_employer_recovery
from app.modules.payroll.engine.countries.australia import (
    AuScheduleNotYetImplementedError, resolve_au_special_payment_schedule,
    calculate_au_special_payment_withholding, calculate_au_etp_cap_classification,
    calculate_au_genuine_redundancy_tax_free_component,
    calculate_au_statutory_deduction, calculate_au_statutory_deductions,
    calculate_au_schedule3_entertainer_withholding, calculate_au_schedule6_annuity_withholding,
    calculate_au_schedule5_back_payment_withholding, calculate_au_schedule4_return_to_work_withholding,
)
import app.modules.payroll.engine.countries.shared as shared


@dataclass
class Rate:
    """Minimal stand-in for a ContributionRate/TaxSlab row — only the
    attributes the engine actually reads."""
    component_key: str = ""
    employee_rate_pct: Optional[Decimal] = None
    employer_rate_pct: Optional[Decimal] = None
    flat_amount: Optional[Decimal] = None
    jurisdiction_state: Optional[str] = None


@dataclass
class Slab:
    min_amount: Decimal = Decimal("0")
    max_amount: Optional[Decimal] = None
    rate_pct: Decimal = Decimal("0")
    rule_type: str = "MARGINAL_RATE"
    formula_expression: Optional[str] = None
    filing_status: Optional[str] = None
    tax_regime: Optional[str] = None
    jurisdiction_state: Optional[str] = None
    # For PT_FLAT rows (india.py's _resolve_state_pt_bracket) — mirrors
    # models.TaxSlab.flat_amount, used for a flat-rupee Professional Tax
    # tier rather than a percentage bracket.
    flat_amount: Optional[Decimal] = None
    # Mirrors models.TaxSlab.adjustment_amount — the one-month-override
    # figure (e.g. Maharashtra's February amount) for this same tier.
    adjustment_amount: Optional[Decimal] = None
    # Mirrors models.TaxSlab.assessment_basis — NULL/"MONTHLY_WAGE" (every
    # existing PT_FLAT tier) matches monthly gross unchanged;
    # "HALF_YEAR_INCOME" (Chennai's local schedule) matches an average
    # half-yearly income instead.
    assessment_basis: Optional[str] = None


@dataclass
class EmployerTaxProfileStub:
    """Minimal stand-in for models.EmployerTaxProfile — only the
    attributes engine/countries/us.py actually reads."""
    taxable_wage_base: Decimal = Decimal("7000")
    employer_rate_pct: Decimal = Decimal("3.4")
    covered_employee_count: Optional[int] = None


@dataclass
class LocalityRateStub:
    """Minimal stand-in for models.LocalityRate — only the attributes
    engine/countries/us.py actually reads."""
    resident_rate_pct: Optional[Decimal] = None
    nonresident_rate_pct: Optional[Decimal] = None
    flat_amount: Optional[Decimal] = None
    locality_code: Optional[str] = None
    locality_type: Optional[str] = None
    bracket_schedule: Optional[dict] = None
    lst_exemption_threshold: Optional[Decimal] = None


STRATEGY = StandardStrategy()


def calc(country, gross, rate_map=None, slabs=None, basic=None, w4_filing_status=None, employer_tax_profiles=None,
         state_slabs=None, reciprocity_suppresses_work_state=False, resident_state_slabs=None, locality_rate=None,
         work_state=None, state_rate_map=None, td1_claim_amount=None, td1_additional_tax=None,
         cpp_qpp_election_status=None, cpp_election_effective_date=None,
         ytd_pensionable_earnings=None, ytd_cpp2_pensionable_earnings=None,
         ytd_insurable_earnings=None, ytd_basic_exemption_used=None,
         provincial_td1_claim_amount=None, qc_tp1015_claim_amount=None,
         on_eht_ytd_remuneration_before=None, bc_eht_ytd_remuneration_before=None,
         mb_he_levy_ytd_remuneration_before=None, nl_hapset_ytd_remuneration_before=None,
         bc_eht_employer_classification=None, qc_hsf_ytd_remuneration_before=None,
         qc_hsf_employer_category=None, date_of_birth=None, pay_date=None,
         lsvcc_investment_amount=None, gender=None, pay_frequency=None,
         is_director=False, director_ni_method=None, is_final_ni_period=False,
         ytd_director_ni_gross=None, ytd_director_ni_employee_paid=None,
         ytd_director_ni_employer_paid=None, tax_residency_status=None,
         option2_cumulative_gross_before=None, option2_periods_elapsed_before=None,
         option2_federal_tax_withheld_before=None, option2_provincial_tax_withheld_before=None,
         state_income_tax_election_pct=None, w4_step2_checkbox=False, ct_withholding_code=None,
         nj_rate_table=None, w4_form_vintage=None, residence_locality=None,
         ytd_ss_wages_before=None, ytd_futa_wages_before=None, ytd_medicare_wages_before=None,
         w4_allowances_claimed=None, is_nonresident_alien=False, w4_dependents_credit_annual=None,
         w4_other_income_annual=None, w4_extra_withholding_per_period=None, residence_locality_rate=None,
         ks_k4_dependents=None, au_tfn_status=None, au_residency_status=None,
         au_tax_free_threshold_claimed=None, au_medicare_levy_exemption=None,
         au_withholding_variation_pct=None, study_loan_plan=None, study_loan_balance=None,
         ytd_sg_qualifying_earnings_before=None, au_taxability_rules=None,
         au_state_payroll_tax_ytd_remuneration_before=None, au_payroll_tax_regional_status=None,
         au_payroll_tax_charity_exempt=None, au_extra_pay_calendar=None, au_sapto_category=None,
         au_national_taxable_wages_ytd_before=None, ytd_whm_earnings_before=None):
    # The CA / AU engines now BLOCK instead of returning a silent $0 when a
    # province has no income-tax brackets / no PAYG Schedule 1 band (QA Bug 1).
    # Tests here that are about something else (levies, CPP, EI, super...) get a
    # zero-rate row so their numbers stay exactly as before.
    if country == "CA" and (work_state or "").upper() in (
            "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT") and not any(
            getattr(s, "rule_type", None) in (None, "MARGINAL_RATE", "FORMULA") for s in (state_slabs or [])):
        state_slabs = list(state_slabs or []) + [Slab(Decimal("0"), None, Decimal("0"))]
    if country == "AU" and not any(getattr(s, "rule_type", None) == "AU_PAYG_COEFFICIENT" for s in (slabs or [])):
        slabs = list(slabs or []) + [
            Slab(Decimal("0"), None, Decimal("0"), rule_type="AU_PAYG_COEFFICIENT", filing_status=scale,
                 flat_amount=Decimal("0"))
            for scale in ("SCALE_1", "SCALE_2", "SCALE_3", "SCALE_5", "SCALE_6")]
    ctx = PayrollContext(
        gross=Decimal(gross), basic=Decimal(basic if basic is not None else gross),
        country=country, rate_map=rate_map or {}, slabs=slabs or [],
        w4_filing_status=w4_filing_status, employer_tax_profiles=employer_tax_profiles or {},
        state_slabs=state_slabs or [],
        reciprocity_suppresses_work_state=reciprocity_suppresses_work_state,
        resident_state_slabs=resident_state_slabs or [],
        locality_rate=locality_rate,
        work_state=work_state, state_rate_map=state_rate_map or {},
        td1_claim_amount=td1_claim_amount, td1_additional_tax=td1_additional_tax,
        cpp_qpp_election_status=cpp_qpp_election_status,
        cpp_election_effective_date=cpp_election_effective_date,
        ytd_pensionable_earnings=ytd_pensionable_earnings, ytd_cpp2_pensionable_earnings=ytd_cpp2_pensionable_earnings,
        ytd_insurable_earnings=ytd_insurable_earnings, ytd_basic_exemption_used=ytd_basic_exemption_used,
        provincial_td1_claim_amount=provincial_td1_claim_amount, qc_tp1015_claim_amount=qc_tp1015_claim_amount,
        on_eht_ytd_remuneration_before=on_eht_ytd_remuneration_before,
        bc_eht_ytd_remuneration_before=bc_eht_ytd_remuneration_before,
        mb_he_levy_ytd_remuneration_before=mb_he_levy_ytd_remuneration_before,
        nl_hapset_ytd_remuneration_before=nl_hapset_ytd_remuneration_before,
        bc_eht_employer_classification=bc_eht_employer_classification,
        qc_hsf_ytd_remuneration_before=qc_hsf_ytd_remuneration_before,
        qc_hsf_employer_category=qc_hsf_employer_category,
        date_of_birth=date_of_birth, pay_date=pay_date, gender=gender,
        tax_residency_status=tax_residency_status,
        lsvcc_investment_amount=lsvcc_investment_amount,
        pay_frequency=pay_frequency,
        is_director=is_director, director_ni_method=director_ni_method,
        is_final_ni_period=is_final_ni_period,
        ytd_director_ni_gross=ytd_director_ni_gross,
        ytd_director_ni_employee_paid=ytd_director_ni_employee_paid,
        ytd_director_ni_employer_paid=ytd_director_ni_employer_paid,
        option2_cumulative_gross_before=option2_cumulative_gross_before,
        option2_periods_elapsed_before=option2_periods_elapsed_before,
        option2_federal_tax_withheld_before=option2_federal_tax_withheld_before,
        option2_provincial_tax_withheld_before=option2_provincial_tax_withheld_before,
        state_income_tax_election_pct=state_income_tax_election_pct,
        w4_step2_checkbox=w4_step2_checkbox,
        ct_withholding_code=ct_withholding_code,
        nj_rate_table=nj_rate_table, w4_form_vintage=w4_form_vintage,
        residence_locality=residence_locality,
        ytd_ss_wages_before=ytd_ss_wages_before, ytd_futa_wages_before=ytd_futa_wages_before,
        ytd_medicare_wages_before=ytd_medicare_wages_before,
        w4_allowances_claimed=w4_allowances_claimed, is_nonresident_alien=is_nonresident_alien,
        w4_dependents_credit_annual=w4_dependents_credit_annual, w4_other_income_annual=w4_other_income_annual,
        w4_extra_withholding_per_period=w4_extra_withholding_per_period,
        residence_locality_rate=residence_locality_rate,
        ks_k4_dependents=ks_k4_dependents,
        au_tfn_status=au_tfn_status, au_residency_status=au_residency_status,
        au_tax_free_threshold_claimed=au_tax_free_threshold_claimed,
        au_medicare_levy_exemption=au_medicare_levy_exemption,
        au_withholding_variation_pct=au_withholding_variation_pct,
        study_loan_plan=study_loan_plan, study_loan_balance=study_loan_balance,
        ytd_sg_qualifying_earnings_before=ytd_sg_qualifying_earnings_before,
        au_taxability_rules=au_taxability_rules or {},
        au_state_payroll_tax_ytd_remuneration_before=au_state_payroll_tax_ytd_remuneration_before,
        au_payroll_tax_regional_status=au_payroll_tax_regional_status,
        au_payroll_tax_charity_exempt=au_payroll_tax_charity_exempt,
        au_extra_pay_calendar=au_extra_pay_calendar,
        au_sapto_category=au_sapto_category,
        au_national_taxable_wages_ytd_before=au_national_taxable_wages_ytd_before,
        ytd_whm_earnings_before=ytd_whm_earnings_before,
    )
    return STRATEGY.calculate(ctx)


# ── India ────────────────────────────────────────────────────────────────

IN_RATES = {
    "pf": Rate("pf", Decimal("12.00"), Decimal("12.00")),
    "esi": Rate("esi", Decimal("0.75"), Decimal("3.25")),
    "pt": Rate("pt", flat_amount=Decimal("200")),
}
IN_SLABS = [
    Slab(Decimal("0"), Decimal("400000"), Decimal("0")),
    Slab(Decimal("400000"), Decimal("800000"), Decimal("5")),
    Slab(Decimal("800000"), None, Decimal("10")),
]


def test_india_esi_applies_below_ceiling():
    result = calc("IN", 20000, IN_RATES, IN_SLABS)
    assert result.employee_esi > 0


def test_india_esi_not_applicable_above_ceiling():
    result = calc("IN", 21001, IN_RATES, IN_SLABS)
    assert result.employee_esi == 0


def test_india_esi_ceiling_override_via_rate_map():
    rates = dict(IN_RATES, esi_wage_ceiling=Rate(flat_amount=Decimal("30000")))
    result = calc("IN", 25000, rates, IN_SLABS)
    assert result.employee_esi > 0  # would be 0 under the default 21000 ceiling


def test_india_zero_income():
    result = calc("IN", 0, IN_RATES, IN_SLABS)
    assert result.net_pay == 0
    assert result.tds == 0


def test_india_pt_is_flat():
    result = calc("IN", 100000, IN_RATES, IN_SLABS)
    assert result.professional_tax == Decimal("200")


def test_india_87a_rebate_zeroes_tax_at_low_income():
    result = calc("IN", 50000, IN_RATES, IN_SLABS)  # well under standard deduction + rebate limit
    assert result.tds == 0


def test_india_high_income_taxed():
    result = calc("IN", 300000, IN_RATES, IN_SLABS)
    assert result.tds > 0


IN_OLD_REGIME_SLABS = [
    Slab(Decimal("0"),       Decimal("250000"),  Decimal("0"),  tax_regime="Old"),
    Slab(Decimal("250000"),  Decimal("500000"),  Decimal("5"),  tax_regime="Old"),
    Slab(Decimal("500000"),  Decimal("1000000"), Decimal("20"), tax_regime="Old"),
    Slab(Decimal("1000000"), None,                Decimal("30"), tax_regime="Old"),
]


def test_india_old_regime_uses_old_regime_brackets_not_new_regime_ones():
    # ₹18,00,000 annual (above both regimes' 87A rebate ceiling, so the
    # comparison isn't swamped to zero by the rebate): New Regime's ₹75k
    # standard deduction + 0/400k/800k brackets vs Old Regime's ₹50k
    # deduction + steeper 5/20/30% brackets starting at ₹2.5L must produce
    # genuinely different tax, proving the OLD table (not the new one) is
    # what actually got consumed once service.py hands the engine an
    # already-disambiguated Old-regime slab list — ctx.tax_regime="Old" is
    # set directly since the calc() helper doesn't expose it.
    from app.modules.payroll.engine.base import PayrollContext as _PC
    old_ctx = _PC(gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
                  rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS, tax_regime="Old")
    new_ctx = _PC(gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
                  rate_map=IN_RATES, slabs=IN_SLABS)
    old_result = STRATEGY.calculate(old_ctx)
    new_result = STRATEGY.calculate(new_ctx)
    assert old_result.tds != new_result.tds
    assert old_result.tds > new_result.tds  # old regime's steeper brackets + lower deduction


def test_india_old_regime_standard_deduction_and_rebate_still_apply():
    # ctx.tax_regime is threaded separately from ctx.slabs — PayrollContext
    # doesn't expose tax_regime via the calc() helper's slabs arg, so this
    # confirms _calculate_annual_tax_in's own is_old branch (₹50k std ded,
    # ₹12,500/₹5L rebate) still nets to zero tax for a low old-regime
    # income even when handed the real old-regime bracket table.
    ctx_kwargs = dict(country="IN", gross=Decimal("40000"), basic=Decimal("40000"),
                       rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS)
    from app.modules.payroll.engine.base import PayrollContext as _PC
    ctx = _PC(**ctx_kwargs, tax_regime="Old")
    result = STRATEGY.calculate(ctx)
    assert result.tds == 0


# ── India Old Regime senior/super-senior age bands (§4.1/§4.2) ──────────

from app.modules.payroll.engine.countries.india import _resolve_old_regime_age_category

IN_OLD_REGIME_SENIOR_MIXED_SLABS = IN_OLD_REGIME_SLABS + [
    Slab(Decimal("0"),      Decimal("300000"),  Decimal("0"),  tax_regime="Old", filing_status="SENIOR"),
    Slab(Decimal("300000"), Decimal("500000"),  Decimal("5"),  tax_regime="Old", filing_status="SENIOR"),
    Slab(Decimal("500000"), Decimal("1000000"), Decimal("20"), tax_regime="Old", filing_status="SENIOR"),
    Slab(Decimal("1000000"), None,              Decimal("30"), tax_regime="Old", filing_status="SENIOR"),
    Slab(Decimal("0"),      Decimal("500000"),  Decimal("0"),  tax_regime="Old", filing_status="SUPER_SENIOR"),
    Slab(Decimal("500000"), Decimal("1000000"), Decimal("20"), tax_regime="Old", filing_status="SUPER_SENIOR"),
    Slab(Decimal("1000000"), None,              Decimal("30"), tax_regime="Old", filing_status="SUPER_SENIOR"),
]


def test_age_category_enabled_by_default():
    # Enabled 2026-09-10 (gap-analysis follow-up) — a resident aged 60+
    # now resolves a real age category out of the box, no add() needed.
    assert "IN" in shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES
    result = _resolve_old_regime_age_category(date(1960, 1, 1), "RESIDENT", date(2026, 6, 1))
    assert result == "SENIOR"


def test_age_category_none_without_date_of_birth_or_pay_date():
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.add("IN")
    try:
        assert _resolve_old_regime_age_category(None, "RESIDENT", date(2026, 6, 1)) is None
        assert _resolve_old_regime_age_category(date(1960, 1, 1), "RESIDENT", None) is None
    finally:
        shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.discard("IN")


def test_age_category_non_resident_always_ordinary_bands():
    # §4.2: "senior-citizen basic exemption is resident-specific" — a
    # 70-year-old non-resident must still get None (ordinary bands).
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.add("IN")
    try:
        assert _resolve_old_regime_age_category(date(1956, 1, 1), "NON_RESIDENT", date(2026, 6, 1)) is None
        assert _resolve_old_regime_age_category(date(1956, 1, 1), None, date(2026, 6, 1)) is None
    finally:
        shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.discard("IN")


def test_age_category_boundaries():
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.add("IN")
    try:
        pay_date = date(2026, 6, 1)  # FY 2026-27, FY-end = 2027-03-31
        # Turns 59 by FY-end -> ordinary bands.
        assert _resolve_old_regime_age_category(date(1968, 4, 1), "RESIDENT", pay_date) is None
        # Turns 60 by FY-end (birthday on/before 31 Mar 2027) -> SENIOR.
        assert _resolve_old_regime_age_category(date(1967, 3, 31), "RESIDENT", pay_date) == "SENIOR"
        # Turns 79 by FY-end -> still SENIOR.
        assert _resolve_old_regime_age_category(date(1948, 3, 31), "RESIDENT", pay_date) == "SENIOR"
        # Turns 80 by FY-end -> SUPER_SENIOR.
        assert _resolve_old_regime_age_category(date(1947, 3, 31), "RESIDENT", pay_date) == "SUPER_SENIOR"
    finally:
        shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.discard("IN")


def test_age_category_birthday_just_after_fy_end_does_not_yet_qualify():
    # Turns 60 on 1 April 2027 -- one day AFTER the 2026-27 FY ends
    # (2027-03-31) -- so this pay date's FY doesn't get SENIOR yet.
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.add("IN")
    try:
        result = _resolve_old_regime_age_category(date(1967, 4, 1), "RESIDENT", date(2026, 6, 1))
        assert result is None
    finally:
        shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.discard("IN")


def test_senior_resident_pays_less_than_non_senior_at_same_income():
    # Annual gross 700,000 -> taxable 650,000 after the 50k standard
    # deduction, comfortably above the 500,000 old-regime 87A rebate
    # ceiling so both employees genuinely owe tax. The only difference
    # between the slab sets is the 250k-300k slice (Nil for senior,
    # 5% ordinary) -- senior must owe strictly less than non-senior.
    from app.modules.payroll.engine.base import PayrollContext as _PC

    def _make_ctx(**kwargs):
        return _PC(
            gross=Decimal("700000") / 12, basic=Decimal("700000") / 12, country="IN",
            rate_map=IN_RATES, slabs=IN_OLD_REGIME_SENIOR_MIXED_SLABS, tax_regime="Old",
            **kwargs,
        )

    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.add("IN")
    try:
        senior_ctx = _make_ctx(
            date_of_birth=date(1961, 1, 1), tax_residency_status="RESIDENT", pay_date=date(2026, 6, 1),
        )
        senior_result = STRATEGY.calculate(senior_ctx)
    finally:
        shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.discard("IN")

    ordinary_result = STRATEGY.calculate(_make_ctx())

    assert ordinary_result.tds > Decimal("0")
    assert senior_result.tds > Decimal("0")
    assert senior_result.tds < ordinary_result.tds
    # Annual tax gap is exactly 5% of the 50,000 slice (300k senior Nil
    # ceiling minus 250k ordinary Nil ceiling) -- the only band that
    # differs between the two slab sets at this income level.
    assert (ordinary_result.annual_tax - senior_result.annual_tax) == Decimal("2500")


def test_india_pf_wage_ceiling_enabled_by_default():
    # Enabled 2026-09-10 — ₹30,000 Basic now capped at the statutory
    # ₹15,000 ceiling out of the box, no add() needed.
    assert "IN" in shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES
    result = calc("IN", 30000, IN_RATES, IN_SLABS, basic=30000)
    assert result.employee_pf == Decimal("1800.00")  # 12% of the ₹15,000 ceiling, not 30,000


def test_india_pf_wage_ceiling_applies_when_enabled():
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.add("IN")
    result = calc("IN", 30000, IN_RATES, IN_SLABS, basic=30000)
    assert result.employee_pf == Decimal("1800.00")  # 12% of the ₹15,000 ceiling, not 30,000
    assert result.employer_pf == Decimal("1800.00")


def test_india_pf_wage_ceiling_configurable_via_rate_map():
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.add("IN")
    rates = dict(IN_RATES, pf_wage_ceiling=Rate(flat_amount=Decimal("25000")))
    result = calc("IN", 30000, rates, IN_SLABS, basic=30000)
    assert result.employee_pf == Decimal("3000.00")  # 12% of the overridden ₹25,000 ceiling


def test_india_pf_wage_ceiling_does_not_affect_basic_below_ceiling():
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.add("IN")
    result = calc("IN", 10000, IN_RATES, IN_SLABS, basic=10000)
    assert result.employee_pf == Decimal("1200.00")  # 12% of 10,000 — below the ceiling, unaffected


# ── India: Code-wages object + EPS diversion + EDLI ─────────────────────
# ZP-TAX-IN-2026-27-001 §8/§9 — India Phase 1 of the gap-closure plan.

def test_india_code_wages_disabled_reverts_to_plain_basic():
    # With the switch explicitly OFF, PF stays on Basic alone — the
    # pre-Phase-A/B behavior, still reachable by discarding "IN".
    # PF wage ceiling isolated OFF too so this test proves the
    # code-wages switch specifically, not an interaction between the two
    # separately-toggleable India switches.
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")
    shared._IN_CODE_WAGES_ENABLED_COUNTRIES.discard("IN")
    result = calc("IN", 100000, IN_RATES, IN_SLABS, basic=40000)
    assert result.employee_pf == Decimal("4800.00")  # 12% of 40,000


def test_india_code_wages_add_back_enabled_by_default():
    # Enabled 2026-09-10 — Gross 100,000 / Basic 40,000 (matches the
    # document's own §8.2 worked example) now adds back out of the box,
    # no add() needed. PF wage ceiling isolated OFF so this test proves
    # the code-wages switch specifically.
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")
    assert "IN" in shared._IN_CODE_WAGES_ENABLED_COUNTRIES
    # §8.2's own worked example: 100,000 total / 40,000 core / 60,000
    # excluded / 50,000 cap (50% of 100,000) -> 10,000 add-back ->
    # 50,000 statutory wages.
    result = calc("IN", 100000, IN_RATES, IN_SLABS, basic=40000)
    assert result.employee_pf == Decimal("6000.00")  # 12% of 50,000
    assert result.employer_pf == Decimal("6000.00")


def test_india_code_wages_no_add_back_when_excluded_below_cap():
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")  # isolate from the (now default-on) PF ceiling
    # Excluded (30,000) is already below the 50,000 cap -> no add-back ->
    # statutory wages == basic, same as the switch-off case.
    result = calc("IN", 100000, IN_RATES, IN_SLABS, basic=70000)
    assert result.employee_pf == Decimal("8400.00")  # 12% of 70,000, unchanged


def test_india_code_wages_classification_override_reclassifies_a_component():
    # Phase B (2026-09-10): real per-component classification, not just
    # basic-vs-everything-else. Basic 40,000 / HRA 20,000 / Additional
    # Compensation 40,000 (gross 100,000), default classification would
    # treat HRA + Additional Compensation as excluded (60,000 total,
    # 10,000 add-back over the 50,000 cap -> 50,000 statutory wages,
    # same shape as test_india_code_wages_add_back_when_enabled above).
    # An explicit code_wages_rules override reclassifying
    # additional_compensation as core-included instead changes the
    # outcome: core = 40,000 + 40,000 = 80,000; excluded = HRA's 20,000
    # only, below the 50,000 cap -> no add-back -> statutory wages 80,000.
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")
    shared._IN_CODE_WAGES_ENABLED_COUNTRIES.add("IN")
    from app.modules.payroll.engine.base import PayrollContext as _PC

    ctx = _PC(
        gross=Decimal("100000"), basic=Decimal("40000"), hra=Decimal("20000"),
        additional_compensation=Decimal("40000"), country="IN",
        rate_map=IN_RATES, slabs=IN_SLABS,
        code_wages_rules={"additional_compensation": True},
    )
    result = STRATEGY.calculate(ctx)
    assert result.employee_pf == Decimal("9600.00")   # 12% of 80,000
    assert result.employer_pf == Decimal("9600.00")


def test_india_eps_zero_until_configured():
    # No "eps_rate" row configured -> employer_eps stays 0 and the full
    # employer_pf shows as residual, no hardcoded fallback guessed. PF
    # wage ceiling isolated OFF so this test proves EPS specifically.
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")
    result = calc("IN", 20000, IN_RATES, IN_SLABS, basic=20000)
    assert result.employer_pf == Decimal("2400.00")
    assert result.employer_eps == Decimal("0")
    assert result.employer_pf_residual == Decimal("2400.00")


def test_india_eps_diversion_when_configured():
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")  # isolate from the (now default-on) PF ceiling
    rates = dict(IN_RATES, eps_rate=Rate(employer_rate_pct=Decimal("8.33")))
    result = calc("IN", 20000, rates, IN_SLABS, basic=20000)
    assert result.employer_pf == Decimal("2400.00")       # unchanged: 12% of 20,000
    assert result.employer_eps == Decimal("1666.00")      # 8.33% of 20,000
    assert result.employer_pf_residual == Decimal("734.00")  # the rest, computed not hardcoded
    assert result.employer_eps + result.employer_pf_residual == result.employer_pf


def test_india_eps_capped_by_its_own_wage_ceiling():
    # PF ceiling switch explicitly OFF (isolated) so employer_pf itself
    # stays uncapped at 12% of 30,000 — this test proves EPS's OWN
    # ceiling is independent of the separately-toggleable PF ceiling.
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.discard("IN")
    rates = dict(
        IN_RATES,
        eps_rate=Rate(employer_rate_pct=Decimal("8.33")),
        eps_wage_ceiling=Rate(flat_amount=Decimal("15000")),
    )
    result = calc("IN", 30000, rates, IN_SLABS, basic=30000)
    assert result.employer_pf == Decimal("3600.00")
    assert result.employer_eps == Decimal("1249.50")      # 8.33% of the capped 15,000
    assert result.employer_pf_residual == Decimal("2350.50")


def test_india_edli_zero_until_configured():
    result = calc("IN", 30000, IN_RATES, IN_SLABS, basic=30000)
    assert result.employer_edli == Decimal("0")


def test_india_edli_when_configured():
    rates = dict(
        IN_RATES,
        edli_rate=Rate(employer_rate_pct=Decimal("0.5")),
        edli_wage_ceiling=Rate(flat_amount=Decimal("15000")),
    )
    # Basic 30,000, capped at EDLI's own ₹15,000 ceiling.
    result = calc("IN", 30000, rates, IN_SLABS, basic=30000)
    assert result.employer_edli == Decimal("75.00")  # 0.5% of the capped 15,000


# ── India: Gratuity (a termination liability, not a payroll deduction) ──

def test_gratuity_fails_closed_when_min_years_unconfigured():
    result = calculate_gratuity(date(2018, 1, 1), date(2026, 1, 1), Decimal("26000"), {})
    assert result["eligible"] is False
    assert result["gratuity_amount"] == Decimal("0")


def test_gratuity_below_minimum_qualifying_years():
    rates = {"gratuity_min_yrs": Rate(flat_amount=Decimal("5"))}
    # 3 years of service, minimum is 5 -> not eligible.
    result = calculate_gratuity(date(2023, 1, 1), date(2026, 1, 1), Decimal("26000"), rates)
    assert result["eligible"] is False


def test_gratuity_computed_correctly_at_ordinary_resignation():
    rates = {"gratuity_min_yrs": Rate(flat_amount=Decimal("5"))}
    # Exactly 8 years, 4 months (remainder < 6, no round-up).
    # 26,000/26 = 1,000/day * 15 days = 15,000/year * 8 years = 120,000.
    result = calculate_gratuity(date(2017, 9, 1), date(2026, 1, 1), Decimal("26000"), rates)
    assert result["eligible"] is True
    assert result["gratuity_amount"] == Decimal("120000.00")


def test_gratuity_partial_year_rounds_up_at_six_months():
    rates = {"gratuity_min_yrs": Rate(flat_amount=Decimal("5"))}
    # 7 years, exactly 6 months -> rounds up to 8 completed years.
    result = calculate_gratuity(date(2018, 7, 1), date(2026, 1, 1), Decimal("26000"), rates)
    assert result["gratuity_amount"] == Decimal("120000.00")  # same as the 8-year case above


def test_gratuity_partial_year_does_not_round_up_below_six_months():
    rates = {"gratuity_min_yrs": Rate(flat_amount=Decimal("5"))}
    # 7 years, 5 months -> stays 7 completed years, not 8.
    result = calculate_gratuity(date(2018, 8, 1), date(2026, 1, 1), Decimal("26000"), rates)
    assert result["gratuity_amount"] == Decimal("105000.00")  # 15,000 * 7


def test_gratuity_death_waives_minimum_service_even_when_unconfigured():
    # Only 2 years of service, no gratuity_min_yrs configured
    # at all -> still eligible, because DEATH waives the minimum-service
    # test entirely (a real, well-established Act rule, not a guess).
    result = calculate_gratuity(date(2024, 1, 1), date(2026, 1, 1), Decimal("26000"), {}, eligibility_event="DEATH")
    assert result["eligible"] is True
    assert result["gratuity_amount"] == Decimal("30000.00")  # 15,000 * 2


def test_gratuity_fixed_term_uses_pro_rata_fractional_years():
    # 18 months fixed-term contract -> 1.5 years pro-rata, no min-service
    # gate and no 6-month rounding (both are for the ordinary path only).
    result = calculate_gratuity(date(2024, 7, 1), date(2026, 1, 1), Decimal("26000"), {}, is_fixed_term=True)
    assert result["eligible"] is True
    assert result["gratuity_amount"] == Decimal("22500.00")  # 15,000 * 1.5


MH_PT_FLAT = [
    Slab(Decimal("0"), Decimal("7500"), rule_type="PT_FLAT", filing_status="MALE", flat_amount=Decimal("0")),
    Slab(Decimal("7501"), Decimal("10000"), rule_type="PT_FLAT", filing_status="MALE", flat_amount=Decimal("175")),
    Slab(Decimal("10001"), None, rule_type="PT_FLAT", filing_status="MALE", flat_amount=Decimal("200"), adjustment_amount=Decimal("300")),
    Slab(Decimal("0"), Decimal("25000"), rule_type="PT_FLAT", filing_status="FEMALE", flat_amount=Decimal("0")),
    Slab(Decimal("25001"), None, rule_type="PT_FLAT", filing_status="FEMALE", flat_amount=Decimal("200"), adjustment_amount=Decimal("300")),
]


def test_pt_maharashtra_male_bracket():
    result = calc("IN", 15000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT, gender="MALE")
    assert result.professional_tax == Decimal("200")


def test_pt_maharashtra_female_bracket_different_threshold():
    # Same 15,000 gross a Male pays ₹200 on above -> Female is still under
    # her ₹25,000 Nil threshold entirely.
    result = calc("IN", 15000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT, gender="FEMALE")
    assert result.professional_tax == Decimal("0")


def test_pt_maharashtra_female_above_own_threshold():
    result = calc("IN", 30000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT, gender="FEMALE")
    assert result.professional_tax == Decimal("200")


def test_pt_maharashtra_february_override_male():
    result = calc(
        "IN", 15000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT,
        gender="MALE", pay_date=date(2027, 2, 15),
    )
    assert result.professional_tax == Decimal("300")


def test_pt_maharashtra_non_february_uses_ordinary_tier():
    result = calc(
        "IN", 15000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT,
        gender="MALE", pay_date=date(2027, 3, 15),
    )
    assert result.professional_tax == Decimal("200")


def test_pt_maharashtra_unrecorded_gender_fails_closed_not_a_guess():
    # No gender recorded -> every candidate tier in this income band is
    # gender-tagged and none of them can be safely assumed, so this must
    # fall back to the state/country-level flat PT rate, NOT arbitrarily
    # charge whichever gender's bracket happens to sort first.
    result = calc("IN", 15000, IN_RATES, IN_SLABS, state_slabs=MH_PT_FLAT, gender=None)
    assert result.professional_tax == Decimal("200")  # falls back to IN_RATES' flat country-level "pt" = 200


def test_pt_telangana_still_ungated_by_gender_unaffected():
    # Telangana's original shape (no filing_status/gender tags at all) —
    # confirms the new gender-tagged path doesn't disturb the existing,
    # already-shipped Telangana bracket resolution.
    tg_slabs = [
        Slab(Decimal("0"), Decimal("15000"), rule_type="PT_FLAT", flat_amount=Decimal("0")),
        Slab(Decimal("15001"), Decimal("20000"), rule_type="PT_FLAT", flat_amount=Decimal("150")),
        Slab(Decimal("20001"), None, rule_type="PT_FLAT", flat_amount=Decimal("200")),
    ]
    result = calc("IN", 18000, IN_RATES, IN_SLABS, state_slabs=tg_slabs)
    assert result.professional_tax == Decimal("150")


# ── India: real state PT data (ZP-TAX-IN-2026-27-001 §13/§14, Phase C) ──
# Golden-test IDs match the document's own §21 suite (IN-PT-KA-001,
# IN-PT-MH-001, IN-PT-CHN-001) — same real published figures now seeded
# in hardcoded_defaults.py's _TAX_SLABS_BY_COUNTRY["IN"], reproduced here
# as standalone Slab fixtures (decoupled from the seed dict, matching
# this file's existing IN_SLABS/MH_PT_FLAT convention) so these tests
# don't depend on that dict's exact shape/order.

KA_PT_FLAT = [
    Slab(Decimal("0"), Decimal("24999"), rule_type="PT_FLAT", flat_amount=Decimal("0")),
    Slab(Decimal("25000"), None, rule_type="PT_FLAT", flat_amount=Decimal("200")),
]

ODISHA_PT_FLAT = [
    Slab(Decimal("0"), Decimal("5000"), rule_type="PT_FLAT", flat_amount=Decimal("0")),
    Slab(Decimal("5001"), Decimal("6000"), rule_type="PT_FLAT", flat_amount=Decimal("30")),
    Slab(Decimal("6001"), Decimal("8000"), rule_type="PT_FLAT", flat_amount=Decimal("50")),
    Slab(Decimal("8001"), Decimal("10000"), rule_type="PT_FLAT", flat_amount=Decimal("75")),
    Slab(Decimal("10001"), Decimal("15000"), rule_type="PT_FLAT", flat_amount=Decimal("100")),
    Slab(Decimal("15001"), Decimal("20000"), rule_type="PT_FLAT", flat_amount=Decimal("150")),
    Slab(Decimal("20001"), None, rule_type="PT_FLAT", flat_amount=Decimal("200")),
]

CHENNAI_PT_FLAT = [
    Slab(Decimal("0"), Decimal("21000"), rule_type="PT_FLAT", flat_amount=Decimal("0"), assessment_basis="HALF_YEAR_INCOME"),
    Slab(Decimal("21001"), Decimal("30000"), rule_type="PT_FLAT", flat_amount=Decimal("180"), assessment_basis="HALF_YEAR_INCOME"),
    Slab(Decimal("30001"), Decimal("45000"), rule_type="PT_FLAT", flat_amount=Decimal("425"), assessment_basis="HALF_YEAR_INCOME"),
    Slab(Decimal("45001"), Decimal("60000"), rule_type="PT_FLAT", flat_amount=Decimal("930"), assessment_basis="HALF_YEAR_INCOME"),
    Slab(Decimal("60001"), Decimal("75000"), rule_type="PT_FLAT", flat_amount=Decimal("1025"), assessment_basis="HALF_YEAR_INCOME"),
    Slab(Decimal("75001"), None, rule_type="PT_FLAT", flat_amount=Decimal("1250"), assessment_basis="HALF_YEAR_INCOME"),
]


def test_pt_karnataka_below_threshold_is_nil():
    result = calc("IN", 24999, IN_RATES, IN_SLABS, state_slabs=KA_PT_FLAT)
    assert result.professional_tax == Decimal("0")


def test_pt_karnataka_at_and_above_threshold():
    # IN-PT-KA-001: Karnataka employee salary ₹30,000 monthly -> PT ₹200.
    result = calc("IN", 30000, IN_RATES, IN_SLABS, state_slabs=KA_PT_FLAT)
    assert result.professional_tax == Decimal("200")
    boundary_result = calc("IN", 25000, IN_RATES, IN_SLABS, state_slabs=KA_PT_FLAT)
    assert boundary_result.professional_tax == Decimal("200")


def test_pt_odisha_bracket_ladder_boundaries():
    cases = [
        (5000, "0"), (5001, "30"), (6000, "30"), (6001, "50"),
        (10000, "75"), (10001, "100"), (20000, "150"), (20001, "200"), (50000, "200"),
    ]
    for gross, expected in cases:
        result = calc("IN", gross, IN_RATES, IN_SLABS, state_slabs=ODISHA_PT_FLAT)
        assert result.professional_tax == Decimal(expected), f"gross={gross}"


def test_pt_chennai_half_year_without_configured_deduct_month_stays_zero():
    # No pt_half_year_deduct_month_1/_2 configured (as documented — the
    # source doesn't give Chennai's due date) -> fails closed to ₹0 even
    # for a high-earning employee, every month.
    result = calc(
        "IN", 20000, IN_RATES, IN_SLABS, state_slabs=CHENNAI_PT_FLAT,
        pay_date=date(2027, 1, 15),
    )
    assert result.professional_tax == Decimal("0")


def test_pt_chennai_half_year_charges_only_in_configured_month():
    # IN-PT-CHN-001: half-yearly average income above ₹75,001 -> local PT
    # ₹1,250 for the half-year. Monthly gross ₹20,000 -> half-yearly
    # income ₹120,000 (this engine's own disclosed 6x-current-period
    # approximation), comfortably in the top band.
    chn_rates = {"pt_half_year_deduct_month_1": Rate(flat_amount=Decimal("4"))}  # April, hypothetically configured
    in_month = calc(
        "IN", 20000, IN_RATES, IN_SLABS, state_slabs=CHENNAI_PT_FLAT, state_rate_map=chn_rates,
        pay_date=date(2027, 4, 10),
    )
    assert in_month.professional_tax == Decimal("1250")
    outside_month = calc(
        "IN", 20000, IN_RATES, IN_SLABS, state_slabs=CHENNAI_PT_FLAT, state_rate_map=chn_rates,
        pay_date=date(2027, 5, 10),
    )
    assert outside_month.professional_tax == Decimal("0")


def test_pt_chennai_half_year_below_threshold_is_nil_even_in_configured_month():
    chn_rates = {"pt_half_year_deduct_month_1": Rate(flat_amount=Decimal("4"))}
    result = calc(
        "IN", 3000, IN_RATES, IN_SLABS, state_slabs=CHENNAI_PT_FLAT, state_rate_map=chn_rates,
        pay_date=date(2027, 4, 10),
    )  # half-yearly income 18,000 -> Nil band
    assert result.professional_tax == Decimal("0")


def test_lwf_zero_when_unconfigured():
    result = calc("IN", 20000, IN_RATES, IN_SLABS, pay_date=date(2027, 1, 15))
    assert result.employee_lwf == Decimal("0")
    assert result.employer_lwf == Decimal("0")


def test_lwf_charged_only_in_configured_month():
    ka_lwf_rates = {
        "lwf_deduct_month": Rate(flat_amount=Decimal("1")),  # January
        "lwf_employee_amt": Rate(flat_amount=Decimal("50")),
        "lwf_employer_amt": Rate(flat_amount=Decimal("100")),
    }
    result = calc("IN", 20000, IN_RATES, IN_SLABS, state_rate_map=ka_lwf_rates, pay_date=date(2027, 1, 15))
    assert result.employee_lwf == Decimal("50")
    assert result.employer_lwf == Decimal("100")


def test_lwf_not_charged_outside_configured_month():
    ka_lwf_rates = {
        "lwf_deduct_month": Rate(flat_amount=Decimal("1")),  # January
        "lwf_employee_amt": Rate(flat_amount=Decimal("50")),
        "lwf_employer_amt": Rate(flat_amount=Decimal("100")),
    }
    result = calc("IN", 20000, IN_RATES, IN_SLABS, state_rate_map=ka_lwf_rates, pay_date=date(2027, 6, 15))
    assert result.employee_lwf == Decimal("0")
    assert result.employer_lwf == Decimal("0")


def test_lwf_reduces_net_pay():
    ka_lwf_rates = {
        "lwf_deduct_month": Rate(flat_amount=Decimal("1")),
        "lwf_employee_amt": Rate(flat_amount=Decimal("50")),
        "lwf_employer_amt": Rate(flat_amount=Decimal("100")),
    }
    with_lwf = calc("IN", 20000, IN_RATES, IN_SLABS, state_rate_map=ka_lwf_rates, pay_date=date(2027, 1, 15))
    without_lwf = calc("IN", 20000, IN_RATES, IN_SLABS, pay_date=date(2027, 1, 15))
    assert without_lwf.net_pay - with_lwf.net_pay == Decimal("50")  # only the EMPLOYEE side reduces net pay


# ── India: Forms 122/123/124 consumption (§6.1/§6.2, gap-closure Phase E) ──
# service.py's get_india_salary_tds_inputs resolves these from real
# Approved/Issued form rows; these tests exercise the engine-side
# consumption directly via PayrollContext, matching this file's existing
# direct-construction convention for fields calc() doesn't expose.

def test_other_income_for_tds_increases_annual_tax():
    from app.modules.payroll.engine.base import PayrollContext as _PC
    without = STRATEGY.calculate(_PC(gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS))
    with_other_income = STRATEGY.calculate(_PC(
        gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS,
        other_income_for_tds=Decimal("100000"),
    ))
    # Both firmly in the >800,000 10% band before and after -> exactly 10% of the added income.
    assert with_other_income.annual_tax - without.annual_tax == Decimal("10000")


def test_tds_already_deducted_credits_net_liability_not_the_breakdown():
    from app.modules.payroll.engine.base import PayrollContext as _PC
    base = STRATEGY.calculate(_PC(gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS))
    credited = STRATEGY.calculate(_PC(
        gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS,
        tds_already_deducted=Decimal("12000"),
    ))
    assert credited.annual_tax == base.annual_tax  # breakdown fields unaffected, only the net monthly figure
    assert base.tds - credited.tds == Decimal("1000")  # 12,000 credit / 12 months


def test_claims_total_reduces_old_regime_taxable_income_only():
    from app.modules.payroll.engine.base import PayrollContext as _PC
    without_claim = STRATEGY.calculate(_PC(
        gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
        rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS, tax_regime="Old",
    ))
    with_claim = STRATEGY.calculate(_PC(
        gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
        rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS, tax_regime="Old",
        annual_claims_total=Decimal("200000"),
    ))
    assert without_claim.annual_tax - with_claim.annual_tax == Decimal("60000")  # 200,000 * 30% top band

    # Same claim under New regime -> zero effect (AC-08-style regime separation).
    new_without = STRATEGY.calculate(_PC(gross=Decimal("150000"), basic=Decimal("150000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS))
    new_with_claim = STRATEGY.calculate(_PC(
        gross=Decimal("150000"), basic=Decimal("150000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS,
        annual_claims_total=Decimal("200000"),
    ))
    assert new_with_claim.annual_tax == new_without.annual_tax


def test_perquisites_total_increases_taxable_income_under_both_regimes():
    from app.modules.payroll.engine.base import PayrollContext as _PC
    new_without = STRATEGY.calculate(_PC(gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS))
    new_with = STRATEGY.calculate(_PC(
        gross=Decimal("200000"), basic=Decimal("200000"), country="IN", rate_map=IN_RATES, slabs=IN_SLABS,
        annual_perquisites_total=Decimal("100000"),
    ))
    assert new_with.annual_tax - new_without.annual_tax == Decimal("10000")

    old_without = STRATEGY.calculate(_PC(
        gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
        rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS, tax_regime="Old",
    ))
    old_with = STRATEGY.calculate(_PC(
        gross=Decimal("150000"), basic=Decimal("150000"), country="IN",
        rate_map=IN_RATES, slabs=IN_OLD_REGIME_SLABS, tax_regime="Old",
        annual_perquisites_total=Decimal("100000"),
    ))
    assert old_with.annual_tax - old_without.annual_tax == Decimal("30000")  # top old-regime band is 30%


def test_gratuity_capped_at_configured_max():
    rates = {
        "gratuity_min_yrs": Rate(flat_amount=Decimal("5")),
        "gratuity_max_amt": Rate(flat_amount=Decimal("2000000")),
    }
    # A very high last-drawn wage that would otherwise exceed the notified cap.
    result = calculate_gratuity(date(2000, 1, 1), date(2026, 1, 1), Decimal("500000"), rates)
    assert result["gratuity_amount"] == Decimal("2000000")  # capped, not the uncapped ~7.5M


# ── United States ────────────────────────────────────────────────────────

US_RATES = {
    "social-security": Rate("social-security", Decimal("6.20"), Decimal("6.20")),
    "medicare": Rate("medicare", Decimal("1.45"), Decimal("1.45")),
}
US_SLABS = [
    Slab(Decimal("0"), Decimal("11925"), Decimal("10")),
    Slab(Decimal("11925"), Decimal("48475"), Decimal("12")),
    Slab(Decimal("48475"), None, Decimal("22")),
]


def test_us_social_security_below_wage_base():
    result = calc("US", 5000, US_RATES, US_SLABS)  # $60k/yr, under $184,500 base
    assert result.social_security == pytest.approx(Decimal("310.00"), abs=Decimal("0.01"))


def test_us_social_security_capped_at_wage_base():
    result = calc("US", 30000, US_RATES, US_SLABS)  # $360k/yr, well above the wage base
    annual_ss = result.social_security * 12
    assert annual_ss < Decimal("360000") * Decimal("0.062")  # capped, not linear


def test_us_social_security_wage_base_is_2026_184500_not_stale_176100():
    """Regression test (ZP-TAX-US-2026-001 §3.1 gap-closure audit,
    2026-09-13): _US_SOCIAL_SECURITY_WAGE_BASE had been left at 2025's
    $176,100 SSA figure instead of 2026's $184,500 — this is the exact
    engine-level fallback constant hit whenever no org-scoped
    ss_wage_base ContributionRate row is configured (US_RATES here has
    none, so this test exercises that fallback path directly, same as
    every other test above using US_RATES). At $250,000/yr, well above
    both the stale and correct wage base, the max annual employee SS tax
    must be $11,439.00 (184,500 x 6.2%) -- $10,918.20 (176,100 x 6.2%)
    would be the wrong, stale answer."""
    result = calc("US", Decimal("250000") / 12, US_RATES, US_SLABS)
    annual_ss = result.social_security * 12
    assert annual_ss == pytest.approx(Decimal("11439.00"), abs=Decimal("0.05"))


def test_us_medicare_additional_above_threshold():
    below = calc("US", Decimal("16000"), US_RATES, US_SLABS)   # $192k/yr — under $200k
    above = calc("US", Decimal("18000"), US_RATES, US_SLABS)   # $216k/yr — over $200k
    below_rate = below.medicare / (Decimal("16000"))
    above_rate = above.medicare / (Decimal("18000"))
    assert above_rate > below_rate  # additional 0.9% kicked in


def test_us_wage_base_override_via_rate_map():
    rates = dict(US_RATES, ss_wage_base=Rate(flat_amount=Decimal("50000")))
    result = calc("US", 10000, rates, US_SLABS)  # $120k/yr, over the overridden $50k base
    default_result = calc("US", 10000, US_RATES, US_SLABS)
    assert result.social_security < default_result.social_security


def test_us_ytd_ss_wage_base_room_mid_period_crossing():
    """ZP-TAX-US-2026-001 §3.1, gap-closure Plan Phase 2a: employee
    already has $180,000 YTD SS-taxable wages (room: $4,500 left to the
    $184,500 wage base). A $10,000 gross period fills only that
    remaining room, not the whole period gross — same "room = cap -
    ytd_before" shape as Canada's own CPP first-layer test above."""
    result = calc(
        "US", 10000, US_RATES, US_SLABS,
        ytd_ss_wages_before=Decimal("180000"),
    )
    assert result.social_security == Decimal("279.00")   # 4500 * 6.2%
    assert result.employer_social_security == Decimal("279.00")
    assert result.ytd_ss_wages_after == Decimal("184500.00")  # 180000 + 4500, exactly the cap


def test_us_ytd_ss_wage_base_already_maxed_stays_zero():
    """Room already fully consumed (ytd_before == wage base) — this
    period's SS must be exactly $0, not a guessed partial amount, and
    ytd_after must stay pinned at the cap, not grow further."""
    result = calc(
        "US", 10000, US_RATES, US_SLABS,
        ytd_ss_wages_before=Decimal("184500"),
    )
    assert result.social_security == Decimal("0.00")
    assert result.employer_social_security == Decimal("0.00")
    assert result.ytd_ss_wages_after == Decimal("184500.00")


def test_us_ytd_futa_wage_base_room_mid_period_crossing():
    """Same room-based cap shape as Social Security above, for FUTA's
    $7,000 wage base: $6,500 YTD before (room $500), $2,000 period gross
    -> only $500 subject."""
    result = calc(
        "US", 2000, US_RATES, US_SLABS,
        ytd_futa_wages_before=Decimal("6500"),
    )
    # Full 6.0% statutory rate applies (no SUI profile configured in this
    # test, same convention as every other FUTA test in this file).
    assert result.employer_futa == Decimal("30.00")   # 500 * 6.0%
    assert result.ytd_futa_wages_after == Decimal("7000.00")


def test_us_ytd_medicare_additional_threshold_crossed_mid_period():
    """Additional Medicare is a THRESHOLD, not a cap — once cumulative
    Medicare wages cross $200,000, every dollar above stays taxed at the
    extra 0.9% for the rest of the year. $195,000 YTD before (room
    $5,000 before the threshold), $10,000 period gross -> $5,000 below
    the line (regular 1.45% only) and $5,000 above it (1.45% + 0.9%)."""
    result = calc(
        "US", 10000, US_RATES, US_SLABS,
        ytd_medicare_wages_before=Decimal("195000"),
    )
    # 10000 * 1.45% (regular, applies to the whole period regardless) +
    # 5000 * 0.9% (only the portion above the threshold).
    assert result.medicare == Decimal("190.00")  # 145.00 + 45.00
    assert result.ytd_medicare_wages_after == Decimal("205000.00")  # 195000 + 10000


def test_us_ytd_dormant_by_default_matches_prior_annualized_behavior():
    """No ytd_*_before supplied (every employee before this phase, and
    every employee until a real accumulator row exists) — byte-for-byte
    identical to the pre-YTD current-period-annualized estimate, and
    ytd_*_after all resolve to None (not 0), the same "not applicable"
    convention every other YTD field in this engine uses."""
    result = calc("US", 5000, US_RATES, US_SLABS)  # $60k/yr, well under any cap
    assert result.social_security == pytest.approx(Decimal("310.00"), abs=Decimal("0.01"))
    assert result.ytd_ss_wages_after is None
    assert result.ytd_futa_wages_after is None
    assert result.ytd_medicare_wages_after is None


def test_us_weekly_pay_frequency_annualizes_correctly_not_as_monthly():
    """Regression test (ZP-TAX-US-2026-001, gap-closure Plan Phase 2c):
    us.py previously hardcoded MONTHS_PER_YEAR regardless of
    ctx.pay_frequency, so a Weekly employee's gross was wrongly
    annualized as if paid monthly (x12 instead of x52) — a $4,000/week
    employee ($208,000/yr at the correct x52 annualization, above the
    $184,500 SS wage base) would instead have been annualized to only
    $48,000/yr (4000*12), never crossing the cap at all, so this
    employee's SS would have been charged on the full uncapped gross
    every single week (a much larger error, compounding week after week)
    instead of correctly capping ONCE at the true $184,500 annual figure
    and spreading that capped amount evenly: $184,500 * 6.2% = $11,439.00
    (the same 2026 annual max proven in the SS-wage-base regression test
    above) / 52 weeks = $219.98/week."""
    result = calc("US", Decimal("4000"), US_RATES, US_SLABS, pay_frequency="Weekly")
    assert result.social_security == pytest.approx(Decimal("219.98"), abs=Decimal("0.01"))


def test_us_monthly_pay_frequency_is_the_default_unaffected_by_phase_2c():
    """No pay_frequency supplied (every employee before this field existed,
    and every employee who hasn't explicitly set one) must remain
    byte-for-byte the same Monthly/12 annualization as always."""
    result = calc("US", Decimal("5000"), US_RATES, US_SLABS)
    assert result.social_security == pytest.approx(Decimal("310.00"), abs=Decimal("0.01"))


def test_us_w4_pre_2020_allowance_reduces_taxable_wages():
    """ZP-TAX-US-2026-001 §3.4, gap-closure Plan Phase 2d: the legacy
    (pre-2020) allowance amount ($4,300/allowance, Pub. 15-T 2026) only
    applies when w4_form_vintage is genuinely "PRE_2020" AND a real
    allowance count is on file — 3 allowances x $4,300 = $12,900 off
    $60,000/yr taxable wages."""
    with_allowances = calc(
        "US", 5000, US_RATES, US_SLABS, w4_form_vintage="PRE_2020", w4_allowances_claimed=3,
    )
    without = calc("US", 5000, US_RATES, US_SLABS, w4_form_vintage="PRE_2020")
    assert with_allowances.federal_income_tax < without.federal_income_tax


def test_us_w4_pre_2020_allowance_ignored_on_2020_plus_form():
    """The SAME allowance count on file must be a complete no-op for a
    2020+ (or unset) W-4 vintage — never read outside the legacy path."""
    result_2020plus = calc(
        "US", 5000, US_RATES, US_SLABS, w4_form_vintage="2020_PLUS", w4_allowances_claimed=3,
    )
    result_unset = calc("US", 5000, US_RATES, US_SLABS, w4_allowances_claimed=3)
    assert result_2020plus.federal_income_tax == result_unset.federal_income_tax


def test_us_w4_nra_additional_wage_amount_defaults_to_zero_no_op():
    """The NRA additional-wage amount has no literal figure in the
    source document at all (only "configure by vintage/frequency") — it
    must default to $0/no-op until Tax Ops explicitly configures
    "w4_nra_addl_wage_amount", never guessed. is_nonresident_alien=True
    with no rate_map entry must be byte-for-byte identical to False."""
    flagged = calc("US", 5000, US_RATES, US_SLABS, is_nonresident_alien=True)
    unflagged = calc("US", 5000, US_RATES, US_SLABS, is_nonresident_alien=False)
    assert flagged.federal_income_tax == unflagged.federal_income_tax


def test_us_w4_nra_additional_wage_amount_applied_when_configured():
    """Once Tax Ops configures a real w4_nra_addl_wage_amount, an
    is_nonresident_alien employee's taxable wages increase by that
    amount, raising their federal tax versus an otherwise-identical
    employee without the flag."""
    rates = dict(US_RATES, w4_nra_addl_wage_amount=Rate(flat_amount=Decimal("10000")))
    flagged = calc("US", 5000, rates, US_SLABS, is_nonresident_alien=True)
    unflagged = calc("US", 5000, rates, US_SLABS, is_nonresident_alien=False)
    assert flagged.federal_income_tax > unflagged.federal_income_tax


def test_us_w4_step3_dependents_credit_reduces_tax_never_below_zero():
    """Step 3's certified annual credit is subtracted directly from the
    computed annual tax (not a wage adjustment) — a large enough credit
    must floor federal tax at exactly $0, never negative."""
    small_credit = calc("US", 5000, US_RATES, US_SLABS, w4_dependents_credit_annual=Decimal("500"))
    baseline = calc("US", 5000, US_RATES, US_SLABS)
    assert small_credit.federal_income_tax < baseline.federal_income_tax
    huge_credit = calc("US", 5000, US_RATES, US_SLABS, w4_dependents_credit_annual=Decimal("999999"))
    assert huge_credit.federal_income_tax == Decimal("0.00")


def test_us_w4_step4a_other_income_increases_taxable_wages():
    """Step 4(a) other income is added directly to annual taxable wages
    (already an annual figure per the employee's own certification)."""
    with_other_income = calc("US", 5000, US_RATES, US_SLABS, w4_other_income_annual=Decimal("20000"))
    baseline = calc("US", 5000, US_RATES, US_SLABS)
    assert with_other_income.federal_income_tax > baseline.federal_income_tax


def test_us_w4_step4c_extra_withholding_added_flat_per_period():
    """Step 4(c) is a flat PER-PAY-PERIOD dollar amount added directly to
    withholding — never annualized/de-annualized, so the increase must
    be EXACTLY the entered amount, not scaled by periods_per_year."""
    result = calc("US", 5000, US_RATES, US_SLABS, w4_extra_withholding_per_period=Decimal("100"))
    baseline = calc("US", 5000, US_RATES, US_SLABS)
    assert result.federal_income_tax - baseline.federal_income_tax == Decimal("100.00")


def test_us_locality_higher_of_uses_work_rate_when_work_rate_is_higher():
    """ZP-TAX-US-2026-001 §7.1, gap-closure Plan Phase 3: a generic
    "higher of resident vs. work locality rate" mechanism for
    locality_type="PSD_EIT_LST" rows (PA Act 32's own motivating
    example, but nothing here is PA-specific) — when the WORK locality's
    nonresident rate (2.5%) is higher than the RESIDENCE locality's
    resident rate (1.0%), the work rate wins, applied against the
    employee's full annual gross ($60,000/yr): $60,000 x 2.5% / 12 =
    $125.00/mo."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("2.5"), locality_type="PSD_EIT_LST")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("1.0"), locality_type="PSD_EIT_LST")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("125.00"), abs=Decimal("0.01"))


def test_us_locality_higher_of_uses_resident_rate_when_resident_rate_is_higher():
    """Same mechanism, reversed: RESIDENCE locality's resident rate
    (3.0%) is higher than the WORK locality's nonresident rate (1.0%) —
    the resident rate wins: $60,000 x 3.0% / 12 = $150.00/mo."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("1.0"), locality_type="PSD_EIT_LST")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("3.0"), locality_type="PSD_EIT_LST")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("150.00"), abs=Decimal("0.01"))


def test_us_locality_higher_of_does_not_activate_for_ordinary_municipal_type():
    """The comparison is gated on BOTH sides genuinely being
    locality_type="PSD_EIT_LST" — an ordinary MUNICIPAL row (Detroit-
    style) must fall through to the plain single-row lookup instead,
    completely unaffected by this mechanism, even with a residence rate
    also configured."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("1.2"), locality_type="MUNICIPAL")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("9.9"), locality_type="PSD_EIT_LST")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    # Plain lookup on the work row alone: resident_rate_pct is None on
    # it, so falls back to its own nonresident_rate_pct (1.2%), NOT the
    # much larger 9.9% residence rate.
    assert result.local_tax == pytest.approx(Decimal("60.00"), abs=Decimal("0.01"))  # 60000 * 1.2% / 12


def test_us_locality_higher_of_no_residence_locality_falls_back_to_generic():
    """No residence_locality_rate configured at all (the common case —
    zero PSD_EIT_LST data is seeded anywhere yet) — must not crash, and
    must fall back to the plain generic lookup on the work locality row
    alone."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("2.0"), locality_type="PSD_EIT_LST")
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("100.00"), abs=Decimal("0.01"))  # 60000 * 2.0% / 12


# ── PA Local Services Tax (LST) — Production-Readiness Plan Phase 4,
# 2026-09-16. flat_amount on a PSD_EIT_LST row means the LST annual fee,
# STACKING on top of the EIT rate result, not replacing it (the bug this
# fixes: flat_amount used to silently win over the rate_pct branch and
# discard the EIT entirely).

def test_us_pa_lst_stacks_on_top_of_eit():
    """EIT (1.0%) + LST ($52/yr) together — $60,000/yr, no residence
    locality (plain single-row lookup path): EIT = 60000*1%/12 = $50.00/mo,
    LST = 52/12 = $4.33/mo, total $54.33/mo — NOT just one or the other."""
    work_locality = LocalityRateStub(
        nonresident_rate_pct=Decimal("1.0"), flat_amount=Decimal("52"),
        lst_exemption_threshold=Decimal("12000"), locality_type="PSD_EIT_LST",
    )
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("54.33"), abs=Decimal("0.01"))


def test_us_pa_lst_exempt_below_threshold():
    """$9,600/yr, below the $12,000 exemption threshold — LST must NOT
    apply; only EIT (9600*1%/12 = $8.00/mo)."""
    work_locality = LocalityRateStub(
        nonresident_rate_pct=Decimal("1.0"), flat_amount=Decimal("52"),
        lst_exemption_threshold=Decimal("12000"), locality_type="PSD_EIT_LST",
    )
    result = calc("US", 800, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("8.00"), abs=Decimal("0.01"))


def test_us_pa_lst_applies_at_threshold():
    """Exactly at the $12,000 threshold — LST applies (>=, not >):
    EIT = 12000*1%/12 = $10.00/mo, LST = 52/12 = $4.33/mo, total $14.33/mo."""
    work_locality = LocalityRateStub(
        nonresident_rate_pct=Decimal("1.0"), flat_amount=Decimal("52"),
        lst_exemption_threshold=Decimal("12000"), locality_type="PSD_EIT_LST",
    )
    result = calc("US", 1000, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("14.33"), abs=Decimal("0.01"))


def test_us_pa_lst_stacks_with_higher_of_override():
    """LST must still apply even when the "higher of resident vs. work"
    EIT override fires — the two mechanisms are independent. Resident
    rate (3.0%) beats work rate (1.0%): EIT = 60000*3%/12 = $150.00/mo,
    plus LST = $4.33/mo, total $154.33/mo."""
    work_locality = LocalityRateStub(
        nonresident_rate_pct=Decimal("1.0"), flat_amount=Decimal("52"),
        lst_exemption_threshold=Decimal("12000"), locality_type="PSD_EIT_LST",
    )
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("3.0"), locality_type="PSD_EIT_LST")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("154.33"), abs=Decimal("0.01"))


def test_us_pa_lst_no_threshold_configured_means_no_exemption():
    """lst_exemption_threshold left unset (None) — LST applies at every
    income level, never a guessed default. $1,200/yr: EIT = 1200*1%/12 =
    $1.00/mo, LST = 52/12 = $4.33/mo, total $5.33/mo even though this
    income would be exempt if a $12,000 threshold WERE configured."""
    work_locality = LocalityRateStub(
        nonresident_rate_pct=Decimal("1.0"), flat_amount=Decimal("52"), locality_type="PSD_EIT_LST",
    )
    result = calc("US", 100, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("5.33"), abs=Decimal("0.01"))


def test_us_ordinary_municipal_flat_amount_unaffected_by_lst_fix():
    """Regression guard: an ordinary MUNICIPAL-type flat_amount row
    (Detroit/Kansas City-style, applied directly per payslip, NOT
    divided by periods_per_year) must behave exactly as before — the
    PSD_EIT_LST carve-out must not touch this path at all."""
    locality = LocalityRateStub(flat_amount=Decimal("100"), locality_type="MUNICIPAL")
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=locality)
    assert result.local_tax == pytest.approx(Decimal("100.00"), abs=Decimal("0.01"))


# ── Ohio municipal credit-for-tax-paid-elsewhere (Production-Readiness
# Plan follow-up, 2026-09-16) — reuses the same "higher of" mechanism as
# PA's PSD_EIT_LST under a distinct locality_type, OH_MUNI_CREDIT, since
# Ohio's real "100% credit up to my own rate" rule nets out to the exact
# same total (see the engine's own comment for the worked-out equivalence).

def test_us_oh_credit_uses_higher_of_work_and_residence_rate():
    """Lives in Columbus (2.5%), works in Cincinnati (1.8%) — $60,000/yr.
    Real-world: pays 1.8% to Cincinnati + 0.7% to Columbus = 2.5% total.
    This engine's single local_tax figure is the TOTAL only: 60000*2.5%/12
    = $125.00/mo, matching max(1.8%, 2.5%)."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("1.8"), locality_type="OH_MUNI_CREDIT")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("2.5"), locality_type="OH_MUNI_CREDIT")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("125.00"), abs=Decimal("0.01"))


def test_us_oh_credit_reversed_work_rate_higher():
    """Lives in Cincinnati (1.8%), works in Columbus (2.5%) — work rate
    wins (already fully covers, and exceeds, the residence credit):
    60000*2.5%/12 = $125.00/mo."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("2.5"), locality_type="OH_MUNI_CREDIT")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("1.8"), locality_type="OH_MUNI_CREDIT")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("125.00"), abs=Decimal("0.01"))


def test_us_oh_credit_same_city_unaffected():
    """The common case — lives and works in the same OH city, no separate
    residence locality configured — must fall through to the plain
    single-row lookup, completely unaffected by the credit mechanism:
    60000*2.5%/12 = $125.00/mo, using the work row alone."""
    work_locality = LocalityRateStub(
        resident_rate_pct=Decimal("2.5"), nonresident_rate_pct=Decimal("2.5"), locality_type="OH_MUNI_CREDIT",
    )
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=work_locality)
    assert result.local_tax == pytest.approx(Decimal("125.00"), abs=Decimal("0.01"))


def test_us_oh_and_pa_locality_types_never_combine():
    """A work locality tagged OH_MUNI_CREDIT and a residence locality
    tagged PSD_EIT_LST must NOT trigger the "higher of" mechanism — the
    two conventions are gated to only combine with their own kind. Falls
    through to the plain lookup on the work row alone: 60000*1.0%/12 =
    $50.00/mo, NOT the much larger PA residence rate."""
    work_locality = LocalityRateStub(nonresident_rate_pct=Decimal("1.0"), locality_type="OH_MUNI_CREDIT")
    home_locality = LocalityRateStub(resident_rate_pct=Decimal("9.9"), locality_type="PSD_EIT_LST")
    result = calc(
        "US", 5000, US_RATES, US_SLABS,
        locality_rate=work_locality, residence_locality_rate=home_locality,
    )
    assert result.local_tax == pytest.approx(Decimal("50.00"), abs=Decimal("0.01"))


def test_us_zero_income():
    result = calc("US", 0, US_RATES, US_SLABS)
    assert result.net_pay == 0


def test_us_federal_state_local_split_sums_to_tds():
    """New fields (Phase 2 of the US blueprint): federal/state/local tax are
    broken out separately for display, but tds must remain their sum — no
    existing caller that reads tds as one combined number should see a
    different total than before this split existed."""
    result = calc("US", 8000, US_RATES, US_SLABS)
    assert result.local_tax == Decimal("0")  # not yet wired — see engine/countries/us.py
    assert result.tds == pytest.approx(
        result.federal_income_tax + result.state_income_tax + result.local_tax, abs=Decimal("0.01")
    )


def test_us_filing_status_no_tagged_slabs_is_a_no_op():
    """No slab in the table carries a filing_status at all — passing
    w4_filing_status must produce IDENTICAL federal tax to not passing one.
    This is the core backward-compatibility guarantee: every existing
    country's slabs (and today's US slabs) are untagged, so this parameter
    must never change their result."""
    without = calc("US", 10000, US_RATES, US_SLABS)
    with_mfj = calc("US", 10000, US_RATES, US_SLABS, w4_filing_status="MFJ")
    assert with_mfj.federal_income_tax == without.federal_income_tax


def test_us_filing_status_selects_matching_bracket_table():
    """Once Super Admin configures separate Single- and MFJ-tagged bracket
    tables, an employee's own w4_filing_status must select the matching
    one — not the other, and not a blend of both."""
    tagged_slabs = [
        Slab(Decimal("0"), None, Decimal("10"), filing_status="SINGLE"),
        Slab(Decimal("0"), None, Decimal("22"), filing_status="MFJ"),
    ]
    single_result = calc("US", 10000, US_RATES, tagged_slabs, w4_filing_status="SINGLE")
    mfj_result = calc("US", 10000, US_RATES, tagged_slabs, w4_filing_status="MFJ")
    assert single_result.federal_income_tax < mfj_result.federal_income_tax
    # Flat-rate tables (0-and-above at 10% vs 22%) on identical taxable
    # income: the MFJ table's tax should be exactly 22/10 = 2.2x the Single
    # table's, up to rounding.
    assert mfj_result.federal_income_tax == pytest.approx(single_result.federal_income_tax * Decimal("2.2"), abs=Decimal("0.02"))


def test_us_w4_step2_checkbox_false_is_a_no_op():
    """w4_step2_checkbox unset/False (every employee before this field
    existed) must produce IDENTICAL federal tax to omitting it entirely —
    even when a "_STEP2"-tagged slab exists in the table (it must simply
    never be selected)."""
    slabs = [
        Slab(Decimal("0"), None, Decimal("10"), filing_status="SINGLE"),
        Slab(Decimal("0"), None, Decimal("22"), filing_status="SINGLE_STEP2"),
    ]
    without_field = calc("US", 10000, US_RATES, slabs, w4_filing_status="SINGLE")
    with_false = calc("US", 10000, US_RATES, slabs, w4_filing_status="SINGLE", w4_step2_checkbox=False)
    assert with_false.federal_income_tax == without_field.federal_income_tax


def test_us_w4_step2_checkbox_true_selects_the_step2_table():
    """A genuinely different bracket table (higher rate here for clarity)
    is selected when the checkbox is True — proving this isn't just a flag
    that gets ignored, it changes which slab set is actually used."""
    slabs = [
        Slab(Decimal("0"), None, Decimal("10"), filing_status="SINGLE"),
        Slab(Decimal("0"), None, Decimal("22"), filing_status="SINGLE_STEP2"),
    ]
    unchecked = calc("US", 10000, US_RATES, slabs, w4_filing_status="SINGLE", w4_step2_checkbox=False)
    checked = calc("US", 10000, US_RATES, slabs, w4_filing_status="SINGLE", w4_step2_checkbox=True)
    assert checked.federal_income_tax == pytest.approx(unchecked.federal_income_tax * Decimal("2.2"), abs=Decimal("0.02"))


def test_us_w4_step2_checkbox_true_with_no_filing_status_is_ignored():
    """An employee with the Step 2 box checked but NO filing status on
    file has no "<status>_STEP2" tag to build (there's no status to
    suffix) — the checkbox is silently ignored, same permissive
    convention every other missing-election field in this engine uses,
    rather than raising or guessing a filing status."""
    slabs = [
        Slab(Decimal("0"), None, Decimal("10"), filing_status="SINGLE"),
        Slab(Decimal("0"), None, Decimal("22"), filing_status="SINGLE_STEP2"),
    ]
    no_status_unchecked = calc("US", 10000, US_RATES, slabs, w4_step2_checkbox=False)
    no_status_checked = calc("US", 10000, US_RATES, slabs, w4_step2_checkbox=True)
    assert no_status_checked.federal_income_tax == no_status_unchecked.federal_income_tax


def test_us_futa_full_rate_when_no_sui_profile_configured():
    """No EmployerTaxProfile at all (every org today) — FUTA must compute
    at the full 6.0% statutory rate, exactly as before SUI/credit wiring
    existed. This is the core regression guard for this feature."""
    result = calc("US", 5000, US_RATES, US_SLABS)  # $60k/yr, well above the $7,000 FUTA wage base
    assert result.employer_sui == Decimal("0")
    # Full 6.0% of the $7,000 wage base, annualized then monthly.
    assert result.employer_futa == pytest.approx(Decimal("35.00"), abs=Decimal("0.01"))


def test_us_sui_computed_and_futa_credit_applied_when_profile_exists():
    """Once a real EmployerTaxProfile exists for this employer/state, SUI
    is computed from it directly, and FUTA drops to the standard
    post-credit ~0.6% effective rate — never inferred, only when Super
    Admin has actually configured the profile."""
    profiles = {"SUI": EmployerTaxProfileStub(taxable_wage_base=Decimal("7000"), employer_rate_pct=Decimal("3.4"))}
    result = calc("US", 5000, US_RATES, US_SLABS, employer_tax_profiles=profiles)
    # SUI: 3.4% of $7,000 / 12
    assert result.employer_sui == pytest.approx(Decimal("19.83"), abs=Decimal("0.01"))
    # FUTA: (6.0% - 5.4%) = 0.6% of $7,000 / 12
    assert result.employer_futa == pytest.approx(Decimal("3.50"), abs=Decimal("0.01"))


def test_us_futa_credit_reduction_configurable_via_rate_map():
    """A Super-Admin-configured futa_credit_red_pct (state-scoped) must
    reduce the effective credit — simulating a credit-reduction state —
    without any hardcoded list of which states those are."""
    profiles = {"SUI": EmployerTaxProfileStub()}
    rates = dict(US_RATES, futa_credit_red_pct=Rate(flat_amount=Decimal("0.6")))
    reduced = calc("US", 5000, rates, US_SLABS, employer_tax_profiles=profiles)
    normal = calc("US", 5000, US_RATES, US_SLABS, employer_tax_profiles=profiles)
    assert reduced.employer_futa > normal.employer_futa
    # Effective rate becomes 6.0 - 5.4 + 0.6 = 1.2% instead of 0.6%.
    assert reduced.employer_futa == pytest.approx(normal.employer_futa * 2, abs=Decimal("0.01"))


def test_us_reciprocity_off_uses_work_state_slabs():
    """No reciprocity flagged (every employee today) — state income tax
    must come from work-state slabs, exactly as before reciprocity
    existed. Core regression guard. Both states added to
    _US_STATE_TAX_ENABLED_STATES (dormant/empty by default) — see that
    switch's own comment in shared.py."""
    work_slabs = [Slab(Decimal("0"), None, Decimal("5"), jurisdiction_state="WORK")]
    resident_slabs = [Slab(Decimal("0"), None, Decimal("3"), jurisdiction_state="RESIDENT")]
    shared._US_STATE_TAX_ENABLED_STATES.update({"WORK", "RESIDENT"})
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=work_slabs, resident_state_slabs=resident_slabs)
    # 5% work-state table, not the 3% resident one.
    assert result.state_income_tax == pytest.approx(Decimal("500.00"), abs=Decimal("0.01"))


def test_us_reciprocity_on_uses_resident_state_slabs_instead():
    """Once reciprocity is flagged as suppressing work-state withholding,
    the RESIDENT state's slabs must be taxed instead — not the work
    state's, and not both."""
    work_slabs = [Slab(Decimal("0"), None, Decimal("5"), jurisdiction_state="WORK")]
    resident_slabs = [Slab(Decimal("0"), None, Decimal("3"), jurisdiction_state="RESIDENT")]
    shared._US_STATE_TAX_ENABLED_STATES.update({"WORK", "RESIDENT"})
    result = calc(
        "US", 10000, US_RATES, US_SLABS, state_slabs=work_slabs, resident_state_slabs=resident_slabs,
        reciprocity_suppresses_work_state=True,
    )
    # 3% resident-state table, not the 5% work-state one.
    assert result.state_income_tax == pytest.approx(Decimal("300.00"), abs=Decimal("0.01"))


def test_us_state_tax_ignored_for_a_state_not_yet_enabled():
    """A state's TaxSlab rows being configured is not enough on its own —
    only states in _US_STATE_TAX_ENABLED_STATES compute real state income
    tax; every other state stays silently at 0, same as before any state
    had real data at all."""
    slabs = [Slab(Decimal("0"), None, Decimal("5"), jurisdiction_state="NOT_ENABLED")]
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=slabs)
    assert result.state_income_tax == Decimal("0.00")


# ── US: state-level standard deduction (Colorado/Kentucky, ZP-TAX-US-2026-001) ──

def test_us_kentucky_standard_deduction_matches_document_worked_example():
    """ZP-TAX-US-2026-001 §13's US-KY-001 golden test: $3,270/month gross,
    Kentucky's flat 3.5% rate after a $3,360 standard deduction, expected
    monthly withholding $104.65. ($39,240 annual - $3,360 = $35,880
    taxable; 3.5% = $1,255.80/yr = $104.65/mo.)"""
    ky_slabs = [Slab(Decimal("0"), None, Decimal("3.5"), jurisdiction_state="KY")]
    ky_rate_map = {"state_standard_deduction": Rate(flat_amount=Decimal("3360"))}
    shared._US_STATE_TAX_ENABLED_STATES.add("KY")
    result = calc("US", Decimal("3270"), US_RATES, US_SLABS, state_slabs=ky_slabs, state_rate_map=ky_rate_map)
    assert result.state_income_tax == pytest.approx(Decimal("104.65"), abs=Decimal("0.01"))


def test_us_state_standard_deduction_is_filing_status_aware():
    """Colorado's allowance differs by filing status ($11,000 MFJ vs
    $5,500 otherwise) — ctx.state_rate_map is assumed pre-resolved to the
    employee's own filing status (get_state_scoped_config's job in
    service.py), so a single resolve_jurisdiction_parameter lookup here
    already reflects it; this test simulates that pre-resolution directly."""
    co_slabs = [Slab(Decimal("0"), None, Decimal("4.40"), jurisdiction_state="CO")]
    shared._US_STATE_TAX_ENABLED_STATES.add("CO")
    mfj_rate_map = {"state_standard_deduction": Rate(flat_amount=Decimal("11000"))}
    other_rate_map = {"state_standard_deduction": Rate(flat_amount=Decimal("5500"))}
    mfj_result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=co_slabs, state_rate_map=mfj_rate_map, w4_filing_status="MFJ")
    other_result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=co_slabs, state_rate_map=other_rate_map, w4_filing_status="SINGLE")
    # MFJ's larger allowance leaves less taxable, so less state tax.
    assert mfj_result.state_income_tax < other_result.state_income_tax
    # $120,000 annual - $11,000 = $109,000 * 4.4% / 12 = $399.67
    assert mfj_result.state_income_tax == pytest.approx(Decimal("399.67"), abs=Decimal("0.01"))
    # $120,000 annual - $5,500 = $114,500 * 4.4% / 12 = $419.83
    assert other_result.state_income_tax == pytest.approx(Decimal("419.83"), abs=Decimal("0.01"))


def test_us_state_standard_deduction_defaults_to_zero_when_unconfigured():
    """A state with real TaxSlab rows but no configured
    state_standard_deduction row taxes the full gross — a capability
    addition, not a change in default behavior for any state that hasn't
    configured this yet (same convention as the federal standard_deduction
    parameter)."""
    slabs = [Slab(Decimal("0"), None, Decimal("5"), jurisdiction_state="NJ")]
    shared._US_STATE_TAX_ENABLED_STATES.add("NJ")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=slabs)
    # $120,000 * 5% / 12 = $500.00 — no deduction applied.
    assert result.state_income_tax == pytest.approx(Decimal("500.00"), abs=Decimal("0.01"))


# ── US: state-level statutory payroll programs beyond SDI (ZP-TAX-US-2026-001 §5) ──

def test_us_state_program_ignored_when_state_not_enabled():
    """A configured program row is not enough on its own — only states in
    _US_STATE_PROGRAM_ENABLED_STATES compute it, same additive-per-state
    convention as _US_STATE_TAX_ENABLED_STATES. Uses a state deliberately
    never in the default set (unlike CT/DC/NY/RI/WA/NJ/CA, all enabled by
    default as of the ZP-TAX-US-2026-001 build-out)."""
    rate_map = dict(US_RATES, paid_leave=Rate(employee_rate_pct=Decimal("0.50"), jurisdiction_state="NOT_ENABLED"))
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    assert result.state_program_deductions == Decimal("0.00")


def test_us_state_program_uncapped_flat_rate():
    """Connecticut Paid Leave: 0.50% employee, no cap given here (wage_cap
    omitted) — $120,000/yr * 0.50% / 12 = $50.00/mo."""
    rate_map = dict(US_RATES, paid_leave=Rate(employee_rate_pct=Decimal("0.50"), jurisdiction_state="CT"))
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CT")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    assert result.state_program_deductions == pytest.approx(Decimal("50.00"), abs=Decimal("0.01"))


def test_us_state_program_employer_only_program():
    """DC Universal Paid Leave: 0.75% EMPLOYER only — employee side must
    stay 0, employer side gets the contribution."""
    rate_map = dict(US_RATES, paid_leave=Rate(employer_rate_pct=Decimal("0.75"), jurisdiction_state="DC"))
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("DC")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    assert result.state_program_deductions == Decimal("0.00")
    # $120,000/yr * 0.75% / 12 = $75.00/mo.
    assert result.employer_state_program_contributions == pytest.approx(Decimal("75.00"), abs=Decimal("0.01"))


def test_us_state_program_wage_cap_limits_taxable_amount():
    """RI TDI: 1.10% capped at a $100,000 annual wage base — an employee
    grossing $120,000/yr only pays on the first $100,000."""
    rate_map = dict(
        US_RATES,
        tdi=Rate(employee_rate_pct=Decimal("1.10"), jurisdiction_state="RI"),
        tdi_wage_cap=Rate(flat_amount=Decimal("100000")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("RI")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    # $100,000 (capped) * 1.10% / 12 = $91.67/mo.
    assert result.state_program_deductions == pytest.approx(Decimal("91.67"), abs=Decimal("0.01"))


def test_us_state_program_annual_max_caps_the_dollar_amount():
    """RI TDI also has its own $1,100 annual dollar maximum — a high
    enough gross must be capped at $1,100/yr = $91.67/mo, not just the
    wage-base-capped raw percentage."""
    rate_map = dict(
        US_RATES,
        tdi=Rate(employee_rate_pct=Decimal("1.10"), jurisdiction_state="RI"),
        tdi_wage_cap=Rate(flat_amount=Decimal("100000")),
        tdi_annual_max=Rate(flat_amount=Decimal("1000")),  # deliberately below the wage-cap-derived $1,100
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("RI")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    assert result.state_program_deductions == pytest.approx(Decimal("83.33"), abs=Decimal("0.01"))


def test_us_state_program_multiple_programs_sum_together():
    """New Jersey's 4-program family: worker_ui + worker_di +
    workforce_dev + fli must all sum into one state_program_deductions
    total, each independently correct."""
    rate_map = dict(
        US_RATES,
        worker_ui=Rate(employee_rate_pct=Decimal("0.3825"), jurisdiction_state="NJ"),
        worker_di=Rate(employee_rate_pct=Decimal("0.19"), jurisdiction_state="NJ"),
        workforce_dev=Rate(employee_rate_pct=Decimal("0.0425"), jurisdiction_state="NJ"),
        fli=Rate(employee_rate_pct=Decimal("0.23"), jurisdiction_state="NJ"),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("NJ")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    # (0.3825 + 0.19 + 0.0425 + 0.23)% = 0.845% of $120,000/yr / 12 = $84.50/mo.
    assert result.state_program_deductions == pytest.approx(Decimal("84.50"), abs=Decimal("0.01"))


def test_us_state_program_sdi_key_excluded_from_generic_loop():
    """"sdi" is deliberately excluded from the generic loop — it has its
    own dedicated field/state_rate_map key (state_disability_insurance)
    so it must never be double-counted into state_program_deductions too,
    even once its state is in _US_STATE_PROGRAM_ENABLED_STATES."""
    rate_map = dict(US_RATES, sdi=Rate(employee_rate_pct=Decimal("1.30"), jurisdiction_state="CA"))
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CA")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    assert result.state_disability_insurance == pytest.approx(Decimal("130.00"), abs=Decimal("0.01"))
    assert result.state_program_deductions == Decimal("0.00")


def test_us_state_program_headcount_gate_employer_share_below_threshold():
    """Colorado FAMLI: employee's 0.44% always applies; employer's 0.44%
    only applies once EmployerTaxProfile.covered_employee_count >= 10. No
    profile configured at all -> employer share stays 0, never guessed."""
    rate_map = dict(
        US_RATES,
        famli=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="CO"),
        famli_employer_headcount_min=Rate(flat_amount=Decimal("10")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CO")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    # $120,000/yr * 0.44% / 12 = $44.00/mo (employee, unconditional).
    assert result.state_program_deductions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == Decimal("0.00")


def test_us_state_program_headcount_gate_employer_share_at_or_above_threshold():
    """Same Colorado FAMLI setup, but the employer has a real profile with
    covered_employee_count >= 10 — the employer's own 0.44% now applies."""
    rate_map = dict(
        US_RATES,
        famli=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="CO"),
        famli_employer_headcount_min=Rate(flat_amount=Decimal("10")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CO")
    profiles = {"FAMLI": EmployerTaxProfileStub(covered_employee_count=15)}
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    assert result.state_program_deductions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))


def test_us_state_program_headcount_gate_below_threshold_with_a_profile():
    """A configured profile that's genuinely below the threshold (e.g. 8
    employees) must still withhold the employer share — the gate compares
    the real number, not just "a profile exists"."""
    rate_map = dict(
        US_RATES,
        famli=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="CO"),
        famli_employer_headcount_min=Rate(flat_amount=Decimal("10")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CO")
    profiles = {"FAMLI": EmployerTaxProfileStub(covered_employee_count=8)}
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    assert result.employer_state_program_contributions == Decimal("0.00")


def test_us_de_paid_leave_two_tiers_share_one_headcount_fact_via_alias():
    """Delaware's parental-only tier (10-24 employees) and full-coverage
    tier (25+) are two separate rows/rates but must read the SAME real
    headcount fact, filed under "PAID_LEAVE" (not
    "PAID_LEAVE_PARENTAL") — the parental row's own alias in us.py handles
    this. At 15 employees: only the parental tier (0.32%) should apply,
    not the full tier (0.80%)."""
    rate_map = dict(
        US_RATES,
        paid_leave=Rate(employer_rate_pct=Decimal("0.80"), jurisdiction_state="DE"),
        paid_leave_employer_headcount_min=Rate(flat_amount=Decimal("25")),
        paid_leave_parental=Rate(employer_rate_pct=Decimal("0.32"), jurisdiction_state="DE"),
        paid_leave_parental_employer_headcount_min=Rate(flat_amount=Decimal("10")),
        paid_leave_parental_employer_headcount_max=Rate(flat_amount=Decimal("25")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("DE")
    profiles = {"PAID_LEAVE": EmployerTaxProfileStub(covered_employee_count=15)}
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    # Only the parental tier fires: $120,000/yr * 0.32% / 12 = $32.00/mo.
    assert result.employer_state_program_contributions == pytest.approx(Decimal("32.00"), abs=Decimal("0.01"))


def test_us_de_paid_leave_full_tier_at_25_plus():
    """At 25+ employees, the full-coverage tier applies instead — and the
    parental tier's own max=25 (exclusive) correctly stops it from ALSO
    firing and double-charging the employer."""
    rate_map = dict(
        US_RATES,
        paid_leave=Rate(employer_rate_pct=Decimal("0.80"), jurisdiction_state="DE"),
        paid_leave_employer_headcount_min=Rate(flat_amount=Decimal("25")),
        paid_leave_parental=Rate(employer_rate_pct=Decimal("0.32"), jurisdiction_state="DE"),
        paid_leave_parental_employer_headcount_min=Rate(flat_amount=Decimal("10")),
        paid_leave_parental_employer_headcount_max=Rate(flat_amount=Decimal("25")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("DE")
    profiles = {"PAID_LEAVE": EmployerTaxProfileStub(covered_employee_count=30)}
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    # Only the full tier fires: $120,000/yr * 0.80% / 12 = $80.00/mo.
    assert result.employer_state_program_contributions == pytest.approx(Decimal("80.00"), abs=Decimal("0.01"))


def test_us_flat_rate_states_tax_full_gross_no_standard_deduction():
    """The five new flat-rate states (ZP-TAX-US-2026-001 §4 Matrix — AZ 2.0%,
    IL 4.95%, MA 5.0%, MI 4.25%, PA 3.07%) have no state standard deduction
    (the document says None for every filing status), so the full annual gross
    is taxed at the flat rate: $120,000/yr * 3.07% / 12 = $307.00/mo."""
    pa_slabs = [Slab(Decimal("0"), None, Decimal("3.07"), jurisdiction_state="PA")]
    shared._US_STATE_TAX_ENABLED_STATES.add("PA")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=pa_slabs)
    assert result.state_income_tax == pytest.approx(Decimal("307.00"), abs=Decimal("0.01"))


def test_us_flat_rate_state_illinois_4_95():
    """Illinois flat 4.95%: $120,000/yr * 4.95% / 12 = $495.00/mo."""
    il_slabs = [Slab(Decimal("0"), None, Decimal("4.95"), jurisdiction_state="IL")]
    shared._US_STATE_TAX_ENABLED_STATES.add("IL")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=il_slabs)
    assert result.state_income_tax == pytest.approx(Decimal("495.00"), abs=Decimal("0.01"))


def test_us_flat_rate_state_michigan_4_25():
    """Michigan flat 4.25%: $120,000/yr * 4.25% / 12 = $425.00/mo."""
    mi_slabs = [Slab(Decimal("0"), None, Decimal("4.25"), jurisdiction_state="MI")]
    shared._US_STATE_TAX_ENABLED_STATES.add("MI")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=mi_slabs)
    assert result.state_income_tax == pytest.approx(Decimal("425.00"), abs=Decimal("0.01"))


def test_us_flat_rate_state_massachusetts_5_0():
    """Massachusetts flat 5.0%: $120,000/yr * 5.0% / 12 = $500.00/mo."""
    ma_slabs = [Slab(Decimal("0"), None, Decimal("5.00"), jurisdiction_state="MA")]
    shared._US_STATE_TAX_ENABLED_STATES.add("MA")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=ma_slabs)
    assert result.state_income_tax == pytest.approx(Decimal("500.00"), abs=Decimal("0.01"))


def test_us_provisional_states_remain_dormant_despite_seeded_taxslab_rows():
    """ID/MS/NC/UT (gap-closure Level 2, 2026-09-12) have real, Active
    TaxSlab rows seeded in the live DB — but their numbers came from an
    unverified secondary tracking sheet, not a confirmed primary source,
    so they must NEVER compute real tax until a human explicitly adds
    them to _US_STATE_TAX_ENABLED_STATES. This proves the engine ignores
    a real, well-formed FLAT_RATE slab for any state not in that set —
    the same dormancy guarantee every other unconfigured state already
    relies on. (GA started in this same provisional batch but was
    promoted to confirmed/enabled later the same session — see
    _US_STATE_TAX_ENABLED_STATES' own comment — so it's no longer a
    dormancy example; ID is used here instead.)"""
    id_slabs = [Slab(Decimal("0"), None, Decimal("5.30"), rule_type="FLAT_RATE", jurisdiction_state="ID")]
    assert "ID" not in shared._US_STATE_TAX_ENABLED_STATES
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=id_slabs)
    assert result.state_income_tax == Decimal("0.00")


def test_us_ct_withholding_code_a_matches_documented_worked_example():
    """The exact worked example this state's own source batch gave:
    Withholding Code A, annualized salary $60,000 -> Table A exemption
    $0 (above $35,000 phase-out ceiling) -> Table B base tax $2,550
    ($2,000 + 5.5% x $10,000) -> Table C add-back $100 (>$57,750-$60,250
    band) -> Table D recapture $0 (<=$105,000) -> subtotal $2,650 ->
    Table E credit decimal 0.00 (>$52,500) -> final $2,650.00/year."""
    was_enabled = "CT" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("CT")
    try:
        result = calc("US", Decimal("5000"), US_RATES, US_SLABS, work_state="CT", ct_withholding_code="A")
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("CT")
    assert result.state_income_tax == pytest.approx(Decimal("220.83"), abs=Decimal("0.01"))  # 2650.00 / 12


def test_us_ct_withholding_code_none_on_file_is_a_no_op():
    """An employee with work_state="CT" but no ct_withholding_code on
    file resolves to $0 CT withholding — never a guessed code, same
    convention as every other missing-election field in this engine."""
    was_enabled = "CT" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("CT")
    try:
        result = calc("US", Decimal("5000"), US_RATES, US_SLABS, work_state="CT", ct_withholding_code=None)
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("CT")
    assert result.state_income_tax == Decimal("0.00")


def test_us_ct_withholding_code_d_has_zero_exemption_and_zero_credit():
    """Code D: $0 exemption at every income level, $0.00 credit at every
    income level (per the source's own footnote) — full Table B tax
    applies with no reduction at all, at any income."""
    was_enabled = "CT" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("CT")
    try:
        result = calc("US", Decimal("2000"), US_RATES, US_SLABS, work_state="CT", ct_withholding_code="D")
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("CT")
    # Annual salary $24,000: Table B (same as A/D/F) = $200 + 4.5% x
    # ($24,000-$10,000) = $200 + $630 = $830/yr = $69.17/mo, no
    # exemption/credit reduction at all.
    assert result.state_income_tax == pytest.approx(Decimal("69.17"), abs=Decimal("0.01"))


def test_us_ct_withholding_code_a_low_income_gets_75_pct_credit_reduction():
    """A low-income Code A employee (annualized salary $14,000, under
    the $24,000 exemption phase-out start) gets a $12,000 exemption
    (Table A) leaving $2,000 taxable, taxed at Table B's first 2.00%
    band ($40.00), no add-back/recapture (both $0 below their
    thresholds), then reduced by Table E's 0.75 credit — $14,000 falls
    directly in Table E's own first real band ($12,000-$15,000: 0.75):
    $40.00 x (1 - 0.75) = $10.00/year. Proves the credit's large
    magnitude is genuinely applied, not accidentally skipped."""
    was_enabled = "CT" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("CT")
    try:
        result = calc("US", Decimal("14000") / 12, US_RATES, US_SLABS, work_state="CT", ct_withholding_code="A")
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("CT")
    assert result.state_income_tax == pytest.approx(Decimal("0.83"), abs=Decimal("0.01"))  # 10.00 / 12


def test_us_wi_single_worked_example_matches_source():
    """Wisconsin's own worked example: Single, $18,200/yr. Deduction
    phases out linearly from $6,702 starting at $17,780 (slope 0.12):
    $6,702 - 0.12 x ($18,200-$17,780) = $6,651.60. Taxable = $18,200 -
    $6,651.60 = $11,548.40, entirely inside the first bracket (0-$12,760
    @ 3.54%): $11,548.40 x 3.54% = $408.81/yr = $34.07/mo."""
    was_enabled = "WI" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("WI")
    try:
        result = calc("US", Decimal("18200") / 12, US_RATES, US_SLABS, work_state="WI", w4_filing_status="SINGLE")
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("WI")
    assert result.state_income_tax == pytest.approx(Decimal("34.07"), abs=Decimal("0.01"))


def test_us_wi_married_worked_example_matches_source():
    """Wisconsin's own worked example: Married, biweekly $1,000 ->
    annualized $26,000/yr. Deduction phases out linearly from $9,461
    starting at $25,727 (slope 0.20): $9,461 - 0.20 x ($26,000-$25,727)
    = $9,406.40. Taxable = $26,000 - $9,406.40 = $16,593.60, inside the
    second bracket ($12,760-$25,520 @ 4.65%, base $451.70): $451.70 +
    4.65% x ($16,593.60-$12,760) = $629.96/yr = $52.50/mo."""
    was_enabled = "WI" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("WI")
    try:
        result = calc("US", Decimal("26000") / 12, US_RATES, US_SLABS, work_state="WI", w4_filing_status="MFJ")
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("WI")
    assert result.state_income_tax == pytest.approx(Decimal("52.50"), abs=Decimal("0.01"))


def test_us_wi_no_filing_status_on_file_is_a_no_op():
    """An employee with work_state="WI" but no w4_filing_status on file
    resolves to $0 WI withholding — never a guessed filing status, same
    convention as CT's ct_withholding_code and every other missing-
    election field in this engine."""
    was_enabled = "WI" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("WI")
    try:
        result = calc("US", Decimal("5000"), US_RATES, US_SLABS, work_state="WI", w4_filing_status=None)
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("WI")
    assert result.state_income_tax == Decimal("0.00")


def test_us_wi_scalar_parameters_are_db_overridable():
    """DB-editable (gap-closure Plan Phase 3, 2026-09-14): a Super-Admin-
    configured "wi_single_ded_max" ContributionRate row must override
    the literal 2026 W-166 figure — same governed-like-everything-else
    contract as every other US parameter. Zeroing out the deduction
    entirely (vs. the $6,651.60 default at this income) must raise the
    result versus the unconfigured baseline."""
    was_enabled = "WI" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("WI")
    try:
        baseline = calc("US", Decimal("18200") / 12, US_RATES, US_SLABS, work_state="WI", w4_filing_status="SINGLE")
        overridden = calc(
            "US", Decimal("18200") / 12, US_RATES, US_SLABS, work_state="WI", w4_filing_status="SINGLE",
            state_rate_map={"wi_single_ded_max": Rate("wi_single_ded_max", flat_amount=Decimal("0"))},
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("WI")
    assert overridden.state_income_tax > baseline.state_income_tax


# ── Oregon (Production-Readiness Plan Phase 4, 2026-09-15) ──────────────
# Oregon's formula needs a controlled "federal tax withheld" input the
# full calc() engine can't cleanly supply (it computes federal tax itself
# from real brackets) — tested directly against _calculate_or_annual_tax,
# using Oregon's OWN published worked example verbatim (Pub. 150-206-436,
# page 5, Example 1).

def test_us_or_single_worked_example_matches_source():
    """Oregon's own Example 1: Single, $25,000/yr wage, 0 allowances,
    federal withholding $1,000. BASE = $25,000 - $1,000 - $2,910 =
    $21,090 (the source's own prose says $21,165, a typo it doesn't
    propagate into the actual worked steps — see this module's own
    params docstring). WH = $941 + [($21,090-$11,400) x 0.0875] =
    $941 + $848 = $1,789."""
    tax = _us._calculate_or_annual_tax(Decimal("25000"), Decimal("1000"), "SINGLE")
    assert tax == pytest.approx(Decimal("1789"), abs=Decimal("0.5"))


def test_us_or_federal_subtraction_is_capped_and_phased_out():
    """A Single employee with wages just over $145,000 gets ZERO federal-
    tax subtraction (phase-out table's last tier) — even a huge federal
    withholding figure must not reduce BASE at all above that point."""
    tax_at_threshold = _us._calculate_or_annual_tax(Decimal("150000"), Decimal("30000"), "SINGLE")
    tax_with_no_fed_tax = _us._calculate_or_annual_tax(Decimal("150000"), Decimal("0"), "SINGLE")
    assert tax_at_threshold == tax_with_no_fed_tax


def test_us_or_married_uses_married_standard_deduction_and_brackets():
    """A Married employee's standard deduction ($5,820) and bracket set
    differ from Single's — same wages/federal-tax inputs must produce a
    different (lower) tax than the Single calculation above."""
    single_tax = _us._calculate_or_annual_tax(Decimal("25000"), Decimal("1000"), "SINGLE")
    married_tax = _us._calculate_or_annual_tax(Decimal("25000"), Decimal("1000"), "MFJ")
    assert married_tax < single_tax


def test_us_or_dispatches_through_full_engine_when_enabled():
    """End-to-end: work_state="OR" with a real filing status on file must
    actually reach the Oregon-specific path (nonzero withholding for a
    real wage), not silently fall through to $0."""
    result = calc("US", Decimal("25000") / 12, US_RATES, US_SLABS, work_state="OR", w4_filing_status="SINGLE")
    assert result.state_income_tax > Decimal("0")


def test_us_or_no_filing_status_on_file_is_a_no_op():
    result = calc("US", Decimal("5000"), US_RATES, US_SLABS, work_state="OR", w4_filing_status=None)
    assert result.state_income_tax == Decimal("0.00")


# ── Maine (Production-Readiness Plan Phase 4, 2026-09-15) ───────────────
# Maine's brackets are real, DB-editable TaxSlab rows (unlike Oregon) —
# only the standard-deduction PHASE-OUT is bespoke. Tested directly
# against _me_standard_deduction_for_status using Maine's own published
# thresholds, plus one full-engine test confirming the phased-out figure
# (not the flat $15,300/$30,600 general figure) actually reaches the
# bracket calculation.

def test_us_me_standard_deduction_full_below_ceiling():
    assert _us._me_standard_deduction_for_status(Decimal("50000"), "SINGLE") == Decimal("12450.00")
    assert _us._me_standard_deduction_for_status(Decimal("150000"), "MFJ") == Decimal("27750.00")


def test_us_me_standard_deduction_zero_above_floor():
    assert _us._me_standard_deduction_for_status(Decimal("200000"), "SINGLE") == Decimal("0")
    assert _us._me_standard_deduction_for_status(Decimal("400000"), "MFJ") == Decimal("0")


def test_us_me_standard_deduction_phases_out_linearly():
    """Single, $150,000/yr (between the $102,250 full-deduction ceiling
    and the $177,250 zero floor): $12,450 x ($177,250-$150,000) / $75,000
    = $12,450 x 0.363333... = $4,523.50."""
    deduction = _us._me_standard_deduction_for_status(Decimal("150000"), "SINGLE")
    assert deduction == pytest.approx(Decimal("4523.50"), abs=Decimal("0.01"))


def test_us_me_dispatches_phaseout_through_full_engine():
    """A high-earning ME employee (above the full-deduction ceiling) must
    get LESS deduction (and therefore MORE tax) than a flat $15,300
    figure would give — confirms the phase-out, not the general "basic
    standard deduction," is what actually reaches the bracket calc."""
    was_enabled = "ME" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("ME")
    me_slabs = [
        Slab(Decimal("0"), Decimal("27400"), Decimal("5.80"), jurisdiction_state="ME"),
        Slab(Decimal("27400"), Decimal("64850"), Decimal("6.75"), jurisdiction_state="ME"),
        Slab(Decimal("64850"), None, Decimal("7.15"), jurisdiction_state="ME"),
    ]
    try:
        result = calc(
            "US", Decimal("150000") / 12, US_RATES, US_SLABS, work_state="ME",
            w4_filing_status="SINGLE", state_slabs=me_slabs,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("ME")
    # Taxable income using the REAL phased-out deduction ($4,523.50) is
    # $145,476.50 — meaningfully more than the $134,700 a flat $15,300
    # deduction would leave, so annual state tax must exceed what the
    # (wrong) flat-deduction figure would produce at the top 7.15% rate.
    taxable_with_flat_wrong_deduction = Decimal("150000") - Decimal("15300")
    tax_with_wrong_deduction = Decimal("4117") + (taxable_with_flat_wrong_deduction - Decimal("64850")) * Decimal("7.15") / 100
    assert result.state_income_tax * 12 > tax_with_wrong_deduction


# ── Kansas (Production-Readiness Plan Phase 4, 2026-09-16) ──────────────
# KS's brackets (5.2% / 5.58%, including their own embedded zero-band) are
# real, DB-editable TaxSlab rows (unlike Oregon) — only the personal-
# exemption/HOH/dependent-allowance layer is bespoke. Tested directly
# against _ks_personal_exemption_for_status using KW-100's own published
# figures, plus full-engine tests confirming dependents actually reduce
# withholding (not silently ignored) and MFS uses the Single-equivalent
# exemption per KW-100's own grouping.

def test_us_ks_personal_exemption_single_default():
    assert _us._ks_personal_exemption_for_status("SINGLE", 0) == Decimal("9160.00")
    assert _us._ks_personal_exemption_for_status("SINGLE", None) == Decimal("9160.00")


def test_us_ks_personal_exemption_mfj():
    assert _us._ks_personal_exemption_for_status("MFJ", 0) == Decimal("18320.00")


def test_us_ks_personal_exemption_mfs_uses_single_figure():
    """KW-100's own exemption section groups 'single, head of household,
    or married filing separate' at the same $9,160 — MFS must NOT get the
    $18,320 MFJ figure."""
    assert _us._ks_personal_exemption_for_status("MFS", 0) == Decimal("9160.00")


def test_us_ks_personal_exemption_hoh_adds_allowance():
    assert _us._ks_personal_exemption_for_status("HOH", 0) == Decimal("11480.00")  # 9160 + 2320


def test_us_ks_personal_exemption_scales_with_dependents():
    assert _us._ks_personal_exemption_for_status("SINGLE", 2) == Decimal("13800.00")  # 9160 + 2*2320
    assert _us._ks_personal_exemption_for_status("HOH", 3) == Decimal("18440.00")  # 9160 + 2320 + 3*2320


_KS_SINGLE_HOH_MFS_SLABS = [
    Slab(Decimal("0"), Decimal("3605"), Decimal("0"), jurisdiction_state="KS", filing_status="SINGLE"),
    Slab(Decimal("3605"), Decimal("26605"), Decimal("5.2"), jurisdiction_state="KS", filing_status="SINGLE"),
    Slab(Decimal("26605"), None, Decimal("5.58"), jurisdiction_state="KS", filing_status="SINGLE"),
]
_KS_MFJ_SLABS = [
    Slab(Decimal("0"), Decimal("8240"), Decimal("0"), jurisdiction_state="KS", filing_status="MFJ"),
    Slab(Decimal("8240"), Decimal("54240"), Decimal("5.2"), jurisdiction_state="KS", filing_status="MFJ"),
    Slab(Decimal("54240"), None, Decimal("5.58"), jurisdiction_state="KS", filing_status="MFJ"),
]


def test_us_ks_dispatches_through_full_engine_when_enabled():
    """End-to-end: work_state="KS" with a real filing status on file must
    actually reach the Kansas-specific deduction + real KS bracket rows
    (nonzero withholding for a real wage), not silently fall through to
    $0. $50,000/yr Single, 0 dependents: taxable = 50000 - 9160 = 40840;
    tax = 1196 (base at $26,605) + (40840-26605)*5.58% = 1196 + 794.313
    = 1990.313."""
    was_enabled = "KS" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("KS")
    try:
        result = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="KS",
            w4_filing_status="SINGLE", state_slabs=_KS_SINGLE_HOH_MFS_SLABS, ks_k4_dependents=0,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("KS")
    assert result.state_income_tax * 12 == pytest.approx(Decimal("1990.313"), abs=Decimal("0.05"))


def test_us_ks_dependents_reduce_withholding():
    """Same $50,000/yr Single wage, but 2 dependents on the K-4 — must
    withhold LESS than the 0-dependents case above (a larger exemption)."""
    was_enabled = "KS" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("KS")
    try:
        no_dependents = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="KS",
            w4_filing_status="SINGLE", state_slabs=_KS_SINGLE_HOH_MFS_SLABS, ks_k4_dependents=0,
        )
        with_dependents = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="KS",
            w4_filing_status="SINGLE", state_slabs=_KS_SINGLE_HOH_MFS_SLABS, ks_k4_dependents=2,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("KS")
    assert with_dependents.state_income_tax < no_dependents.state_income_tax


def test_us_ks_mfj_uses_married_brackets():
    was_enabled = "KS" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("KS")
    try:
        result = calc(
            "US", Decimal("80000") / 12, US_RATES, US_SLABS, work_state="KS",
            w4_filing_status="MFJ", state_slabs=_KS_MFJ_SLABS, ks_k4_dependents=0,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("KS")
    # taxable = 80000 - 18320 = 61680; tax = 2392 + (61680-54240)*5.58% = 2392 + 415.152 = 2807.152
    assert result.state_income_tax * 12 == pytest.approx(Decimal("2807.152"), abs=Decimal("0.05"))


def test_us_ks_no_filing_status_on_file_is_a_no_op():
    was_enabled = "KS" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("KS")
    try:
        result = calc("US", Decimal("5000"), US_RATES, US_SLABS, work_state="KS", w4_filing_status=None)
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("KS")
    assert result.state_income_tax == Decimal("0.00")


# ── Tiered/progressive local tax (Production-Readiness Plan Phase 4,
# 2026-09-15) ─────────────────────────────────────────────────────────
# Maryland's Anne Arundel/Frederick counties (min/max/rate only, no
# published base — genuine from-scratch marginal sum) and New York City
# (real published "base" cumulative figures — honored exactly).

_MD_ANNE_ARUNDEL_SCHEDULE = {
    "SINGLE": {"deduction": 0, "brackets": [
        {"min": 0, "max": 50000, "rate": 2.70},
        {"min": 50000, "max": 400000, "rate": 2.94},
        {"min": 400000, "max": None, "rate": 3.20},
    ]},
    "MFJ": {"deduction": 0, "brackets": [
        {"min": 0, "max": 75000, "rate": 2.70},
        {"min": 75000, "max": 480000, "rate": 2.94},
        {"min": 480000, "max": None, "rate": 3.20},
    ]},
}

_NYC_SCHEDULE = {
    "SINGLE": {"deduction": 5000, "brackets": [
        {"min": 0, "max": 8000, "rate": 2.05, "base": 0},
        {"min": 8000, "max": 8700, "rate": 2.80, "base": 164.00},
        {"min": 8700, "max": 15000, "rate": 3.25, "base": 184.00},
        {"min": 15000, "max": 25000, "rate": 3.95, "base": 388.00},
        {"min": 25000, "max": 60000, "rate": 4.15, "base": 783.00},
        {"min": 60000, "max": None, "rate": 4.25, "base": 2236.00},
    ]},
    "MFJ": {"deduction": 5500, "brackets": [
        {"min": 0, "max": 8000, "rate": 2.05, "base": 0},
        {"min": 8000, "max": 8700, "rate": 2.80, "base": 164.00},
        {"min": 8700, "max": 15000, "rate": 3.25, "base": 184.00},
        {"min": 15000, "max": 25000, "rate": 3.95, "base": 388.00},
        {"min": 25000, "max": 60000, "rate": 4.15, "base": 783.00},
        {"min": 60000, "max": None, "rate": 4.25, "base": 2236.00},
    ]},
}


def test_tiered_locality_tax_maryland_anne_arundel_single():
    """$300,000 wages: 2.70% on $0-50,000 ($1,350) + 2.94% on
    $50,000-$300,000 ($7,350) = $8,700 (still under the $400,000 top tier,
    no published base figures — from-scratch marginal sum)."""
    tax = _us._tiered_locality_tax(Decimal("300000"), "SINGLE", _MD_ANNE_ARUNDEL_SCHEDULE)
    assert tax == pytest.approx(Decimal("8700"), abs=Decimal("0.01"))


def test_tiered_locality_tax_maryland_anne_arundel_mfj_different_thresholds():
    """MFJ's own thresholds ($75,000/$480,000) differ from Single's
    ($50,000/$400,000) — same wages must produce a different tax."""
    single_tax = _us._tiered_locality_tax(Decimal("300000"), "SINGLE", _MD_ANNE_ARUNDEL_SCHEDULE)
    mfj_tax = _us._tiered_locality_tax(Decimal("300000"), "MFJ", _MD_ANNE_ARUNDEL_SCHEDULE)
    assert mfj_tax != single_tax


def test_tiered_locality_tax_nyc_uses_published_base_exactly():
    """Single, $50,000 wages: Table A deduction $5,000 -> taxable $45,000,
    which falls in the $25,000-$60,000 bracket. Uses NYS-50-T-NYC's own
    published base ($783.00) + 4.15% x ($45,000-$25,000) = $783 + $830 =
    $1,613 — NOT the $1,613.35 a from-scratch cumulative sum would give,
    confirming the published base is honored exactly."""
    tax = _us._tiered_locality_tax(Decimal("50000"), "SINGLE", _NYC_SCHEDULE)
    assert tax == Decimal("1613.00")


def test_tiered_locality_tax_nyc_married_uses_higher_deduction():
    """Married's Table A deduction ($5,500) is $500 more than Single's
    ($5,000) — same gross wages must leave less taxable, hence less tax."""
    single_tax = _us._tiered_locality_tax(Decimal("50000"), "SINGLE", _NYC_SCHEDULE)
    married_tax = _us._tiered_locality_tax(Decimal("50000"), "MFJ", _NYC_SCHEDULE)
    assert married_tax < single_tax


def test_tiered_locality_dispatches_through_full_engine():
    """A locality with a real bracket_schedule must take priority over
    its own flat resident_rate_pct column — confirms the generic engine
    dispatch (not just the standalone function) actually reaches it."""
    locality = LocalityRateStub(resident_rate_pct=Decimal("99.00"), bracket_schedule=_NYC_SCHEDULE)
    result = calc(
        "US", Decimal("50000") / 12, US_RATES, US_SLABS,
        w4_filing_status="SINGLE", locality_rate=locality,
    )
    # $99/100 flat would be an absurd $49,500/yr — confirms the bracket
    # path fired instead of the flat resident_rate_pct column.
    assert result.local_tax * 12 == pytest.approx(Decimal("1613.00"), abs=Decimal("1"))


MO_SLABS = [
    Slab(Decimal("0"), Decimal("1348"), Decimal("0.00"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("1348"), Decimal("2696"), Decimal("2.00"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("2696"), Decimal("4044"), Decimal("2.50"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("4044"), Decimal("5392"), Decimal("3.00"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("5392"), Decimal("6740"), Decimal("3.50"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("6740"), Decimal("8088"), Decimal("4.00"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("8088"), Decimal("9436"), Decimal("4.50"), filing_status="MFJ", jurisdiction_state="MO"),
    Slab(Decimal("9436"), None, Decimal("4.70"), filing_status="MFJ", jurisdiction_state="MO"),
]


def test_us_mo_married_worked_example_matches_source_within_rounding():
    """Missouri's own worked example: Married (spouse works), annual
    gross $35,000, standard deduction $16,100 -> taxable $18,900 ->
    published cumulative tax through $9,436 of $263.00 + 4.70% x
    ($18,900-$9,436) = $444.81 -> published total $707.81/yr ->
    published $59.00/mo. This engine sums the exact literal bracket
    rates/thresholds decimal-for-decimal rather than using MO's own
    published (whole-dollar-rounded) cumulative "base tax" column, which
    is why the exact result here ($707.668/yr, $58.97/mo) differs from
    the source's own rounded figure by about 3 cents/month — the same
    small, expected rounding-artifact gap already documented for NY's
    bracket table, not a transcription error (every rate and threshold
    below is copied verbatim from MO DOR's own table)."""
    was_enabled = "MO" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("MO")
    try:
        result = calc(
            "US", Decimal("35000") / 12, US_RATES, US_SLABS, work_state="MO", w4_filing_status="MFJ",
            state_slabs=MO_SLABS,
            state_rate_map={"state_standard_deduction": Rate("state_standard_deduction", flat_amount=Decimal("16100.00"))},
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("MO")
    assert result.state_income_tax == pytest.approx(Decimal("58.97"), abs=Decimal("0.05"))


OH_SLABS = [
    Slab(Decimal("0"), Decimal("26050"), Decimal("0.00"), jurisdiction_state="OH"),
    Slab(Decimal("26050"), None, Decimal("2.75"), jurisdiction_state="OH"),
]


def test_us_oh_percentage_method_august_2026_table():
    """Ohio's own Percentage Method table (effective August 1, 2026, the
    only table this build seeds — see shared.py's own comment for why the
    superseded pre-August table isn't reproduced), which is genuinely
    filing-status-agnostic (untagged slabs, same convention RI/SC already
    use): $50,000/yr -> ($50,000-$26,050) x 2.75% = $658.625/yr ->
    $54.89/mo."""
    was_enabled = "OH" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("OH")
    try:
        result = calc("US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="OH", state_slabs=OH_SLABS)
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("OH")
    assert result.state_income_tax == pytest.approx(Decimal("54.89"), abs=Decimal("0.01"))


NY_SINGLE_SLABS = [
    Slab(Decimal("0"), Decimal("8500"), Decimal("3.90"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("8500"), Decimal("11700"), Decimal("4.40"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("11700"), Decimal("13900"), Decimal("5.15"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("13900"), Decimal("80650"), Decimal("5.40"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("80650"), Decimal("96800"), Decimal("5.90"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("96800"), Decimal("107650"), Decimal("7.03"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("107650"), Decimal("157650"), Decimal("7.53"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("157650"), Decimal("215400"), Decimal("6.40"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("215400"), Decimal("265400"), Decimal("11.44"), filing_status="SINGLE", jurisdiction_state="NY"),
    Slab(Decimal("265400"), Decimal("1077550"), Decimal("7.35"), filing_status="SINGLE", jurisdiction_state="NY"),
]
NY_STATE_RATE_MAP = {"state_standard_deduction": Rate("state_standard_deduction", flat_amount=Decimal("7400.00"))}


def test_us_ny_single_bracket_sum_matches_stored_table():
    """Sanity check (no independent worked example was given for NY's
    own bracket table, unlike CT/WI/MO above) that this engine correctly
    reproduces NY's own literal Single bracket table: $50,000/yr - $7,400
    deduction = $42,600 taxable, entirely inside the $13,900-$80,650 @
    5.40% band with $585.60 of cumulative tax below it (NY's own
    published base-tax figure at $13,900 is $586.00 — the same
    whole-dollar cumulative-rounding gap as MO/VT above): $585.60 +
    5.40% x ($42,600-$13,900) = $2,135.40/yr = $177.95/mo."""
    was_enabled = "NY" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("NY")
    try:
        result = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="NY", w4_filing_status="SINGLE",
            state_slabs=NY_SINGLE_SLABS, state_rate_map=NY_STATE_RATE_MAP,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("NY")
    assert result.state_income_tax == pytest.approx(Decimal("177.95"), abs=Decimal("0.01"))


def test_us_ny_method_iii_overrides_bracket_sum_above_1077550():
    """NY's own "Method III": above $1,077,550 of total annualized wages,
    NY's published table itself shows "—" instead of a base-tax number
    for every higher row — a flat rate on TOTAL wages REPLACES the
    marginal bracket sum entirely, rather than continuing it. $2,000,000
    annual falls in the >$1,077,550-to-$5,000,000 tier (10.45% flat):
    $2,000,000 x 10.45% = $209,000/yr = $17,416.67/mo — proves the
    override actually fires and replaces (not adds to) the ordinary
    bracket-sum result, which would have been a much smaller number."""
    was_enabled = "NY" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("NY")
    try:
        result = calc(
            "US", Decimal("2000000") / 12, US_RATES, US_SLABS, work_state="NY", w4_filing_status="SINGLE",
            state_slabs=NY_SINGLE_SLABS, state_rate_map=NY_STATE_RATE_MAP,
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("NY")
    assert result.state_income_tax == pytest.approx(Decimal("17416.67"), abs=Decimal("0.01"))


def test_us_yonkers_resident_surcharge_is_16_75_pct_of_nys_tax_not_wages():
    """A Yonkers RESIDENT (ctx.residence_locality — new field) owes a
    surcharge of 16.75% of their OWN already-computed NY State tax
    liability, never a wage-based rate. Using the same $50,000 Single
    scenario as the bracket-sum test above (NY state tax $2,135.40/yr):
    $2,135.40 x 16.75% = $357.6795/yr = $29.81/mo local tax, with no
    work_locality/locality_rate configured at all — proving this is
    driven entirely by residence, not work location."""
    was_enabled = "NY" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("NY")
    try:
        result = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="NY", w4_filing_status="SINGLE",
            state_slabs=NY_SINGLE_SLABS, state_rate_map=NY_STATE_RATE_MAP, residence_locality="YONKERS",
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("NY")
    assert result.local_tax == pytest.approx(Decimal("29.81"), abs=Decimal("0.01"))


def test_us_yonkers_resident_who_also_works_there_gets_surcharge_not_double_tax():
    """A Yonkers resident who ALSO works in Yonkers (locality_rate
    resolves to the YONKERS nonresident-earnings-tax row) must owe ONLY
    the 16.75% resident surcharge, never both — this is the specific
    cancellation this engine's Yonkers code performs, checked against
    the resolved locality_rate's own locality_code rather than a
    work_locality field this context doesn't carry."""
    was_enabled = "NY" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("NY")
    try:
        result = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="NY", w4_filing_status="SINGLE",
            state_slabs=NY_SINGLE_SLABS, state_rate_map=NY_STATE_RATE_MAP, residence_locality="YONKERS",
            locality_rate=LocalityRateStub(nonresident_rate_pct=Decimal("0.50"), locality_code="YONKERS"),
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("NY")
    assert result.local_tax == pytest.approx(Decimal("29.81"), abs=Decimal("0.01"))


def test_us_yonkers_nonresident_worker_gets_flat_half_percent():
    """A Yonkers NONresident who works there (no residence_locality set)
    is handled entirely by the generic locality_rate_pct mechanism — the
    seeded YONKERS LocalityRate row has only nonresident_rate_pct=0.50
    set: $50,000/yr x 0.50% = $250/yr = $20.83/mo, and NO resident
    surcharge applies since residence_locality is unset."""
    was_enabled = "NY" in shared._US_STATE_TAX_ENABLED_STATES
    shared._US_STATE_TAX_ENABLED_STATES.add("NY")
    try:
        result = calc(
            "US", Decimal("50000") / 12, US_RATES, US_SLABS, work_state="NY", w4_filing_status="SINGLE",
            state_slabs=NY_SINGLE_SLABS, state_rate_map=NY_STATE_RATE_MAP,
            locality_rate=LocalityRateStub(nonresident_rate_pct=Decimal("0.50"), locality_code="YONKERS"),
        )
    finally:
        if not was_enabled:
            shared._US_STATE_TAX_ENABLED_STATES.discard("NY")
    assert result.local_tax == pytest.approx(Decimal("20.83"), abs=Decimal("0.01"))


def test_us_flat_rate_state_arizona_default_percentage():
    """Arizona flat 2.0% (the no-A-4 default the document specifies):
    $120,000/yr * 2.0% / 12 = $200.00/mo."""
    az_slabs = [Slab(Decimal("0"), None, Decimal("2.00"), rule_type="FLAT_RATE", jurisdiction_state="AZ")]
    shared._US_STATE_TAX_ENABLED_STATES.add("AZ")
    result = calc("US", 10000, US_RATES, US_SLABS, state_slabs=az_slabs)
    assert result.state_income_tax == pytest.approx(Decimal("200.00"), abs=Decimal("0.01"))


def test_us_arizona_employee_election_overrides_default_percentage():
    """Arizona employee has filed an A-4 electing 3.5% (the statutory
    maximum) instead of the 2.0% no-form default: $120,000/yr * 3.5% / 12
    = $350.00/mo — proves the real seeded rule_type="FLAT_RATE" row is
    overridden by the employee's own election, not silently ignored."""
    az_slabs = [Slab(Decimal("0"), None, Decimal("2.00"), rule_type="FLAT_RATE", jurisdiction_state="AZ")]
    shared._US_STATE_TAX_ENABLED_STATES.add("AZ")
    result = calc(
        "US", 10000, US_RATES, US_SLABS, state_slabs=az_slabs,
        state_income_tax_election_pct=Decimal("3.5"),
    )
    assert result.state_income_tax == pytest.approx(Decimal("350.00"), abs=Decimal("0.01"))


def test_us_state_election_pct_ignored_for_marginal_bracket_states():
    """An employee election percentage must never replace a real
    multi-bracket (MARGINAL_RATE) state's own table — the override is
    scoped to the single-FLAT_RATE-slab shape only. A stray/misassigned
    election value on a bracketed state's employee is a no-op here."""
    ca_slabs = [
        Slab(Decimal("0"), Decimal("50000"), Decimal("1.00"), jurisdiction_state="CA"),
        Slab(Decimal("50000"), None, Decimal("9.00"), jurisdiction_state="CA"),
    ]
    shared._US_STATE_TAX_ENABLED_STATES.add("CA")
    result_without = calc("US", 10000, US_RATES, US_SLABS, state_slabs=ca_slabs)
    result_with_stray_election = calc(
        "US", 10000, US_RATES, US_SLABS, state_slabs=ca_slabs,
        state_income_tax_election_pct=Decimal("3.5"),
    )
    assert result_with_stray_election.state_income_tax == result_without.state_income_tax


# ── Taxability Matrix — per-program earning-component classification ────
# (ZP-TAX-US-2026-001 §9.1, gap-closure Phase 7, 2026-09-12). Same
# TaxabilityRule-backed mechanism/contract as Canada's own Phase 5 tests
# above — see us.py's _calculate_us_program_wages for the "every
# component counts unless excluded" default that makes an unconfigured
# org's numbers identical whether the switch is on or off.

def test_us_taxability_matrix_dormant_switch_off_ignores_us_taxability_rules():
    shared._US_TAXABILITY_MATRIX_ENABLED_COUNTRIES.discard("US")  # simulate the switch OFF
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="US", rate_map=US_RATES, slabs=US_SLABS,
    )
    baseline = STRATEGY.calculate(PayrollContext(**common))
    # Switch OFF — an excluding rule must have zero effect, exactly as if
    # us_taxability_rules were never passed at all.
    excluded = STRATEGY.calculate(PayrollContext(
        **common, us_taxability_rules={"social_security": {"special_allowance": False}},
    ))
    assert excluded.social_security == baseline.social_security
    shared._US_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("US")  # restore for later tests


def test_us_taxability_matrix_unconfigured_program_defaults_to_everything_included():
    shared._US_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("US")
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="US", rate_map=US_RATES, slabs=US_SLABS,
    )
    switch_off = STRATEGY.calculate(PayrollContext(**common))
    switch_on_unconfigured = STRATEGY.calculate(PayrollContext(**common, us_taxability_rules={}))
    assert switch_on_unconfigured.social_security == switch_off.social_security
    assert switch_on_unconfigured.federal_income_tax == switch_off.federal_income_tax
    assert switch_on_unconfigured.medicare == switch_off.medicare


def test_us_taxability_matrix_excludes_component_from_social_security_only():
    shared._US_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("US")
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="US", rate_map=US_RATES, slabs=US_SLABS,
    )
    baseline = STRATEGY.calculate(PayrollContext(**common))
    excluded = STRATEGY.calculate(PayrollContext(
        **common, us_taxability_rules={"social_security": {"special_allowance": False}},
    ))
    # $3,000/mo * 12 = $36,000/yr excluded from SS wages, well under the
    # wage base either way, so the drop is EXACTLY special_allowance * 6.2%.
    assert baseline.social_security - excluded.social_security == pytest.approx(Decimal("186.00"), abs=Decimal("0.01"))  # 3000 * 6.2%
    # Federal tax and Medicare must be COMPLETELY unaffected — this is a
    # Social-Security-only exclusion, proving the programs are genuinely
    # independent (§9.1: each wage base is its own taxability flag).
    assert excluded.federal_income_tax == baseline.federal_income_tax
    assert excluded.medicare == baseline.medicare


def test_us_taxability_matrix_excludes_component_from_federal_tax_only():
    shared._US_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("US")
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="US", rate_map=US_RATES, slabs=US_SLABS,
    )
    baseline = STRATEGY.calculate(PayrollContext(**common))
    excluded = STRATEGY.calculate(PayrollContext(
        **common, us_taxability_rules={"federal_income_tax": {"special_allowance": False}},
    ))
    assert excluded.federal_income_tax < baseline.federal_income_tax
    # Social Security and Medicare untouched — this is a federal-tax-only exclusion.
    assert excluded.social_security == baseline.social_security
    assert excluded.medicare == baseline.medicare


def test_us_calculate_program_wages_named_allowances_is_the_remainder():
    # Direct unit coverage of _calculate_us_program_wages: gross minus the
    # five named components always lands in "named_allowances" — every
    # dollar in exactly one bucket, same contract canada.py's
    # _calculate_ca_program_wages already documents for its own version.
    ctx = PayrollContext(
        gross=Decimal("10000"), basic=Decimal("4000"), hra=Decimal("1000"),
        special_allowance=Decimal("2000"), overtime=Decimal("500"), additional_compensation=Decimal("500"),
        country="US", us_taxability_rules={"federal_income_tax": {"named_allowances": False}},
    )
    # named_allowances = 10000 - 4000 - 1000 - 2000 - 500 - 500 = 2000,
    # excluded here -> included total = gross - named_allowances = 8000.
    included = _us._calculate_us_program_wages(ctx, "federal_income_tax")
    assert included == Decimal("8000")


def test_us_ma_pfml_headcount_gate_below_threshold():
    """MA PFML (ZP-TAX-US-2026-001 §5): employee's 0.44% always applies;
    employer's 0.44% only applies at 25+ covered individuals. No profile —
    employer share stays 0 (never inferred)."""
    rate_map = dict(
        US_RATES,
        ma_pfml=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="MA"),
        ma_pfml_employer_headcount_min=Rate(flat_amount=Decimal("25")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("MA")
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map)
    # $120,000/yr * 0.44% / 12 = $44.00/mo (employee, unconditional).
    assert result.state_program_deductions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == Decimal("0.00")


def test_us_ma_pfml_headcount_gate_at_or_above_threshold():
    """Same MA PFML setup with a real profile at 30 covered individuals —
    the employer's 0.44% now applies alongside the employee's."""
    rate_map = dict(
        US_RATES,
        ma_pfml=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="MA"),
        ma_pfml_employer_headcount_min=Rate(flat_amount=Decimal("25")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("MA")
    profiles = {"MA_PFML": EmployerTaxProfileStub(covered_employee_count=30)}
    result = calc("US", 10000, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    assert result.state_program_deductions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == pytest.approx(Decimal("44.00"), abs=Decimal("0.01"))


def test_us_wa_pfml_wage_cap_limits_taxable():
    """Regression test (ZP-TAX-US-2026-001 §5 gap-closure audit,
    2026-09-13): WA PFML was missing its $184,500 wage cap entirely
    (every sibling capped program — CO FAMLI, CT Paid Leave, MN Paid
    Leave, DE Paid Leave — already had one). At $250,000/yr, both the
    employee (0.8069%) and employer (0.3228%, gated at 50+) shares must
    compute on the CAPPED $184,500, not the uncapped $250,000 — before
    this fix, both shares would have been ~35% too high."""
    rate_map = dict(
        US_RATES,
        pfml=Rate(employee_rate_pct=Decimal("0.8069"), employer_rate_pct=Decimal("0.3228"), jurisdiction_state="WA"),
        pfml_employer_headcount_min=Rate(flat_amount=Decimal("50")),
        pfml_wage_cap=Rate(flat_amount=Decimal("184500")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("WA")
    profiles = {"PFML": EmployerTaxProfileStub(covered_employee_count=60)}
    result = calc("US", Decimal("250000") / 12, rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    # $184,500 * 0.8069% / 12 = $124.06/mo (employee); $184,500 * 0.3228% / 12 = $49.63/mo (employer).
    assert result.state_program_deductions == pytest.approx(Decimal("124.06"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == pytest.approx(Decimal("49.63"), abs=Decimal("0.01"))


def test_us_co_famli_wage_cap_limits_taxable():
    """Colorado FAMLI's wage cap (added 2026-09-11 per the document's
    $184,500 figure): at a $250,000/yr gross, both shares are computed on
    the capped $184,500 — $184,500 * 0.44% / 12 = $67.65/mo each."""
    rate_map = dict(
        US_RATES,
        famli=Rate(employee_rate_pct=Decimal("0.44"), employer_rate_pct=Decimal("0.44"), jurisdiction_state="CO"),
        famli_employer_headcount_min=Rate(flat_amount=Decimal("10")),
        famli_wage_cap=Rate(flat_amount=Decimal("184500")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("CO")
    profiles = {"FAMLI": EmployerTaxProfileStub(covered_employee_count=15)}
    result = calc("US", Decimal("20833.33"), rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    # $250,000/yr (annualized from the given gross) capped at $184,500.
    assert result.state_program_deductions == pytest.approx(Decimal("67.65"), abs=Decimal("0.01"))
    assert result.employer_state_program_contributions == pytest.approx(Decimal("67.65"), abs=Decimal("0.01"))


def test_us_de_paid_leave_wage_cap_limits_taxable():
    """Delaware Paid Leave wage caps (added 2026-09-11 per the document's
    $184,500 figure): the full-coverage tier at 25+ computes on the capped
    amount — $184,500 * 0.80% / 12 = $123.00/mo."""
    rate_map = dict(
        US_RATES,
        paid_leave=Rate(employer_rate_pct=Decimal("0.80"), jurisdiction_state="DE"),
        paid_leave_employer_headcount_min=Rate(flat_amount=Decimal("25")),
        paid_leave_wage_cap=Rate(flat_amount=Decimal("184500")),
    )
    shared._US_STATE_PROGRAM_ENABLED_STATES.add("DE")
    profiles = {"PAID_LEAVE": EmployerTaxProfileStub(covered_employee_count=30)}
    result = calc("US", Decimal("20833.33"), rate_map, US_SLABS, state_rate_map=rate_map, employer_tax_profiles=profiles)
    # $250,000/yr capped at $184,500 * 0.80% / 12 = $123.00/mo.
    assert result.employer_state_program_contributions == pytest.approx(Decimal("123.00"), abs=Decimal("0.01"))


def test_us_filing_status_falls_back_to_untagged_row_when_present():
    """A mix of tagged + untagged rows: an employee whose filing_status
    doesn't match any tagged row falls back to the untagged (generic) row
    rather than computing zero tax — this is what lets an org configure
    ONE filing-status-specific override without needing to also retag
    every other bracket."""
    mixed_slabs = [
        Slab(Decimal("0"), None, Decimal("10")),                       # generic, untagged
        Slab(Decimal("0"), None, Decimal("37"), filing_status="MFS"),  # MFS-specific override
    ]
    single_result = calc("US", 10000, US_RATES, mixed_slabs, w4_filing_status="SINGLE")
    mfs_result = calc("US", 10000, US_RATES, mixed_slabs, w4_filing_status="MFS")
    assert single_result.federal_income_tax < mfs_result.federal_income_tax
    assert single_result.federal_income_tax == pytest.approx(mfs_result.federal_income_tax * Decimal("10") / Decimal("37"), abs=Decimal("0.05"))


def test_us_medicare_additional_threshold_defaults_to_200k_for_single_or_unset():
    """No filing status (every employee before w4_filing_status existed)
    and SINGLE/HOH both use the same $200,000 default — no behavior
    change for existing employees."""
    result_unset = calc("US", 20000, US_RATES, US_SLABS)
    result_single = calc("US", 20000, US_RATES, US_SLABS, w4_filing_status="SINGLE")
    # $240,000 annual - $200,000 threshold = $40,000 excess * 0.9% / 12
    expected = Decimal("290.00") + Decimal("30.00")  # base 1.45% + additional 0.9% on excess
    assert result_unset.medicare == pytest.approx(expected, abs=Decimal("0.01"))
    assert result_single.medicare == pytest.approx(expected, abs=Decimal("0.01"))


def test_us_medicare_additional_threshold_is_250k_for_mfj():
    """MFJ's real IRS threshold ($250,000) is higher than Single's — an
    employee whose annual gross falls between the two must owe zero
    Additional Medicare as MFJ, unlike as Single."""
    result = calc("US", 20000, US_RATES, US_SLABS, w4_filing_status="MFJ")
    # $240,000 annual stays under the $250,000 MFJ threshold — base only.
    assert result.medicare == pytest.approx(Decimal("290.00"), abs=Decimal("0.01"))


def test_us_medicare_additional_threshold_is_125k_for_mfs():
    """MFS's real IRS threshold ($125,000) is lower than Single's — more
    of the same income becomes subject to Additional Medicare as MFS."""
    result = calc("US", 20000, US_RATES, US_SLABS, w4_filing_status="MFS")
    # $240,000 annual - $125,000 threshold = $115,000 excess * 0.9% / 12
    expected = Decimal("290.00") + Decimal("86.25")
    assert result.medicare == pytest.approx(expected, abs=Decimal("0.01"))


def test_us_medicare_additional_threshold_configured_row_overrides_filing_status_default():
    """A Super-Admin-configured medicare_addl_thresh row must win over
    ANY filing-status default — same override convention every other
    parameter here follows."""
    rates = dict(US_RATES, medicare_addl_thresh=Rate(flat_amount=Decimal("999999")))
    result = calc("US", 20000, rates, US_SLABS, w4_filing_status="MFS")
    # Configured threshold is far above $240,000 annual gross — no
    # Additional Medicare at all, despite MFS's lower statutory default.
    assert result.medicare == pytest.approx(Decimal("290.00"), abs=Decimal("0.01"))


def test_us_no_locality_rate_is_a_no_op():
    """No LocalityRate resolved (every employee today with no work_locality
    set, or a code nothing is configured for) — local_tax must stay exactly
    zero, never inferred. Core regression guard."""
    result = calc("US", 10000, US_RATES, US_SLABS)
    assert result.local_tax == Decimal("0")


def test_us_locality_rate_pct_applies_to_monthly_gross():
    """A resident_rate_pct-only LocalityRate must be applied against gross
    (annualized then divided back to monthly) — the same wage-based
    convention every other US tax component here already uses."""
    locality = LocalityRateStub(resident_rate_pct=Decimal("3.75"))
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=locality)
    # 3.75% of ($5,000 * 12) / 12 == 3.75% of $5,000
    assert result.local_tax == pytest.approx(Decimal("187.50"), abs=Decimal("0.01"))


def test_us_locality_rate_falls_back_to_nonresident_pct_when_resident_unset():
    """No locality-level residence tracking exists yet — nonresident_rate_pct
    is used only when resident_rate_pct is absent, never guessed."""
    locality = LocalityRateStub(nonresident_rate_pct=Decimal("2.00"))
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=locality)
    assert result.local_tax == pytest.approx(Decimal("100.00"), abs=Decimal("0.01"))


def test_us_locality_flat_amount_applied_directly_not_annualized():
    """A flat_amount (e.g. an LST-style per-payslip fee) is applied as-is,
    the same convention india.py's Professional Tax flat_amount already
    uses — NOT divided by 12 or otherwise annualized."""
    locality = LocalityRateStub(flat_amount=Decimal("52.00"), resident_rate_pct=Decimal("3.75"))
    result = calc("US", 5000, US_RATES, US_SLABS, locality_rate=locality)
    # flat_amount takes precedence over any configured rate_pct.
    assert result.local_tax == Decimal("52.00")


# ── United Kingdom ───────────────────────────────────────────────────────

UK_RATES = {
    "national-insurance": Rate("national-insurance", Decimal("8.00"), Decimal("13.80")),
    "employer-pension": Rate("employer-pension", employer_rate_pct=Decimal("3.00")),
}
UK_SLABS = [
    Slab(Decimal("0"), Decimal("12570"), Decimal("0")),
    Slab(Decimal("12570"), Decimal("50270"), Decimal("20")),
    Slab(Decimal("50270"), None, Decimal("40")),
]


def test_uk_ni_below_primary_threshold():
    result = calc("UK", 1000, UK_RATES, UK_SLABS)  # £12k/yr, under £12,570 threshold
    assert result.ni_employee == 0


def test_uk_ni_above_primary_threshold():
    result = calc("UK", 2000, UK_RATES, UK_SLABS)  # £24k/yr, over the threshold
    assert result.ni_employee > 0


def test_uk_higher_income_crosses_into_the_40pct_bracket():
    # Renamed 2026-09-07: since Phase 1's PA-taper-removal fix shipped
    # enabled by default, the Personal Allowance is no longer independently
    # tapered at all (see test_uk_pa_taper_disabled_by_default in
    # test_engine_jurisdiction_upgrade.py for that specific behavior) — this
    # test's higher effective rate at £120k/yr vs £72k/yr now comes purely
    # from crossing UK_SLABS' 40% bracket boundary (£37,700), not from any
    # taper effect. Kept as a basic bracket-progression sanity check.
    lower = calc("UK", Decimal("6000"), UK_RATES, UK_SLABS)   # £72k/yr, fully in the 20% band
    higher = calc("UK", Decimal("10000"), UK_RATES, UK_SLABS)  # £120k/yr, crosses into 40%
    lower_rate = lower.tds / Decimal("6000")
    higher_rate = higher.tds / Decimal("10000")
    assert higher_rate > lower_rate


def test_uk_zero_income():
    result = calc("UK", 0, UK_RATES, UK_SLABS)
    assert result.net_pay == 0


# ── UK: Directors NIC (§9.2 — "do not process a director as an ordinary
# employee solely because the same percentage rates apply") ─────────────

def test_director_ni_falls_through_to_ordinary_when_no_ytd_tracking():
    # is_director alone, with no real cumulative data loaded, must NOT
    # invent a director-specific number — it runs the exact same
    # calculation as a non-director employee.
    director = calc("UK", 5000, UK_RATES, UK_SLABS, is_director=True)
    ordinary = calc("UK", 5000, UK_RATES, UK_SLABS, is_director=False)
    assert director.ni_employee == ordinary.ni_employee
    assert director.employer_ni == ordinary.employer_ni


def test_director_ni_annual_method_reflects_true_cumulative_position():
    # First period of the tax year: cumulative gross to date is just this
    # period's £5,000 — well under the £12,570 annual Primary Threshold
    # and the £5,000 annual Secondary Threshold, so NO NI is due yet on
    # the true annual-cumulative basis, unlike the ordinary per-period-
    # annualized calculation (which would incorrectly show NI every
    # single month regardless of true year-to-date position).
    result = calc(
        "UK", 5000, UK_RATES, UK_SLABS, is_director=True,
        ytd_director_ni_gross=Decimal("0"),
        ytd_director_ni_employee_paid=Decimal("0"),
        ytd_director_ni_employer_paid=Decimal("0"),
    )
    assert result.ni_employee == Decimal("0")
    assert result.employer_ni == Decimal("0")


def test_director_ni_annual_method_true_up_against_amount_already_paid():
    # Cumulative gross before this period: £45,000. This period: £5,000 ->
    # cumulative £50,000. Due-to-date: employee (50,000-12,570)*8% =
    # 2,994.40; employer (50,000-5,000)*13.8% = 6,210.00. Already paid
    # (illustrative prior periods): employee £2,000, employer £6,000 ->
    # this period's NI is exactly the difference, computed, not guessed.
    result = calc(
        "UK", 5000, UK_RATES, UK_SLABS, is_director=True,
        ytd_director_ni_gross=Decimal("45000"),
        ytd_director_ni_employee_paid=Decimal("2000"),
        ytd_director_ni_employer_paid=Decimal("6000"),
    )
    assert result.ni_employee == Decimal("994.40")
    assert result.employer_ni == Decimal("210.00")


def test_director_ni_alternative_method_uses_ordinary_calc_until_final_period():
    # ALTERNATIVE method with real YTD data present, but NOT yet the
    # final period -> must still match the ordinary per-period
    # calculation, same as ANY employee, deferring the true-up to the
    # final period only.
    alternative = calc(
        "UK", 5000, UK_RATES, UK_SLABS, is_director=True, director_ni_method="ALTERNATIVE",
        ytd_director_ni_gross=Decimal("45000"), is_final_ni_period=False,
    )
    ordinary = calc("UK", 5000, UK_RATES, UK_SLABS, is_director=False)
    assert alternative.ni_employee == ordinary.ni_employee
    assert alternative.employer_ni == ordinary.employer_ni


def test_director_ni_alternative_method_true_ups_at_final_period():
    # Same inputs as the annual-method true-up test, but via ALTERNATIVE
    # method's final-period reconciliation instead — must produce the
    # identical result.
    result = calc(
        "UK", 5000, UK_RATES, UK_SLABS, is_director=True, director_ni_method="ALTERNATIVE",
        is_final_ni_period=True,
        ytd_director_ni_gross=Decimal("45000"),
        ytd_director_ni_employee_paid=Decimal("2000"),
        ytd_director_ni_employer_paid=Decimal("6000"),
    )
    assert result.ni_employee == Decimal("994.40")
    assert result.employer_ni == Decimal("210.00")


# ── UK: Statutory Sick Pay (a per-episode payment, not a payroll deduction) ──

SSP_RATES = {
    "ssp_weekly_cap": Rate(flat_amount=Decimal("123.25")),
    "ssp_awe_pct": Rate(employee_rate_pct=Decimal("80")),
}


def test_ssp_fails_closed_when_unconfigured():
    result = calculate_ssp(date(2026, 5, 1), 5, 5, Decimal("500"), {})
    assert result["eligible"] is False
    assert result["ssp_amount"] == Decimal("0")


def test_ssp_fails_closed_before_2026_reform():
    # Illness starting before 6 April 2026 -> not computable at all (this
    # document gives no figures for the prior LEL/waiting-day rules).
    result = calculate_ssp(date(2026, 3, 15), 5, 5, Decimal("500"), SSP_RATES)
    assert result["eligible"] is False


def test_ssp_capped_at_weekly_cap_for_high_earners():
    # AWE 1,000/week -> 80% = 800, well above the £123.25 cap -> capped.
    result = calculate_ssp(date(2026, 5, 1), 5, 5, Decimal("1000"), SSP_RATES)
    assert result["eligible"] is True
    assert result["ssp_amount"] == Decimal("123.25")  # 5 qualifying days = a full week


def test_ssp_awe_based_amount_when_lower_than_cap():
    # AWE 100/week -> 80% = 80, below the £123.25 cap -> AWE-based amount applies.
    result = calculate_ssp(date(2026, 5, 1), 5, 5, Decimal("100"), SSP_RATES)
    assert result["ssp_amount"] == Decimal("80.00")


def test_ssp_matches_document_reference_table_five_day_week():
    # §12.1's own published reference: 5 qualifying days/week -> £24.65/day
    # (123.25 / 5, a clean division with no rounding ambiguity).
    result = calculate_ssp(date(2026, 5, 1), 1, 5, Decimal("1000"), SSP_RATES)
    assert result["ssp_amount"] == Decimal("24.65")


def test_ssp_prorates_across_partial_qualifying_days_in_period():
    # Same 5-day week, but only 3 sick days actually fall in this pay period.
    result = calculate_ssp(date(2026, 5, 1), 3, 5, Decimal("1000"), SSP_RATES)
    assert result["ssp_amount"] == Decimal("73.95")  # 24.65 * 3


# ── UK: Statutory Family Payments (SMP/SPP/SAP/ShPP/SPBP/SNCP) ──────────

FAM_PAY_RATES = {
    "fam_pay_awe_pct": Rate(employee_rate_pct=Decimal("90")),
    "fam_pay_flat_rate": Rate(flat_amount=Decimal("194.32")),
}
FAM_PAY_RECOVERY_RATES = {
    "fam_pay_recov_thresh": Rate(flat_amount=Decimal("45000")),
    "fam_pay_recov_small": Rate(employer_rate_pct=Decimal("109")),
    "fam_pay_recov_std": Rate(employer_rate_pct=Decimal("92")),
}


def test_family_pay_fails_closed_when_unconfigured():
    result = calculate_statutory_family_pay("SMP", 1, Decimal("500"), {})
    assert result["eligible"] is False
    assert result["weekly_amount"] == Decimal("0")


def test_family_pay_unknown_payment_type_fails_closed():
    result = calculate_statutory_family_pay("SXX", 1, Decimal("500"), FAM_PAY_RATES)
    assert result["eligible"] is False


def test_smp_first_six_weeks_uncapped_at_ninety_pct_awe():
    # First 6 weeks: 90% of AWE, no flat-rate comparison at all — even
    # when 90% of AWE is well above the £194.32 standard rate.
    result = calculate_statutory_family_pay("SMP", 3, Decimal("1000"), FAM_PAY_RATES)
    assert result["eligible"] is True
    assert result["weekly_amount"] == Decimal("900.00")


def test_smp_week_seven_onward_capped_at_standard_rate():
    result = calculate_statutory_family_pay("SMP", 7, Decimal("1000"), FAM_PAY_RATES)
    assert result["weekly_amount"] == Decimal("194.32")


def test_smp_week_seven_onward_uses_awe_when_lower_than_standard_rate():
    result = calculate_statutory_family_pay("SMP", 7, Decimal("100"), FAM_PAY_RATES)
    assert result["weekly_amount"] == Decimal("90.00")


def test_sap_shares_smp_first_six_weeks_uncapped_shape():
    result = calculate_statutory_family_pay("SAP", 1, Decimal("1000"), FAM_PAY_RATES)
    assert result["weekly_amount"] == Decimal("900.00")


def test_spp_has_no_first_six_weeks_phase_even_in_week_one():
    # SPP (and ShPP/SPBP/SNCP) always use the standard capped rate — no
    # uncapped early-weeks phase like SMP/SAP.
    result = calculate_statutory_family_pay("SPP", 1, Decimal("1000"), FAM_PAY_RATES)
    assert result["weekly_amount"] == Decimal("194.32")


def test_shpp_spbp_sncp_all_use_standard_capped_rate():
    for payment_type in ("SHPP", "SPBP", "SNCP"):
        result = calculate_statutory_family_pay(payment_type, 1, Decimal("1000"), FAM_PAY_RATES)
        assert result["weekly_amount"] == Decimal("194.32"), payment_type


def test_family_pay_recovery_fails_closed_when_unconfigured():
    result = calculate_family_pay_employer_recovery(Decimal("50000"), Decimal("1000"), {})
    assert result["eligible"] is False
    assert result["recovery_amount"] == Decimal("0")


def test_family_pay_recovery_standard_rate_above_threshold():
    result = calculate_family_pay_employer_recovery(Decimal("50000"), Decimal("1000"), FAM_PAY_RECOVERY_RATES)
    assert result["eligible"] is True
    assert result["recovery_amount"] == Decimal("920.00")  # 92%


def test_family_pay_recovery_small_employer_rate_at_or_below_threshold():
    result = calculate_family_pay_employer_recovery(Decimal("45000"), Decimal("1000"), FAM_PAY_RECOVERY_RATES)
    assert result["recovery_amount"] == Decimal("1090.00")  # 109%, boundary inclusive


def test_family_pay_recovery_small_employer_rate_well_below_threshold():
    result = calculate_family_pay_employer_recovery(Decimal("10000"), Decimal("1000"), FAM_PAY_RECOVERY_RATES)
    assert result["recovery_amount"] == Decimal("1090.00")  # 109%


# ── UK: Class 1A / Class 1B — employer-only event/annual charges ────────

C1A_1B_RATES = {
    "c1a_benefits_rate": Rate(employer_rate_pct=Decimal("15")),
    "c1a_term_rate": Rate(employer_rate_pct=Decimal("15")),
    "c1a_term_thresh": Rate(flat_amount=Decimal("30000")),
    "c1a_testim_rate": Rate(employer_rate_pct=Decimal("15")),
    "c1a_testim_thresh": Rate(flat_amount=Decimal("100000")),
    "c1b_psa_rate": Rate(employer_rate_pct=Decimal("15")),
}


def test_class1a_benefits_charges_full_amount_no_threshold():
    result = calculate_class_1a_1b_charge("BENEFITS", Decimal("10000"), C1A_1B_RATES)
    assert result["eligible"] is True
    assert result["charge_amount"] == Decimal("1500.00")


def test_class1a_termination_award_charges_only_excess_above_30000():
    result = calculate_class_1a_1b_charge("TERMINATION_AWARDS", Decimal("50000"), C1A_1B_RATES)
    assert result["charge_amount"] == Decimal("3000.00")  # 15% of (50,000 - 30,000)


def test_class1a_termination_award_zero_below_threshold():
    result = calculate_class_1a_1b_charge("TERMINATION_AWARDS", Decimal("20000"), C1A_1B_RATES)
    assert result["charge_amount"] == Decimal("0")


def test_class1a_sporting_testimonial_charges_only_excess_above_100000():
    result = calculate_class_1a_1b_charge("SPORTING_TESTIMONIAL", Decimal("150000"), C1A_1B_RATES)
    assert result["charge_amount"] == Decimal("7500.00")  # 15% of (150,000 - 100,000)


def test_class1b_psa_charges_full_amount_no_threshold():
    result = calculate_class_1a_1b_charge("PSA", Decimal("5000"), C1A_1B_RATES)
    assert result["charge_amount"] == Decimal("750.00")


def test_class1a_1b_fails_closed_when_rate_unconfigured():
    result = calculate_class_1a_1b_charge("BENEFITS", Decimal("10000"), {})
    assert result["eligible"] is False
    assert result["charge_amount"] == Decimal("0")


def test_class1a_1b_fails_closed_when_threshold_unconfigured():
    rates = {"c1a_term_rate": Rate(employer_rate_pct=Decimal("15"))}  # no c1a_term_thresh
    result = calculate_class_1a_1b_charge("TERMINATION_AWARDS", Decimal("50000"), rates)
    assert result["eligible"] is False


def test_class1a_1b_unknown_charge_type_fails_closed():
    result = calculate_class_1a_1b_charge("SOMETHING_ELSE", Decimal("10000"), C1A_1B_RATES)
    assert result["eligible"] is False


# ── UK: Apprenticeship Levy — org-level, cumulative-telescoped ──────────

LEVY_RATES = {
    "appr_levy_rate": Rate(employer_rate_pct=Decimal("0.5")),
    "appr_levy_allowance": Rate(flat_amount=Decimal("15000")),
}


def test_apprenticeship_levy_matches_document_worked_example():
    # §14's own worked example: £4,000,000 standalone pay bill, full
    # £15,000 allowance -> gross levy £20,000, annual net levy £5,000.
    # Whole year charged in one go (ytd_before = 0).
    result = calculate_apprenticeship_levy_period_amount(Decimal("4000000"), Decimal("0"), LEVY_RATES)
    assert result == Decimal("5000.00")


def test_apprenticeship_levy_telescopes_correctly_across_periods():
    # First half of the year: £2,000,000 paid -> gross levy £10,000,
    # still fully absorbed by the £15,000 allowance -> £0 net so far.
    first_half = calculate_apprenticeship_levy_period_amount(Decimal("2000000"), Decimal("0"), LEVY_RATES)
    assert first_half == Decimal("0")
    # Second half: another £2,000,000 -> cumulative £4,000,000 -> the
    # full £5,000 annual net levy is due, all absorbed in this period
    # since none of it was charged in the first half.
    second_half = calculate_apprenticeship_levy_period_amount(Decimal("2000000"), Decimal("2000000"), LEVY_RATES)
    assert second_half == Decimal("5000.00")
    assert first_half + second_half == Decimal("5000.00")  # telescopes to the correct annual total


def test_apprenticeship_levy_fails_closed_when_unconfigured():
    result = calculate_apprenticeship_levy_period_amount(Decimal("4000000"), Decimal("0"), {})
    assert result is None


# ── UK: Employment Allowance — a reporting/remittance-level offset, ─────
# never a per-payslip figure ──────────────────────────────────────────

EMPL_ALLOWANCE_RATES = {"empl_allowance_cap": Rate(flat_amount=Decimal("10500"))}


def test_employment_allowance_not_eligible_when_not_claimed():
    result = calculate_employment_allowance_net_liability(Decimal("20000"), False, EMPL_ALLOWANCE_RATES)
    assert result["eligible"] is False
    assert result["net_liability"] == Decimal("20000")  # unreduced — employer never claimed it


def test_employment_allowance_reduces_liability_when_claimed():
    result = calculate_employment_allowance_net_liability(Decimal("20000"), True, EMPL_ALLOWANCE_RATES)
    assert result["eligible"] is True
    assert result["net_liability"] == Decimal("9500.00")  # 20,000 - 10,500
    assert result["allowance_remaining"] == Decimal("0")


def test_employment_allowance_fully_absorbs_low_cumulative_ni():
    result = calculate_employment_allowance_net_liability(Decimal("6000"), True, EMPL_ALLOWANCE_RATES)
    assert result["net_liability"] == Decimal("0")
    assert result["allowance_remaining"] == Decimal("4500.00")  # 10,500 - 6,000


def test_employment_allowance_fails_closed_when_cap_unconfigured():
    result = calculate_employment_allowance_net_liability(Decimal("20000"), True, {})
    assert result["eligible"] is False
    assert result["net_liability"] == Decimal("20000")  # unreduced, not a guessed cap


# ── Australia / Germany / Canada ─────────────────────────────────────────

def test_australia_super_guarantee_calculates():
    # Medicare Levy proper is embedded in the Schedule 1 Scale
    # coefficient bands (see engine/countries/australia.py's own module
    # docstring) — with none configured here, tds correctly comes back 0
    # (no guessed fallback), so this test only exercises Superannuation
    # Guarantee, which has its own independent scalar rate.
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 5000, rates, [], au_tfn_status="PROVIDED")
    assert result.employer_pension > 0
    assert result.tds == 0


def test_germany_without_a_statutory_profile_calculates_on_stated_defaults_not_the_generic_rate_map():
    """Skip-and-continue (2026-12-14; was "requires a statutory profile"): a bare `calc("DE", ...)` with no
    EmployeeStatutoryProfile, ceiling, health fund or PV configuration now calculates on the stated defaults and the
    published values built into germany/standard_values.py, and the snapshot lists each one. It still never takes figures
    from the generic cross-country rate rows ("pension" / "social-insurance"): pension is the statutory 9.30%."""
    rates = {
        "pension": Rate("pension", Decimal("1.00"), Decimal("1.00")),
        "social-insurance": Rate("social-insurance", Decimal("1.00"), Decimal("1.00")),
    }
    slabs = [Slab(Decimal("0"), Decimal("11000"), Decimal("0")), Slab(Decimal("11000"), None, Decimal("14"))]
    result = calc("DE", 4000, rates, slabs)
    assert result.employee_pf == Decimal("372.00")                 # 4,000 x 9.30% statutory RV, not the 1% generic row
    codes = [f.split(":", 1)[0] for f in (result.germany_calculation_snapshot or {}).get("fallbacks") or []]
    assert "DE_PROFILE_DEFAULTED" in codes and "DE_STANDARD_CEILING" in codes


def test_canada_cpp_and_ei():
    rates = {
        "cpp": Rate("cpp", Decimal("5.95"), Decimal("5.95")),
        "ei": Rate("ei", Decimal("1.66"), Decimal("2.32")),
    }
    slabs = [Slab(Decimal("0"), Decimal("55000"), Decimal("15")), Slab(Decimal("55000"), None, Decimal("20.5"))]
    result = calc("CA", 4000, rates, slabs)
    assert result.social_security > 0
    assert result.employee_esi > 0


# ── Australia / Germany / Canada named scalar parameters ────────────────
# Fallback-default thresholds (no override rows): AU mls_threshold=97000/
# mls_rate=1.0%, super_max_contrib=260280; DE contribution_ceiling=96600;
# CA cpp_ympe=74600/cpp_basic_exemption=3500/ei_mie=68900 (2026 values,
# ZP-TAX-CA-2026-001). Flat 10% slab used throughout so income-tax math
# never obscures the contribution assertions being tested.

_FLAT_10_SLAB = [Slab(Decimal("0"), None, Decimal("10"))]


def test_australia_mls_below_threshold_is_zero():
    # `medicare` is Medicare Levy SURCHARGE only for Australia — Medicare
    # Levy proper lives in the Schedule 1 Scale coefficient result (see
    # the dedicated Schedule 1 tests below), not this field.
    result = calc("AU", 5000, {}, _FLAT_10_SLAB)  # annual 60,000 < 97,000 MLS threshold
    assert result.medicare == 0


def test_australia_mls_above_threshold():
    result = calc("AU", 10000, {}, _FLAT_10_SLAB)  # annual 120,000 > 97,000 MLS threshold
    assert result.medicare == Decimal("100.00")  # 1.0% of annual/12


# ── Australia: ATO Schedule 1 (NAT 1004) PAYG coefficient-band engine ────
# Real coefficients from ZP-TAX-AU-2026-27-001 §6, trimmed to the bands
# these tests actually exercise. Band boundaries are read as [min, max)
# per engine/countries/australia.py's _resolve_au_coefficient_band.

_AU_PAYG_SCALE1_SLABS = [
    Slab(Decimal("0"), Decimal("188"), Decimal("0.15"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", flat_amount=Decimal("0.15")),
    Slab(Decimal("188"), Decimal("371"), Decimal("0.2084"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", flat_amount=Decimal("11.0185")),
    Slab(Decimal("371"), Decimal("515"), Decimal("0.179"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", flat_amount=Decimal("0.1066")),
    Slab(Decimal("515"), Decimal("932"), Decimal("0.3227"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", flat_amount=Decimal("74.1674")),
    Slab(Decimal("932"), None, Decimal("0.32"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1", flat_amount=Decimal("71.6508")),
]
_AU_PAYG_SCALE2_SLABS = [
    Slab(Decimal("0"), Decimal("362"), Decimal("0"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_2", flat_amount=Decimal("0")),
    Slab(Decimal("362"), Decimal("538"), Decimal("0.15"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_2", flat_amount=Decimal("54.3462")),
    Slab(Decimal("538"), Decimal("673"), Decimal("0.25"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_2", flat_amount=Decimal("108.2135")),
    Slab(Decimal("673"), None, Decimal("0.17"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_2", flat_amount=Decimal("54.3473")),
]


def test_australia_payg_schedule1_scale1_weekly():
    # $500 weekly, threshold NOT claimed -> Scale 1. x = floor(500)+0.99 =
    # 500.99, band [371,515): y = 0.179*500.99 - 0.1066 = 89.5704 -> $90.
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
    )
    assert result.tds == Decimal("90")


def test_australia_payg_schedule1_scale2_monthly():
    # $2600/month, threshold claimed -> Scale 2. x = floor(2600*3/13)+0.99
    # = 600.99, band [538,673): y = 0.25*600.99 - 108.2135 = 42.034 -> $42
    # weekly, converted back to Monthly (*13/3) = $182.
    result = calc(
        "AU", 2600, {}, _AU_PAYG_SCALE2_SLABS,
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
    )
    assert result.tds == Decimal("182")


def test_australia_payg_schedule1_unset_threshold_claim_defaults_to_scale1():
    # au_tax_free_threshold_claimed unset (None) resolves through Scale 1
    # (the conservative default), not a guessed Scale 2 — same inputs as
    # the Scale 1 test above, without explicitly setting the flag.
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT",
    )
    assert result.tds == Decimal("90")


def test_australia_payg_schedule1_scale4_no_tfn():
    # No TFN on file -> Scale 4 flat rate on actual earnings, no
    # coefficient band at all. Resident default fallback rate is 47%.
    result = calc("AU", 1000, {}, [], pay_frequency="Weekly", au_tfn_status="NOT_PROVIDED", au_residency_status="RESIDENT")
    assert result.tds == Decimal("470")


def test_australia_payg_unconfigured_scale_returns_zero_not_a_guess():
    result = calc(
        "AU", 500, {}, [], pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
    )
    assert result.tds == 0


def test_australia_payg_working_holiday_maker_flat_15_percent_with_tfn():
    # Schedule 15 (NAT 75331) — RESOLVED 2026-09-17: flat 15% on actual
    # earnings when a TFN is on file, no weekly-equivalent conversion.
    # $1,000 * 15% = $150. See australia.py's own SCALE_WHM docstring for
    # the disclosed $45,000 YTD-cap limitation (not yet enforced).
    result = calc("AU", 1000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED")
    assert result.tds == Decimal("150")


def test_australia_payg_working_holiday_maker_flat_45_percent_no_tfn():
    # WHM's own no-TFN rate (45%) is distinct from ordinary Scale 4's
    # resident no-TFN rate (47%) — must route to the WHM rate, never
    # silently fall through to ordinary Scale 4. $1,000 * 45% = $450.
    result = calc("AU", 1000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="NOT_PROVIDED")
    assert result.tds == Decimal("450")


def test_australia_whm_ytd_not_wired_reproduces_dormant_behavior():
    # ytd_whm_earnings_before=None (every employee until wired) must be a
    # complete no-op — same tds as the plain flat-rate test above, and no
    # trace/flag output at all.
    result = calc("AU", 1000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED")
    assert result.tds == Decimal("150")
    assert result.ytd_whm_earnings_after is None
    assert result.au_whm_cap_exceeded is False


def test_australia_whm_ytd_wired_under_cap_still_charges_in_cap_rate():
    # $40,000 YTD + $1,000 this period = $41,000, still under $45,000 —
    # in-cap 15% rate applies, no compliance flag.
    result = calc(
        "AU", 1000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED",
        ytd_whm_earnings_before=Decimal("40000"),
    )
    assert result.tds == Decimal("150")
    assert result.ytd_whm_earnings_after == Decimal("41000")
    assert result.au_whm_cap_exceeded is False


def test_australia_whm_ytd_crossing_cap_computes_real_progressive_withholding():
    # $44,500 YTD + $1,000 this period = $45,500, crosses $45,000.
    # tax(45,500) = 6,750 + (45,500-45,000)*30% = 6,900.
    # tax(44,500) = 44,500*15% = 6,675.
    # This period's withholding = 6,900 - 6,675 = 225 (NOT a flat 15% of
    # $150 — 2026-09-18 fix: the real above-cap brackets are now used,
    # see hardcoded_defaults._AU_WHM_ABOVE_CAP_BRACKETS' own docstring).
    result = calc(
        "AU", 1000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED",
        ytd_whm_earnings_before=Decimal("44500"),
    )
    assert result.tds == Decimal("225")
    assert result.ytd_whm_earnings_after == Decimal("45500")
    assert result.au_whm_cap_exceeded is True


def test_australia_whm_ytd_deep_in_above_cap_bracket_computes_correctly():
    # $150,000 YTD (already in the 37% bracket) + $10,000 this period =
    # $160,000, still within the 37% band ($135,001-$190,000).
    # tax(160,000) = 33,750 + (160,000-135,000)*37% = 33,750+9,250=43,000.
    # tax(150,000) = 33,750 + (150,000-135,000)*37% = 33,750+5,550=39,300.
    # This period's withholding = 43,000 - 39,300 = 3,700.
    result = calc(
        "AU", 10000, {}, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED",
        ytd_whm_earnings_before=Decimal("150000"),
    )
    assert result.tds == Decimal("3700")
    assert result.ytd_whm_earnings_after == Decimal("160000")
    assert result.au_whm_cap_exceeded is True


def test_australia_whm_custom_rate_override_still_falls_back_to_flag_only():
    # A custom DB-configured whm_rate (not the statutory 15%) means the
    # real above-cap bases (anchored to 15%) don't apply — must fall back
    # to the old flag-only "needs manual review" behavior rather than
    # silently computing a mismatched progressive amount.
    rates = {"whm_rate": Rate("whm_rate", employee_rate_pct=Decimal("20.0"))}
    result = calc(
        "AU", 1000, rates, [], au_residency_status="WORKING_HOLIDAY_MAKER", au_tfn_status="PROVIDED",
        ytd_whm_earnings_before=Decimal("44500"),
    )
    assert result.tds == Decimal("200")  # flat 20% of this period's $1,000, uncapped
    assert result.au_whm_cap_exceeded is True


# ── Australia: Schedule 3 (NAT 1023) entertainers, Schedule 6 (NAT 3350) ──
# annuities — resolved 2026-09-17, real ATO-published data.

_AU_SCHEDULE3_THRESHOLD_CLAIMED_SLABS = [
    Slab(Decimal("0"), Decimal("452"), Decimal("0"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("0")),
    Slab(Decimal("452"), Decimal("673"), Decimal("0.1200"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("54.3462")),
    Slab(Decimal("673"), Decimal("841"), Decimal("0.2000"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("108.2135")),
    Slab(Decimal("841"), Decimal("901"), Decimal("0.1360"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("54.3473")),
    Slab(Decimal("901"), Decimal("1081"), Decimal("0.1432"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("60.8377")),
    Slab(Decimal("1081"), Decimal("1602"), Decimal("0.2582"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("185.1935")),
    Slab(Decimal("1602"), Decimal("3245"), Decimal("0.2560"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("181.7319")),
    Slab(Decimal("3245"), Decimal("4567"), Decimal("0.3120"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("363.4627")),
    Slab(Decimal("4567"), None, Decimal("0.3760"), rule_type="AU_SCHEDULE3_COEFFICIENT", filing_status="SCHEDULE3_THRESHOLD_CLAIMED", flat_amount=Decimal("655.7704")),
]


def test_au_schedule3_entertainer_threshold_claimed():
    # $266/performance x 3 performances/week = $798 weekly -> x=$798.99,
    # band [673,841) a=0.20 b=108.2135. y=0.20*798.99-108.2135=51.5845 ->
    # round $52 weekly. /3 performances/week = round(17.333)=$17/
    # performance x 1 performance/day = $17.
    result = calculate_au_schedule3_entertainer_withholding(
        per_performance_earnings=Decimal("266"), performances_per_week=3, performances_per_day=1,
        tfn_status="PROVIDED", residency_status="RESIDENT", tax_free_threshold_claimed=True,
        slabs=_AU_SCHEDULE3_THRESHOLD_CLAIMED_SLABS,
    )
    assert result == Decimal("17")


def test_au_schedule3_entertainer_no_tfn_resident():
    # Flat 47% (matches Schedule 1 Scale 4's own resident rate exactly —
    # the internal-consistency check that raised confidence in this
    # data). $300/performance x 2 performances/day: floor(300*47%)=$141
    # per performance x 2 = $282.
    result = calculate_au_schedule3_entertainer_withholding(
        per_performance_earnings=Decimal("300"), performances_per_week=3, performances_per_day=2,
        tfn_status="NOT_PROVIDED", residency_status="RESIDENT", tax_free_threshold_claimed=False,
        slabs=[],
    )
    assert result == Decimal("282")


def test_au_schedule3_entertainer_foreign_resident():
    # $500/performance x 5 performances/week = $2,500 weekly, within the
    # 30% band (<=$2,595). Weekly tax = $750; /5 = $150/performance x 1
    # performance/day = $150.
    result = calculate_au_schedule3_entertainer_withholding(
        per_performance_earnings=Decimal("500"), performances_per_week=5, performances_per_day=1,
        tfn_status="PROVIDED", residency_status="FOREIGN_RESIDENT", tax_free_threshold_claimed=False,
        slabs=[],
    )
    assert result == Decimal("150")


def test_au_schedule3_entertainer_unconfigured_band_returns_zero():
    result = calculate_au_schedule3_entertainer_withholding(
        per_performance_earnings=Decimal("266"), performances_per_week=3, performances_per_day=1,
        tfn_status="PROVIDED", residency_status="RESIDENT", tax_free_threshold_claimed=True,
        slabs=[],
    )
    assert result == Decimal("0")


def test_au_schedule6_annuity_routes_through_schedule1():
    # Confirmed off the ATO's own page: no separate rate table — subtract
    # the deductible amount, then run the remainder through ordinary
    # Schedule 1. Same Scale 1 weekly $500 case as the Schedule 1 test
    # above (tds=90): a $600 gross annuity instalment with $100
    # deductible amount leaves exactly $500 taxable, same result.
    ctx = PayrollContext(
        gross=Decimal("600"), basic=Decimal("600"), slabs=_AU_PAYG_SCALE1_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
        country="AU",
    )
    tds, trace = calculate_au_schedule6_annuity_withholding(ctx, Decimal("600"), Decimal("100"))
    assert tds == Decimal("90")
    assert trace["scale"] == "SCALE_1"


def test_au_schedule5_back_payment_averaging_method():
    # Same figures as this function's own sanity check: $500 weekly
    # regular gross (Scale 2, tax-free threshold claimed) withholds $21
    # alone. Averaging a $520 bonus over 52 weekly periods adds $10/week
    # -> $510 withholds $22 -> $1/week incremental * 52 = $52 total.
    ctx = PayrollContext(
        gross=Decimal("500"), basic=Decimal("500"), slabs=_AU_PAYG_SCALE2_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
        country="AU",
    )
    result = calculate_au_schedule5_back_payment_withholding(ctx, Decimal("500"), Decimal("520"))
    assert result["periods_per_year"] == 52
    assert result["averaged_amount"] == Decimal("10")
    assert result["withholding_without_payment"] == Decimal("21")
    assert result["withholding_with_averaged_payment"] == Decimal("22")
    assert result["total_withholding"] == Decimal("52")


def test_au_schedule5_zero_special_payment_yields_zero_withholding():
    ctx = PayrollContext(
        gross=Decimal("500"), basic=Decimal("500"), slabs=_AU_PAYG_SCALE2_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
        country="AU",
    )
    result = calculate_au_schedule5_back_payment_withholding(ctx, Decimal("500"), Decimal("0"))
    assert result["total_withholding"] == Decimal("0")


def test_au_schedule5_rejects_negative_special_payment():
    ctx = PayrollContext(
        gross=Decimal("500"), basic=Decimal("500"), slabs=_AU_PAYG_SCALE2_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
        country="AU",
    )
    with pytest.raises(ValueError):
        calculate_au_schedule5_back_payment_withholding(ctx, Decimal("500"), Decimal("-1"))


def test_au_schedule5_monthly_frequency_uses_12_periods():
    ctx = PayrollContext(
        gross=Decimal("500"), basic=Decimal("500"), slabs=_AU_PAYG_SCALE2_SLABS, pay_frequency="Monthly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
        country="AU",
    )
    result = calculate_au_schedule5_back_payment_withholding(ctx, Decimal("500"), Decimal("1200"))
    assert result["periods_per_year"] == 12
    assert result["averaged_amount"] == Decimal("100")


def test_au_schedule4_return_to_work_flat_32_percent_with_tfn():
    # $5,000 return-to-work payment, TFN on file -> flat 32%, rounded to
    # nearest dollar. 5000*32% = 1600 exactly.
    result = calculate_au_schedule4_return_to_work_withholding(Decimal("5000"), "PROVIDED", "RESIDENT")
    assert result == Decimal("1600")


def test_au_schedule4_return_to_work_no_tfn_resident_uses_scale4_rate():
    # No TFN, resident -> falls back to Schedule 1 Scale 4's own 47% rate,
    # not the 32% Schedule 4 rate. 5000*47% = 2350.
    result = calculate_au_schedule4_return_to_work_withholding(Decimal("5000"), "NOT_PROVIDED", "RESIDENT")
    assert result == Decimal("2350")


def test_au_schedule4_return_to_work_no_tfn_foreign_resident_uses_scale4_rate():
    # No TFN, foreign resident -> 45%. 5000*45% = 2250.
    result = calculate_au_schedule4_return_to_work_withholding(Decimal("5000"), "NOT_PROVIDED", "FOREIGN_RESIDENT")
    assert result == Decimal("2250")


def test_au_schedule4_return_to_work_applies_to_foreign_resident_too_with_tfn():
    # The 32% rate applies to residents AND foreign residents alike when
    # a TFN is on file -- must NOT silently apply a different rate.
    result = calculate_au_schedule4_return_to_work_withholding(Decimal("5000"), "PROVIDED", "FOREIGN_RESIDENT")
    assert result == Decimal("1600")


def test_au_schedule4_return_to_work_rounds_50_cents_up():
    # 1.5625 * 32% = 0.50 exactly -- NAT 1004's own rounding convention
    # (50 cents rounds UP, not to-even/down) must apply here too.
    result = calculate_au_schedule4_return_to_work_withholding(Decimal("1.5625"), "PROVIDED", "RESIDENT")
    assert result == Decimal("1")


# ── Australia: ATO Schedule 8 (NAT 3539) STSL coefficient-band engine ────

_AU_STSL_CLAIMED_SLABS = [
    Slab(Decimal("0"), Decimal("1337"), Decimal("0"), rule_type="AU_STSL_COEFFICIENT", filing_status="STSL_CLAIMED_OR_FOREIGN", flat_amount=Decimal("0")),
    Slab(Decimal("1337"), Decimal("2494"), Decimal("0.15"), rule_type="AU_STSL_COEFFICIENT", filing_status="STSL_CLAIMED_OR_FOREIGN", flat_amount=Decimal("200.5615")),
]


def test_australia_stsl_schedule8_claimed_threshold():
    # $6000/month HELP debt holder. x = floor(6000*3/13)+0.99 = 1384.99,
    # band [1337,2494): y = 0.15*1384.99 - 200.5615 = 7.187 -> $7 weekly,
    # converted back to Monthly (*13/3) = 30.33 -> $30.
    result = calc(
        "AU", 6000, {}, _AU_STSL_CLAIMED_SLABS,
        au_tax_free_threshold_claimed=True, au_residency_status="RESIDENT",
        study_loan_plan="AU_HELP", study_loan_balance=Decimal("5000"),
    )
    assert result.study_loan_deduction == Decimal("30")


def test_australia_stsl_schedule8_no_outstanding_loan_is_zero():
    result = calc("AU", 6000, {}, _AU_STSL_CLAIMED_SLABS, au_tax_free_threshold_claimed=True)
    assert result.study_loan_deduction == Decimal("0")


# ── Australia: Payday Super — YTD-based Maximum Contribution Base (§10) ──

def test_australia_sg_uses_real_ytd_when_wired():
    # Fallback MCB (unconfigured): 260280. Well under cap -> SG computed
    # directly on this period's qualifying earnings, no annualize/divide.
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 10000, rates, [], ytd_sg_qualifying_earnings_before=Decimal("50000"))
    assert result.employer_pension == Decimal("1150.00")
    assert result.ytd_sg_qualifying_earnings_after == Decimal("60000")


def test_australia_sg_capped_at_mcb_room_when_ytd_wired():
    # room = 270830 - 269000 = 1830; SG = 1830 * 11.5% = 210.45, not the
    # uncapped 10000 * 11.5% = 1150.00 — the MCB genuinely bites.
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 10000, rates, [], ytd_sg_qualifying_earnings_before=Decimal("269000"))
    assert result.employer_pension == Decimal("210.45")
    assert result.ytd_sg_qualifying_earnings_after == Decimal("279000")


def test_australia_sg_ytd_after_is_none_when_dormant():
    # No ytd_sg_qualifying_earnings_before wired -> dormant fallback path,
    # same pre-Phase-2 annualized-estimate behavior, and no YTD figure
    # reported (never a guessed 0).
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 10000, rates, [])
    assert result.ytd_sg_qualifying_earnings_after is None
    assert result.employer_pension > 0


# ── Australia: §11 PAYG/SG qualifying-earnings taxability matrix ────────

def test_australia_sg_taxability_matrix_excludes_marked_component():
    # basic == gross by default in this test helper (hra/special/overtime/
    # additional_compensation all 0), so excluding "basic" from SG/QE
    # zeroes the whole qualifying wage base.
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 5000, rates, [], au_taxability_rules={"sg_qualifying_earnings": {"basic": False}})
    assert result.employer_pension == Decimal("0")


def test_australia_sg_taxability_matrix_default_includes_everything():
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 5000, rates, [], au_taxability_rules={"sg_qualifying_earnings": {}})
    assert result.employer_pension > 0


# ── Australia: Special PAYG Schedules routing + real §13 caps (Phase 3) ──

def _au_ctx(rate_map=None):
    return PayrollContext(gross=Decimal("0"), basic=Decimal("0"), country="AU", rate_map=rate_map or {})


def test_au_special_payment_routing_matches_section9_table():
    # UNUSED_LEAVE -> SCHEDULE_7, not SCHEDULE_2 (fixed 2026-09-18): ATO's
    # current Schedule 2 is horticultural/shearing industry workers, an
    # unrelated payment type; unused leave on termination is Schedule 7
    # (NAT 3351) in current ATO numbering.
    assert resolve_au_special_payment_schedule("UNUSED_LEAVE") == "SCHEDULE_7"
    assert resolve_au_special_payment_schedule("ENTERTAINER") == "SCHEDULE_3"
    assert resolve_au_special_payment_schedule("RETURN_TO_WORK") == "SCHEDULE_4"
    assert resolve_au_special_payment_schedule("BACK_PAYMENT") == "SCHEDULE_5"
    assert resolve_au_special_payment_schedule("COMMISSION") == "SCHEDULE_5"
    assert resolve_au_special_payment_schedule("BONUS") == "SCHEDULE_5"
    assert resolve_au_special_payment_schedule("NON_RESIDENT_SPECIAL_CASE") == "SCHEDULE_6"
    assert resolve_au_special_payment_schedule("ETP") == "SCHEDULE_11"
    assert resolve_au_special_payment_schedule("SUPER_LUMP_SUM") == "SCHEDULE_12"
    assert resolve_au_special_payment_schedule("SUPER_INCOME_STREAM") == "SCHEDULE_13"


def test_au_special_payment_routing_rejects_unknown_type():
    with pytest.raises(ValueError):
        resolve_au_special_payment_schedule("NOT_A_REAL_TYPE")


def test_au_special_payment_withholding_never_guesses_an_amount():
    # No schedule has a real rate table in the source document yet — every
    # one must fail loudly, never silently fall back to ordinary Scale 1/2.
    for payment_type in ["UNUSED_LEAVE", "BONUS", "ETP", "SUPER_LUMP_SUM"]:
        with pytest.raises(AuScheduleNotYetImplementedError):
            calculate_au_special_payment_withholding(payment_type, Decimal("5000"))


def test_au_etp_cap_classification_within_life_cap():
    result = calculate_au_etp_cap_classification(_au_ctx(), Decimal("200000"), is_death_benefit=False)
    assert result == {
        "cap_type": "LIFE_BENEFIT", "cap_applied": Decimal("270000"),
        "amount_within_cap": Decimal("200000"), "amount_above_cap": Decimal("0"),
    }


def test_au_etp_cap_classification_above_life_cap():
    result = calculate_au_etp_cap_classification(_au_ctx(), Decimal("300000"), is_death_benefit=False)
    assert result["amount_within_cap"] == Decimal("270000")
    assert result["amount_above_cap"] == Decimal("30000")


def test_au_etp_cap_classification_uses_death_cap_when_flagged():
    rates = {"etp_death_cap": Rate("etp_death_cap", flat_amount=Decimal("270000"))}
    result = calculate_au_etp_cap_classification(_au_ctx(rates), Decimal("500000"), is_death_benefit=True)
    assert result["cap_type"] == "DEATH_BENEFIT"
    assert result["amount_above_cap"] == Decimal("230000")


def test_au_genuine_redundancy_tax_free_component_formula():
    # $13,598 + $6,801 * 5 complete years = $47,603.00
    result = calculate_au_genuine_redundancy_tax_free_component(_au_ctx(), 5)
    assert result == Decimal("47603.00")


def test_au_genuine_redundancy_zero_years_is_just_the_base():
    assert calculate_au_genuine_redundancy_tax_free_component(_au_ctx(), 0) == Decimal("13598.00")


def test_au_genuine_redundancy_rejects_negative_years():
    with pytest.raises(ValueError):
        calculate_au_genuine_redundancy_tax_free_component(_au_ctx(), -1)


# ── Australia: child support / garnishee (§19, Phase 5) ──────────────────

def test_au_statutory_deduction_fixed_amount_respects_protected_earnings():
    result = calculate_au_statutory_deduction(
        Decimal("1000"), "CHILD_SUPPORT_DEDUCTION_NOTICE",
        fixed_deduction_rate_pct=None, fixed_deduction_amount=Decimal("400"),
        protected_earnings_amount=Decimal("700"),
    )
    # headroom = 1000 - 700 = 300, capped below the order's own $400
    assert result == {"eligible": True, "reason": "", "deduction_amount": Decimal("300")}


def test_au_statutory_deduction_fixed_rate():
    result = calculate_au_statutory_deduction(
        Decimal("1000"), "CHILD_SUPPORT_DEDUCTION_NOTICE",
        fixed_deduction_rate_pct=Decimal("10"), fixed_deduction_amount=None,
        protected_earnings_amount=None,
    )
    assert result == {"eligible": True, "reason": "", "deduction_amount": Decimal("100.00")}


def test_au_statutory_deduction_section_72a_ignores_protected_earnings():
    # §19: "Allow order types where protected earnings does not apply."
    with_notice = calculate_au_statutory_deduction(
        Decimal("1000"), "SECTION_72A_NOTICE",
        fixed_deduction_rate_pct=None, fixed_deduction_amount=Decimal("900"),
        protected_earnings_amount=Decimal("700"),
    )
    assert with_notice["deduction_amount"] == Decimal("900")  # not capped to 300


def test_au_statutory_deduction_ineligible_without_any_rate_or_amount():
    result = calculate_au_statutory_deduction(
        Decimal("1000"), "CHILD_SUPPORT_DEDUCTION_NOTICE",
        fixed_deduction_rate_pct=None, fixed_deduction_amount=None, protected_earnings_amount=None,
    )
    assert result["eligible"] is False
    assert result["deduction_amount"] == Decimal("0")


def test_au_statutory_deductions_priority_ordering():
    # Order 1 (priority 1) takes $400 first; order 2 (priority 2) then
    # only has $600 of headroom left, not the full $1000.
    orders = [
        {"id": 1, "order_type": "CHILD_SUPPORT_DEDUCTION_NOTICE", "fixed_deduction_amount": Decimal("400")},
        {"id": 2, "order_type": "CHILD_SUPPORT_DEDUCTION_NOTICE", "fixed_deduction_amount": Decimal("800")},
    ]
    result = calculate_au_statutory_deductions(orders, Decimal("1000"))
    assert result["total_deduction"] == Decimal("1000.00")  # 400 + min(800, 600)
    assert result["orders"][0]["deduction_amount"] == Decimal("400")
    assert result["orders"][1]["deduction_amount"] == Decimal("600")


def test_australia_statutory_deductions_reduce_net_pay():
    # Wired into calculate()'s real per-payslip flow — unlike UK's own
    # court orders (deliberately left standalone), an AU order with its
    # own fixed amount is a genuine, automatic per-payslip deduction.
    orders = [{"id": 1, "order_type": "CHILD_SUPPORT_DEDUCTION_NOTICE", "fixed_deduction_amount": Decimal("500")}]
    ctx = PayrollContext(
        gross=Decimal("5000"), basic=Decimal("5000"), country="AU", rate_map={},
        slabs=[Slab(Decimal("0"), None, Decimal("0"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_1",
                    flat_amount=Decimal("0"))],      # a Schedule 1 band must exist (QA Bug 1)
        au_statutory_deduction_orders=orders, au_tfn_status="PROVIDED",
    )
    result = STRATEGY.calculate(ctx)
    assert result.au_statutory_deductions_total == Decimal("500.00")
    assert result.net_pay == Decimal("5000.00") - Decimal("500.00")


def test_australia_statutory_deductions_zero_without_orders():
    result = calc("AU", 5000, {}, [])
    assert result.au_statutory_deductions_total == Decimal("0")
    assert result.au_statutory_deductions_detail == []


# ── Australia: state/territory employer payroll tax (§14-18, Phase 4) ───
# All amounts below are ANNUAL wage totals fed in as a single "period" with
# ytd_before=0, so telescoping reduces to annual_fn(gross) exactly (since
# every formula is 0 at cumulative wages of 0) — isolating the annual
# formula itself from the incremental/telescoping mechanism, which gets
# its own dedicated test at the end of this section. `employer_payroll_tax`
# is an EMPLOYER-liability field, confirmed never folded into net pay.

def test_au_state_payroll_tax_zero_when_ytd_not_wired():
    result = calc("AU", 2000000, {}, [], work_state="NSW")
    assert result.employer_payroll_tax == Decimal("0")
    assert result.au_state_payroll_tax_ytd_remuneration_after is None


def test_au_state_payroll_tax_zero_for_unsupported_state():
    result = calc("AU", 2000000, {}, [], work_state="ZZ", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("0")


_AU_NSW_PAYROLL_TAX_SLABS = [
    Slab(Decimal("0"), Decimal("1200000"), Decimal("0")),
    Slab(Decimal("1200000"), None, Decimal("5.45")),
]


def test_au_state_payroll_tax_does_not_reduce_net_pay():
    # AU-D05: an employer-liability plane only — net pay must reflect
    # ordinary PAYG/SG/STSL/MLS alone, regardless of how large the
    # employer's own payroll-tax liability is.
    with_tax = calc(
        "AU", 2000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    without_tax = calc("AU", 2000000, {}, [], work_state="NSW")
    assert with_tax.employer_payroll_tax > 0
    assert with_tax.net_pay == without_tax.net_pay


def test_au_nsw_payroll_tax_flat_rate_above_threshold():
    result = calc(
        "AU", 2000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    assert result.employer_payroll_tax == Decimal("43600.00")
    assert result.au_state_payroll_tax_ytd_remuneration_after == Decimal("2000000")


def test_au_vic_payroll_tax_below_phase_out_full_deduction():
    result = calc("AU", 2000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("48500.00")  # (2m - 1m) * 4.85%


def test_au_vic_payroll_tax_within_phase_out_band():
    result = calc("AU", 4000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("169750.00")  # deduction tapered to 500,000


def test_au_vic_payroll_tax_above_phase_out_zero_deduction():
    result = calc("AU", 6000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("291000.00")  # 6m * 4.85%, no deduction


def test_au_vic_payroll_tax_regional_rate():
    result = calc(
        "AU", 4000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_payroll_tax_regional_status="REGIONAL",
    )
    assert result.employer_payroll_tax == Decimal("42437.50")  # same deduction, regional 1.2125% rate


def test_au_qld_payroll_tax_low_rate_with_taper():
    result = calc("AU", 2000000, {}, [], work_state="QLD", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("38000.00")


def test_au_qld_payroll_tax_high_rate_above_switch():
    result = calc("AU", 9000000, {}, [], work_state="QLD", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("435600.00")


def test_au_vic_national_surcharge_zero_without_national_wages_wired():
    # Same base case as test_au_vic_payroll_tax_below_phase_out_full_
    # deduction — no au_national_taxable_wages_ytd_before means the
    # surcharge accumulator isn't wired, must resolve to $0 surcharge,
    # never a guess.
    result = calc("AU", 2000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("48500.00")


def test_au_vic_national_surcharge_tier1():
    # SRO Victoria + QRO (both independently confirmed 2026-09-17): the
    # surcharge threshold is APPORTIONED by (VIC wages / national wages),
    # the same "wages-dependent apportioned threshold" shape the base VIC
    # tax already uses — see _au_apportioned_national_surcharge's own
    # docstring for why this isn't a flat rate. wages=2m, national
    # before=15m -> ratio=2/15; apportioned tier1=$1,333,333.33; tier1
    # band = 2m-1,333,333.33=666,666.67, taxed at 1.0% (VIC's combined
    # Mental Health + COVID-19 Debt rate) = $6,666.67. Base tax (2m
    # wages, unaffected) = $48,500; total = $55,166.67.
    result = calc(
        "AU", 2000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_national_taxable_wages_ytd_before=Decimal("15000000"),
    )
    assert result.employer_payroll_tax == Decimal("55166.67")


def test_au_vic_national_surcharge_tier2_stacks():
    # national before=150m -> ratio=2/150=1/75; apportioned tier1=
    # $133,333.33, tier2=$1,333,333.33. Tier1 band ($1,333,333.33-
    # $133,333.33=$1,200,000) taxed at 1.0%; tier2 band ($2m-
    # $1,333,333.33=$666,666.67) taxed at the COMBINED 2.0% ("so 2.0%
    # total in that top band" — the base 1.0% continues to apply there,
    # the additional 1.0% stacks on top of it, not replaces it). Total
    # surcharge = $12,000 + $13,333.33 = $25,333.33; + base $48,500.
    result = calc(
        "AU", 2000000, {}, [], work_state="VIC", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_national_taxable_wages_ytd_before=Decimal("150000000"),
    )
    assert result.employer_payroll_tax == Decimal("73833.33")


def test_au_qld_national_surcharge_tier1():
    # Same apportioned-threshold shape as VIC, QLD's own confirmed rates
    # (0.25% tier1 / +0.5% tier2). wages=2m, national before=15m ->
    # tier1 band = $666,666.67 at 0.25% = $1,666.67; base tax
    # (unaffected) = $38,000; total = $39,666.67.
    result = calc(
        "AU", 2000000, {}, [], work_state="QLD", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_national_taxable_wages_ytd_before=Decimal("15000000"),
    )
    assert result.employer_payroll_tax == Decimal("39666.67")


def test_au_qld_national_surcharge_tier2_stacks():
    # national before=150m -> tier1 band=$1,200,000 @ 0.25%=$3,000;
    # tier2 band=$666,666.67 @ the COMBINED 0.75% ("so 0.75% total in
    # that top band" — 0.25% base continues, 0.5% stacks on top)=$5,000.
    # Total surcharge=$8,000; + base $38,000 = $46,000 exactly.
    result = calc(
        "AU", 2000000, {}, [], work_state="QLD", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_national_taxable_wages_ytd_before=Decimal("150000000"),
    )
    assert result.employer_payroll_tax == Decimal("46000.00")


def test_au_wa_payroll_tax_taper():
    result = calc("AU", 2300000, {}, [], work_state="WA", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("82500.00")


def test_au_wa_payroll_tax_zero_deduction_at_upper_threshold():
    result = calc("AU", 7500000, {}, [], work_state="WA", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("412500.00")  # 7.5m * 5.5%, deduction fully tapered out


def test_au_nt_payroll_tax_standard_rate():
    result = calc("AU", 5000000, {}, [], work_state="NT", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("137500.00")


def test_au_nt_payroll_tax_high_rate_above_100m_group_wages():
    result = calc("AU", 150000000, {}, [], work_state="NT", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("9587500.00")


def test_au_sa_payroll_tax_below_threshold_is_zero():
    result = calc("AU", 1000000, {}, [], work_state="SA", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("0")


def test_au_sa_payroll_tax_above_upper_threshold_flat_rate():
    result = calc("AU", 2000000, {}, [], work_state="SA", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("99000.00")


def test_au_sa_payroll_tax_reduced_rate_band_computes_real_rate():
    # §17 SOURCE LOCK — RESOLVED 2026-09-17: RevenueSA's own published
    # structure gives a real, non-fabricated straight-line reduced rate
    # for $1.5m-$1.7m (see _au_sa_annual_payroll_tax's own docstring for
    # the independent worked-example cross-check). $1,600,000 sits
    # halfway through the band: 4.95% x (100,000/200,000) = 2.475%,
    # applied to total wages = $39,600.00. This test previously locked in
    # the OLD "no table exists, must raise/degrade to $0" contract — that
    # contract is now obsolete, not this test's replacement value.
    result = calc("AU", 1600000, {}, [], work_state="SA", au_state_payroll_tax_ytd_remuneration_before=Decimal("0"))
    assert result.employer_payroll_tax == Decimal("39600.00")
    assert result.au_state_payroll_tax_ytd_remuneration_after == Decimal("1600000")


def test_au_tas_payroll_tax_two_band_marginal_sum():
    tas_slabs = [
        Slab(Decimal("0"), Decimal("1250000"), Decimal("0")),
        Slab(Decimal("1250000"), Decimal("2000000"), Decimal("4")),
        Slab(Decimal("2000000"), None, Decimal("6.1")),
    ]
    result = calc(
        "AU", 3000000, {}, [], state_slabs=tas_slabs, work_state="TAS",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    assert result.employer_payroll_tax == Decimal("91000.00")


def test_au_act_payroll_tax_marginal_bands():
    act_slabs = [
        Slab(Decimal("0"), Decimal("1750000"), Decimal("0")),
        Slab(Decimal("1750000"), Decimal("20000000"), Decimal("6.75")),
        Slab(Decimal("20000000"), Decimal("50000000"), Decimal("6.85")),
        Slab(Decimal("50000000"), Decimal("100000000"), Decimal("7.35")),
        Slab(Decimal("100000000"), Decimal("150000000"), Decimal("7.85")),
        Slab(Decimal("150000000"), None, Decimal("8.75")),
    ]
    result = calc(
        "AU", 30000000, {}, [], state_slabs=act_slabs, work_state="ACT",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    assert result.employer_payroll_tax == Decimal("1916875.00")


def test_au_payroll_tax_telescopes_correctly_across_two_periods():
    # Same NSW config as above, but split into two $1,000,000 periods
    # instead of one $2,000,000 period — the SUM of both periods' amounts
    # must equal the single-period result exactly (43,600.00), proving
    # telescope_period_amount correctly handles the threshold being
    # crossed mid-year regardless of how many periods it takes.
    period1 = calc(
        "AU", 1000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    assert period1.employer_payroll_tax == Decimal("0")  # entirely within the untaxed band
    assert period1.au_state_payroll_tax_ytd_remuneration_after == Decimal("1000000")

    period2 = calc(
        "AU", 1000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=period1.au_state_payroll_tax_ytd_remuneration_after,
    )
    # This period straddles the $1.2m threshold: only $800,000 of it is
    # actually taxable (2,000,000 - 1,200,000).
    assert period2.employer_payroll_tax == Decimal("43600.00")
    assert period1.employer_payroll_tax + period2.employer_payroll_tax == Decimal("43600.00")


def test_au_workers_compensation_premium_zero_without_configured_profile():
    """§18: never a statutory default — no EmployerTaxProfile configured
    means zero premium, exactly like US SUI's own dormancy behavior."""
    result = calc("AU", 8000, {}, [])
    assert result.au_workers_compensation_premium == Decimal("0")


def test_au_workers_compensation_premium_computed_from_employer_tax_profile():
    """Once a real EmployerTaxProfile exists for this employer
    (component_code AU_WORKERS_COMP), the premium is computed directly
    from its agency-assigned rate — same resolution shape as US SUI
    (see engine/countries/us.py's own sui_profile handling), never a
    jurisdiction-wide default (§18's own 'why it is not a jurisdiction
    default' rule)."""
    profiles = {"AU_WORKERS_COMP": EmployerTaxProfileStub(employer_rate_pct=Decimal("2.5"))}
    result = calc("AU", 8000, {}, [], employer_tax_profiles=profiles, au_tfn_status="PROVIDED")
    assert result.au_workers_compensation_premium == Decimal("200.00")  # 8000 * 2.5%
    # Employer-liability-only (AU-D05) — with no other deductions
    # configured, total_deductions/net_pay must be entirely unaffected by
    # the premium above.
    assert result.total_deductions == Decimal("0")
    assert result.net_pay == Decimal("8000")


def test_au_payroll_tax_charity_exemption_suppresses_liability_to_zero():
    """§18 charity/public-benefit exemption: a flagged-exempt employer
    owes $0 state payroll tax even well above the NSW threshold, but the
    YTD wage accumulator keeps running underneath (so a later loss of
    exemption starts from the correct cumulative baseline, not zero)."""
    result = calc(
        "AU", 2000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_payroll_tax_charity_exempt=True,
    )
    assert result.employer_payroll_tax == Decimal("0")
    assert result.au_state_payroll_tax_ytd_remuneration_after == Decimal("2000000")


def test_au_payroll_tax_charity_exemption_off_computes_normally():
    """Same $2,000,000 NSW case as the standard telescoping test, with
    the exemption flag explicitly False — must produce the ordinary,
    non-exempt result unchanged."""
    result = calc(
        "AU", 2000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
        au_payroll_tax_charity_exempt=False,
    )
    assert result.employer_payroll_tax == Decimal("43600.00")


def test_au_calculation_trace_records_payg_band_and_coefficients():
    """§25 Calculation Trace — Minimum Audit Payload: the PAYG scale,
    weekly-equivalent x, and the exact coefficient band (a/b) used must
    be recoverable from the trace, matching the same figures the Scale 1
    weekly test above asserts against (500 -> x=500.99, band [371,515),
    a=0.179, b=0.1066)."""
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
    )
    trace = result.au_calculation_trace
    assert trace is not None
    payg = trace["payg"]
    assert payg["scale"] == "SCALE_1"
    assert payg["method"] == "COEFFICIENT_BAND"
    assert payg["band_configured"] is True
    # Trace values are JSON-safe (str), not raw Decimal — same "resolve_ok
    # stores str(v)" convention Germany's own CalculationTrace already
    # uses, since the underlying column is a JSON type that cannot
    # serialize Decimal directly.
    assert Decimal(payg["weekly_equivalent_x"]) == Decimal("500.99")
    assert Decimal(payg["coefficient_a"]) == Decimal("0.179")
    assert Decimal(payg["coefficient_b"]) == Decimal("0.1066")
    assert Decimal(payg["final_withholding"]) == Decimal("90")


def test_au_calculation_trace_records_no_stsl_obligation_and_an_unconfigured_band_blocks():
    """Was ..._records_unconfigured_band_...: an unconfigured Schedule 1 band no
    longer produces a $0 result with band_configured=False - it blocks (QA Bug 1)
    - so the "no obligation" sections are asserted with a configured band."""
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    with pytest.raises(MissingComplianceConfigurationError):
        STRATEGY.calculate(PayrollContext(
            gross=Decimal("500"), basic=Decimal("500"), country="AU", rate_map={}, slabs=[], pay_frequency="Weekly",
            au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False))
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
    )
    trace = result.au_calculation_trace
    assert trace["payg"]["band_configured"] is True
    assert trace["stsl"]["applicable"] is False
    assert trace["workers_compensation"]["configured"] is False
    assert trace["state_payroll_tax"]["applicable"] is False


def test_au_calculation_trace_records_state_payroll_tax_and_workers_comp():
    profiles = {"AU_WORKERS_COMP": EmployerTaxProfileStub(employer_rate_pct=Decimal("2.5"))}
    result = calc(
        "AU", 2000000, {}, [], state_slabs=_AU_NSW_PAYROLL_TAX_SLABS, work_state="NSW",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"), employer_tax_profiles=profiles,
    )
    trace = result.au_calculation_trace
    spt = trace["state_payroll_tax"]
    assert spt["applicable"] is True
    assert spt["charity_exempt"] is False
    assert Decimal(spt["employer_payroll_tax"]) == Decimal("43600.00")
    wc = trace["workers_compensation"]
    assert wc["configured"] is True
    assert Decimal(wc["employer_rate_pct"]) == Decimal("2.5")
    assert Decimal(wc["premium"]) == result.au_workers_compensation_premium


# ── Australia: §5 step 4 tax offsets (LITO/SAPTO) — Phase 10 2026-09-17,
# all 3 SAPTO categories resolved 2026-09-18 (production-readiness fix
# plan Tier 2.2) — real ATO-published 2026-27 figures, triangulated via
# web research (ato.gov.au itself blocks automated fetches) from multiple
# independent tax-advisory sources whose figures agree exactly and whose
# cumulative arithmetic checks out; entered as real canonical DB rows on
# the AU-2026-27-FED pack. See australia.py's own
# _calculate_au_income_tax_offset docstring.

_AU_LITO_SLABS = [
    Slab(Decimal("0"), Decimal("37500"), Decimal("0"), rule_type="AU_LITO_OFFSET", filing_status="LITO", flat_amount=Decimal("700")),
    Slab(Decimal("37500"), Decimal("45000"), Decimal("5"), rule_type="AU_LITO_OFFSET", filing_status="LITO", flat_amount=Decimal("700")),
    Slab(Decimal("45000"), Decimal("66667"), Decimal("1.5"), rule_type="AU_LITO_OFFSET", filing_status="LITO", flat_amount=Decimal("325")),
    Slab(Decimal("66667"), None, Decimal("0"), rule_type="AU_LITO_OFFSET", filing_status="LITO", flat_amount=Decimal("0")),
]
_AU_SAPTO_SINGLE_SLABS = [
    Slab(Decimal("0"), Decimal("36034"), Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="SINGLE", flat_amount=Decimal("2230")),
    Slab(Decimal("36034"), Decimal("53874"), Decimal("12.5"), rule_type="AU_SAPTO_OFFSET", filing_status="SINGLE", flat_amount=Decimal("2230")),
    Slab(Decimal("53874"), None, Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="SINGLE", flat_amount=Decimal("0")),
]
_AU_SAPTO_COUPLE_SLABS = [
    Slab(Decimal("0"), Decimal("31847"), Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="COUPLE", flat_amount=Decimal("1602")),
    Slab(Decimal("31847"), Decimal("44663"), Decimal("12.5"), rule_type="AU_SAPTO_OFFSET", filing_status="COUPLE", flat_amount=Decimal("1602")),
    Slab(Decimal("44663"), None, Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="COUPLE", flat_amount=Decimal("0")),
]
_AU_SAPTO_ILLNESS_SEPARATED_SLABS = [
    Slab(Decimal("0"), Decimal("34767"), Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="ILLNESS_SEPARATED_COUPLE", flat_amount=Decimal("2040")),
    Slab(Decimal("34767"), Decimal("51087"), Decimal("12.5"), rule_type="AU_SAPTO_OFFSET", filing_status="ILLNESS_SEPARATED_COUPLE", flat_amount=Decimal("2040")),
    Slab(Decimal("51087"), None, Decimal("0"), rule_type="AU_SAPTO_OFFSET", filing_status="ILLNESS_SEPARATED_COUPLE", flat_amount=Decimal("0")),
]


def test_au_lito_offset_reduces_payg_withholding():
    # Same Scale 1 weekly $500 case as test_australia_payg_schedule1_
    # scale1_weekly (tds=90 before any offset). Annual = 500*52=26,000,
    # within LITO band 1 (<=37,500) -> full $700 annual offset ->
    # period-equivalent (weekly, /52) = 13.46, subtracted from tds.
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS + _AU_LITO_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
    )
    trace = result.au_calculation_trace["tax_offsets"]
    assert Decimal(trace["lito_annual"]) == Decimal("700")
    assert Decimal(trace["period_offset"]) == Decimal("13.46")
    assert result.tds == Decimal("90") - Decimal("13.46")


def test_au_lito_offset_phases_out_in_band_two():
    # Monthly gross $3,200 -> annual 38,400 (within band 2, 37,500-
    # 45,000): 700 - 0.05*(38,400-37,500) = 700 - 45 = 655.
    result = calc("AU", 3200, {}, _AU_LITO_SLABS, au_residency_status="RESIDENT")
    trace = result.au_calculation_trace["tax_offsets"]
    assert Decimal(trace["lito_annual"]) == Decimal("655")


def test_au_lito_offset_zero_above_cutout():
    # Monthly gross $6,000 -> annual 72,000, above the $66,667 cutout.
    result = calc("AU", 6000, {}, _AU_LITO_SLABS, au_residency_status="RESIDENT")
    trace = result.au_calculation_trace["tax_offsets"]
    assert Decimal(trace["lito_annual"]) == Decimal("0")


def test_au_lito_offset_not_applied_for_foreign_resident():
    # Same income as the reducing-withholding test above, but foreign
    # resident -> LITO never applies (same "no tax-free threshold either"
    # rule Schedule 1 itself already encodes for foreign residents).
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS + _AU_LITO_SLABS + [
            Slab(Decimal("0"), None, Decimal("0"), rule_type="AU_PAYG_COEFFICIENT", filing_status="SCALE_3",
                 flat_amount=Decimal("0"))], pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="FOREIGN_RESIDENT",
    )
    trace = result.au_calculation_trace["tax_offsets"]
    assert Decimal(trace["lito_annual"]) == Decimal("0")


def test_au_sapto_single_offset_reduces_payg_withholding():
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS + _AU_SAPTO_SINGLE_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
        au_sapto_category="SINGLE",
    )
    trace = result.au_calculation_trace["tax_offsets"]
    # Annual 26,000 is within SAPTO single's own band 1 (<=36,034) -> full
    # $2,230 annual offset -> period-equivalent (weekly, /52) = 42.88,
    # subtracted from the same tds=90 base as the LITO test above.
    assert Decimal(trace["sapto_annual"]) == Decimal("2230")
    assert trace["sapto_category"] == "SINGLE"
    assert Decimal(trace["period_offset"]) == Decimal("42.88")
    assert result.tds == Decimal("90") - Decimal("42.88")


def test_au_sapto_couple_unconfigured_returns_zero_not_a_guess():
    # Genuinely no COUPLE rows in THIS test's own supplied slabs list
    # (only _AU_SAPTO_SINGLE_SLABS) — must resolve to $0, the same
    # "no band configured for this org's pack" contract as any other
    # unconfigured AU band, never an error and never a guessed number.
    # (Real COUPLE data now exists as canonical DB rows — see
    # test_au_sapto_couple_offset_reduces_payg_withholding below — this
    # test is about the dormancy-fallback mechanism, not that gap.)
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS + _AU_SAPTO_SINGLE_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
        au_sapto_category="COUPLE",
    )
    trace = result.au_calculation_trace["tax_offsets"]
    assert Decimal(trace["sapto_annual"]) == Decimal("0")


def test_au_sapto_couple_offset_reduces_payg_withholding():
    result = calc(
        "AU", 500, {}, _AU_PAYG_SCALE1_SLABS + _AU_SAPTO_COUPLE_SLABS, pay_frequency="Weekly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=False,
        au_sapto_category="COUPLE",
    )
    trace = result.au_calculation_trace["tax_offsets"]
    # Annual 26,000 is within COUPLE's own band 1 (<=31,847) -> full
    # $1,602 annual offset -> period-equivalent (weekly, /52) = 30.81.
    assert Decimal(trace["sapto_annual"]) == Decimal("1602")
    assert trace["sapto_category"] == "COUPLE"
    assert Decimal(trace["period_offset"]) == Decimal("30.81")
    assert result.tds == Decimal("90") - Decimal("30.81")


def test_au_sapto_illness_separated_couple_offset_phases_out():
    # Monthly gross $3,500 -> annual 42,000, within ILLNESS_SEPARATED_
    # COUPLE's phase-out band (34,767-51,087):
    # 2040 - 12.5%*(42,000-34,767) = 2040 - 904.125 = 1135.875.
    result = calc(
        "AU", 3500, {}, _AU_SAPTO_ILLNESS_SEPARATED_SLABS, au_residency_status="RESIDENT",
        au_sapto_category="ILLNESS_SEPARATED_COUPLE",
    )
    trace = result.au_calculation_trace["tax_offsets"]
    assert trace["sapto_category"] == "ILLNESS_SEPARATED_COUPLE"
    assert Decimal(trace["sapto_annual"]) == Decimal("1135.875")


def test_au_sa_reduced_rate_band_matches_revenuesa_worked_example():
    # RevenueSA's own worked example (Tiny Pty Ltd, $1,560,000 wages) ->
    # 1.48% rate. This formula predicts 4.95% x (60,000/200,000) =
    # 1.485%, which the worked example's own rounding matches.
    result = calc(
        "AU", 1560000, {}, [], state_slabs=[], work_state="SA",
        au_state_payroll_tax_ytd_remuneration_before=Decimal("0"),
    )
    expected = (Decimal("1560000") * Decimal("1.485") / Decimal("100")).quantize(Decimal("0.01"))
    assert result.employer_payroll_tax == expected


def test_australia_super_guarantee_capped_at_max_contribution_base():
    rates = {"super": Rate("super", employer_rate_pct=Decimal("11.50"))}
    result = calc("AU", 30000, rates, _FLAT_10_SLAB)  # annual 360,000 > 270,830 cap
    uncapped = Decimal("30000") * Decimal("11.50") / 100
    assert result.employer_pension < uncapped
    assert result.employer_pension == Decimal("2595.45")  # (270830 * 11.5% ) / 12


def test_germany_contribution_ceiling_without_a_record_is_the_published_value_for_the_year():
    """Skip-and-continue (2026-12-14): with no ceiling record the RV/ALV ceiling is the published value for the payroll
    year from germany/standard_values.py (2026: EUR 101,400/yr; 2027: EUR 106,200/yr) - never an old engine constant such
    as the former EUR 96,600."""
    from app.modules.payroll.engine.jurisdictions.germany import standard_values as std

    rates = {"pension": Rate("pension", employee_rate_pct=Decimal("9.30"), employer_rate_pct=Decimal("9.30"))}
    result = calc("DE", 10000, rates, _FLAT_10_SLAB)
    annual = std.ceiling("RV_ALV", None).annual_ceiling
    assert annual in (Decimal("101400.00"), Decimal("106200.00"))
    assert result.employee_pf == (annual / 12 * Decimal("0.093")).quantize(Decimal("0.01"))


def test_canada_cpp_exempts_basic_amount_and_caps_at_ympe_ei_caps_separately():
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.66"), employer_rate_pct=Decimal("2.32")),
    }
    result = calc("CA", 7000, rates, _FLAT_10_SLAB)  # annual 84,000 > both YMPE (74,600) and MIE (68,900)
    # CPP pensionable = min(84000, 74600) - 3500 = 71100 -> (71100*5.95%)/12
    assert result.social_security == Decimal("352.54")
    # EI insurable = min(84000, 68900) = 68900 -> (68900*1.66%)/12 — capped
    # independently of CPP's own (lower) cap.
    assert result.employee_esi == Decimal("95.31")


def test_canada_bpaf_flat_at_max_below_taper_threshold():
    # NI (60,000) <= the $181,440 low threshold -> flat BPAF max.
    assert _resolve_ca_bpaf(Decimal("60000"), {}) == Decimal("16452")


def test_canada_bpaf_tapers_linearly_between_thresholds():
    # NI (240,000) between the $181,440/$258,482 thresholds:
    # reduction = (240000-181440) * (16452-14829) / (258482-181440)
    assert _resolve_ca_bpaf(Decimal("240000"), {}) == Decimal("15218.35")


def test_canada_bpaf_flat_at_min_above_taper_threshold():
    # NI (300,000) >= the $258,482 high threshold -> flat BPAF min.
    assert _resolve_ca_bpaf(Decimal("300000"), {}) == Decimal("14829")


def test_canada_cea_credit_reduces_annual_tax_at_lowest_rate():
    # This test is about the legacy deduction method's own CEA-at-lowest-
    # rate mechanic specifically (see the comment below) - isolate it from
    # the credit method (on by default since Phase 1), which would apply
    # BPA as a credit at lowest_rate (14%) instead of a deduction at the
    # slab's own 10% rate, changing the expected figures below.
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
    }
    result = calc("CA", 5000, rates, _FLAT_10_SLAB)  # annual 60,000, BPAF flat at max (16,452)
    # taxable = 60000 - 16452 = 43548; tax_before_credits = 43548 * 10% = 4354.80
    # CEA credit = 1501 * 14% = 210.14; annual_tax = 4354.80 - 210.14 = 4144.66
    assert result.annual_tax == Decimal("4144.66")
    assert result.tds == Decimal("345.39")  # 4144.66 / 12


def test_canada_provincial_tax_zero_when_unconfigured():
    # No state_slabs configured for the resolved province (the situation
    # for every CA province today, until real data is seeded) -> the new
    # state_income_tax field stays exactly 0, federal tax is unaffected.
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="ON")
    assert result.state_income_tax == Decimal("0")
    assert result.federal_income_tax == result.tds


def test_canada_provincial_tax_added_on_top_of_federal():
    # Legacy-deduction-method math (see comments below) - isolate from the
    # credit method (on by default since Phase 1), which would apply both
    # federal and provincial BPA as credits at their own lowest_rate
    # instead of a deduction at the slab's own 10% rate.
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
    }
    provincial_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("10000"))}
    result = calc(
        "CA", 5000, rates, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_FLAT_10_SLAB, state_rate_map=provincial_rates,
    )
    # Federal: BPA=16452 (60000 NI <= threshold) -> taxable 43548 * 10% =
    # 4354.80, less CEA credit 210.14 = 4144.66 -> federal_income_tax 345.39
    assert result.federal_income_tax == Decimal("345.39")
    # Provincial: taxable = 60000 - 10000 (provincial_bpa) = 50000 * 10% =
    # 5000.00 -> state_income_tax 416.67
    assert result.state_income_tax == Decimal("416.67")
    assert result.tds == result.federal_income_tax + result.state_income_tax
    assert result.annual_tax == Decimal("9144.66")


def test_canada_quebec_provincial_tax_ignores_generic_provincial_bpa_key():
    # Quebec's provincial tax runs through its own dedicated path, not
    # the generic one — the generic "provincial_bpa" key must be
    # completely ignored for a Quebec employee, even if populated.
    state_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("10000"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    # "quebec_bpa" isn't set -> bpa resolves to 0, not the ignored 10000
    # -> taxable = 60000 * 10% = 6000.00 -> state_income_tax 500.00
    assert result.state_income_tax == Decimal("500.00")


def test_canada_quebec_provincial_tax_uses_quebec_bpa_key():
    state_rates = {"quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    # taxable = max(0, 60000 - 18952) = 41048 * 10% = 4104.80 -> 342.07/mo
    assert result.state_income_tax == Decimal("342.07")


def test_canada_quebec_worker_deduction_reduces_taxable_income():
    state_rates = {
        "quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952")),
        "qc_worker_deduction": Rate("qc_worker_deduction", flat_amount=Decimal("1450")),
    }
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    # taxable = max(0, 60000 - 18952 - 1450) = 39598 * 10% = 3959.80 -> 329.98/mo
    assert result.state_income_tax == Decimal("329.98")


def test_canada_quebec_worker_deduction_capped_by_income_not_negative():
    state_rates = {
        "quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952")),
        "qc_worker_deduction": Rate("qc_worker_deduction", flat_amount=Decimal("1450")),
    }
    # Annual gross (12000) below BPA alone — taxable must floor at 0,
    # never go negative from stacking BPA + worker deduction.
    result = calc(
        "CA", 1000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    assert result.state_income_tax == Decimal("0")


def test_canada_quebec_worker_deduction_absent_defaults_to_zero():
    state_rates = {"quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    # Same as test_canada_quebec_provincial_tax_uses_quebec_bpa_key —
    # unconfigured qc_worker_deduction must not change existing behavior.
    assert result.state_income_tax == Decimal("342.07")


# ── CRA credit method for BPA/BPAF (Phase 6 correctness fix) ────────────
# Dormant behind shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES (empty by
# default) — the legacy "deduct BPA from taxable income" path stays
# byte-for-byte unchanged everywhere above. These tests exercise
# _calculate_annual_tax_ca/_calculate_provincial_tax_ca/
# _calculate_quebec_provincial_tax directly (not via calc()'s monthly/
# annual round-trip) so the bracket arithmetic can be verified to the
# exact cent, matching CRA's real T4127 method.

_CA_FEDERAL_2026_SLABS = [
    Slab(Decimal("0"), Decimal("58523"), Decimal("14.00")),
    Slab(Decimal("58523"), Decimal("117045"), Decimal("20.50")),
    Slab(Decimal("117045"), Decimal("181440"), Decimal("26.00")),
    Slab(Decimal("181440"), Decimal("258482"), Decimal("29.00")),
    Slab(Decimal("258482"), None, Decimal("33.00")),
]


@pytest.fixture(autouse=True)
def _restore_ca_credit_method_switch():
    original_credit = set(shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES)
    original_dynamic_bpa = set(shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES)
    original_age_gated_cpp = set(shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES)
    original_cpp_split = set(shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES)
    original_k2_k3 = set(shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES)
    original_ei_multiplier = set(shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES)
    original_lsvcc = set(shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES)
    original_surtax = set(shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES)
    original_bc_reduction = set(shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES)
    original_ca_taxability_matrix = set(shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES)
    original_ca_assoc_group = set(shared._CA_ASSOCIATED_GROUP_ENABLED_COUNTRIES)
    original_ca_hsf_temp_exemption = set(shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES)
    original_ca_option2 = set(shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES)
    original_in_pf_ceiling = set(shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES)
    original_in_code_wages = set(shared._IN_CODE_WAGES_ENABLED_COUNTRIES)
    original_in_age_bands = set(shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES)
    original_us_state_tax = set(shared._US_STATE_TAX_ENABLED_STATES)
    original_us_state_program = set(shared._US_STATE_PROGRAM_ENABLED_STATES)
    yield
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.clear()
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.update(original_credit)
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.clear()
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.update(original_dynamic_bpa)
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.clear()
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.update(original_age_gated_cpp)
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.clear()
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.update(original_cpp_split)
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.clear()
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.update(original_k2_k3)
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.clear()
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.update(original_ei_multiplier)
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.clear()
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.update(original_lsvcc)
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.clear()
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.update(original_surtax)
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.clear()
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.update(original_bc_reduction)
    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.clear()
    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.update(original_ca_taxability_matrix)
    shared._CA_ASSOCIATED_GROUP_ENABLED_COUNTRIES.clear()
    shared._CA_ASSOCIATED_GROUP_ENABLED_COUNTRIES.update(original_ca_assoc_group)
    shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES.clear()
    shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES.update(original_ca_hsf_temp_exemption)
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.clear()
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.update(original_ca_option2)
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.clear()
    shared._IN_PF_WAGE_CEILING_ENABLED_COUNTRIES.update(original_in_pf_ceiling)
    shared._IN_CODE_WAGES_ENABLED_COUNTRIES.clear()
    shared._IN_CODE_WAGES_ENABLED_COUNTRIES.update(original_in_code_wages)
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.clear()
    shared._IN_OLD_REGIME_AGE_BANDS_ENABLED_COUNTRIES.update(original_in_age_bands)
    shared._US_STATE_TAX_ENABLED_STATES.clear()
    shared._US_STATE_TAX_ENABLED_STATES.update(original_us_state_tax)
    shared._US_STATE_PROGRAM_ENABLED_STATES.clear()
    shared._US_STATE_PROGRAM_ENABLED_STATES.update(original_us_state_program)


def test_lowest_bracket_rate_picks_the_lowest_starting_bracket():
    assert _canada._lowest_bracket_rate(_CA_FEDERAL_2026_SLABS) == Decimal("14.00")


def test_lowest_bracket_rate_zero_when_no_slabs():
    assert _canada._lowest_bracket_rate([]) == Decimal("0")


def test_federal_tax_legacy_and_credit_methods_agree_with_a_single_flat_bracket():
    # With only ONE bracket, there's no higher marginal rate for either
    # method to diverge into — deducting BPA first (legacy) or crediting
    # it at the (only) rate (credit method) must give the identical
    # result, proving the two methods are mathematically equivalent
    # exactly until a second bracket enters the picture (see the next
    # two tests, which use the real multi-bracket table).
    one_bracket = [Slab(Decimal("0"), None, Decimal("14.00"))]
    legacy = _canada._calculate_annual_tax_ca(Decimal("78523"), one_bracket, {})
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    credit = _canada._calculate_annual_tax_ca(Decimal("78523"), one_bracket, {})
    assert legacy == credit == Decimal("8479.80")  # (78523-16452)*14% - (1501*14%)


def test_federal_tax_legacy_method_understates_tax_once_income_crosses_a_bracket():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # simulate the legacy method (switch OFF)
    annual_gross = Decimal("78523")  # BPAF-reduced taxable (62,071) crosses into the 20.5% bracket
    legacy = _canada._calculate_annual_tax_ca(annual_gross, _CA_FEDERAL_2026_SLABS, {})
    # taxable = 78523 - 16452 = 62071; tax = 58523*14% + (62071-58523)*20.5%
    #         = 8193.22 + 727.34 = 8920.56; minus CEA (1501*14%=210.14) = 8710.42
    assert legacy == Decimal("8710.42")


def test_federal_tax_credit_method_matches_cra_t4127_formula_when_enabled():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    annual_gross = Decimal("78523")  # excess over $58,523 is a clean $20,000
    credit = _canada._calculate_annual_tax_ca(annual_gross, _CA_FEDERAL_2026_SLABS, {})
    # tax_before_credits = 58523*14% + 20000*20.5% = 8193.22 + 4100.00 = 12293.22
    # bpa_credit = 16452*14% = 2303.28; cea_credit = 1501*14% = 210.14
    # tax = 12293.22 - 2303.28 - 210.14 = 9779.80
    assert credit == Decimal("9779.80")
    # Confirms the two methods genuinely diverge once income crosses a
    # bracket — the legacy method (see the test above) computed only
    # 8710.42 for this same income, a $1,069.38/yr understatement.
    assert credit > Decimal("8710.42")


def test_federal_tax_credit_method_honors_td1_claim_amount_override():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    credit = _canada._calculate_annual_tax_ca(Decimal("78523"), _CA_FEDERAL_2026_SLABS, {}, td1_claim_amount=Decimal("0"))
    # bpa_credit = 0 -> tax = 12293.22 - 0 - 210.14 = 12083.08
    assert credit == Decimal("12083.08")


def test_provincial_tax_credit_method_uses_the_provinces_own_lowest_rate():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # start from the legacy method
    provincial_slabs = [
        Slab(Decimal("0"), Decimal("50000"), Decimal("10.00")),
        Slab(Decimal("50000"), None, Decimal("20.00")),
    ]
    state_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("12000"))}
    legacy = _canada._calculate_provincial_tax_ca(Decimal("70000"), "ON", provincial_slabs, state_rates)
    # legacy: taxable = 70000-12000 = 58000; tax = 50000*10% + 8000*20% = 5000+1600 = 6600.00
    assert legacy == Decimal("6600.00")

    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    credit = _canada._calculate_provincial_tax_ca(Decimal("70000"), "ON", provincial_slabs, state_rates)
    # credit: tax_before_credits = 50000*10% + 20000*20% = 5000+4000 = 9000.00
    # bpa_credit = 12000 * PROVINCE's OWN lowest rate (10%, not federal's 14%) = 1200.00
    # tax = 9000.00 - 1200.00 = 7800.00
    assert credit == Decimal("7800.00")


def test_provincial_tax_credit_method_still_zero_for_quebec():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(Decimal("70000"), "QC", _CA_FEDERAL_2026_SLABS, {})
    assert result == Decimal("0")


# ── Manitoba/Yukon dynamic BPA (Phase 6) ─────────────────────────────────
# Dormant behind shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES —
# both provinces keep reading the generic flat "provincial_bpa" row
# (same as every other province) until this is deliberately flipped.

_MB_BPA_RATES = {
    "mb_bpa_max": Rate(flat_amount=Decimal("15780")),
    "mb_bpa_ni_thresh_lo": Rate(flat_amount=Decimal("200000")),
    "mb_bpa_ni_thresh_hi": Rate(flat_amount=Decimal("400000")),
}


def test_mb_bpa_flat_at_max_below_taper_threshold():
    assert _canada._resolve_mb_bpa(Decimal("150000"), _MB_BPA_RATES) == Decimal("15780")


def test_mb_bpa_tapers_linearly_between_thresholds():
    # reduction = (300000-200000) * (15780/200000) = 7890.00
    assert _canada._resolve_mb_bpa(Decimal("300000"), _MB_BPA_RATES) == Decimal("7890.00")


def test_mb_bpa_floors_at_zero_at_and_above_high_threshold():
    assert _canada._resolve_mb_bpa(Decimal("400000"), _MB_BPA_RATES) == Decimal("0")
    assert _canada._resolve_mb_bpa(Decimal("450000"), _MB_BPA_RATES) == Decimal("0")


def test_mb_bpa_zero_when_not_configured():
    assert _canada._resolve_mb_bpa(Decimal("150000"), {}) == Decimal("0")


def test_provincial_tax_uses_dynamic_mb_bpa_when_enabled():
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(Decimal("300000"), "MB", _FLAT_10_SLAB, _MB_BPA_RATES)
    # taxable = 300000 - 7890.00 (tapered) = 292110.00 * 10% = 29211.00
    assert result == Decimal("29211.00")


def test_provincial_tax_mb_dormant_uses_flat_row_instead():
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    state_rates = {**_MB_BPA_RATES, "provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("10000"))}
    result = _canada._calculate_provincial_tax_ca(Decimal("300000"), "MB", _FLAT_10_SLAB, state_rates)
    # Switch is OFF -> flat 10,000 row used, NOT the tapered 7,890.00:
    # taxable = 300000 - 10000 = 290000 * 10% = 29000.00
    assert result == Decimal("29000.00")


def test_provincial_tax_uses_federal_bpaf_for_yukon_when_enabled():
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.add("CA")
    # NI (100,000) below the federal taper threshold -> flat federal max (16,452).
    result = _canada._calculate_provincial_tax_ca(Decimal("100000"), "YT", _FLAT_10_SLAB, {}, rate_map={})
    # taxable = 100000 - 16452 = 83548 * 10% = 8354.80
    assert result == Decimal("8354.80")


def test_provincial_tax_yt_dormant_uses_flat_row_instead():
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    state_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("12000"))}
    result = _canada._calculate_provincial_tax_ca(Decimal("100000"), "YT", _FLAT_10_SLAB, state_rates, rate_map={})
    # Switch is OFF -> flat 12,000 row used, NOT federal BPAF's 16,452:
    # taxable = 100000 - 12000 = 88000 * 10% = 8800.00
    assert result == Decimal("8800.00")


def test_provincial_tax_td1_override_still_wins_over_dynamic_mb_bpa():
    shared._CA_DYNAMIC_PROVINCIAL_BPA_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(
        Decimal("300000"), "MB", _FLAT_10_SLAB, _MB_BPA_RATES, provincial_td1_claim_amount=Decimal("5000"),
    )
    # An employee's own filed provincial TD1 claim amount overrides the
    # dynamic formula entirely: taxable = 300000-5000 = 295000 * 10% = 29500.00
    assert result == Decimal("29500.00")


# ── BC basic tax reduction (§9, "balance" item) ──────────────────────────
# Dormant behind shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES. Disclosed
# simplification: flat, non-phased-out, using the doc's single annual
# $690 figure (see canada.py's own comment for why H1's $575/H2's $805
# aren't separately resolvable today).

_BC_REDUCTION_RATES = {
    "provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("12000")),
    "bc_basic_tax_reduction": Rate("bc_basic_tax_reduction", flat_amount=Decimal("690")),
}


def test_bc_tax_reduction_dormant_by_default():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    result = _canada._calculate_provincial_tax_ca(Decimal("70000"), "BC", _FLAT_10_SLAB, _BC_REDUCTION_RATES)
    # taxable = 70000-12000 = 58000 * 10% = 5800.00 — reduction NOT applied
    assert result == Decimal("5800.00")


def test_bc_tax_reduction_applies_when_enabled_legacy_method():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(Decimal("70000"), "BC", _FLAT_10_SLAB, _BC_REDUCTION_RATES)
    assert result == Decimal("5110.00")  # 5800.00 - 690.00


def test_bc_tax_reduction_applies_when_enabled_credit_method():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.add("CA")
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(Decimal("70000"), "BC", _FLAT_10_SLAB, _BC_REDUCTION_RATES)
    # tax_before_credits = 70000*10% = 7000.00; bpa_credit = 12000*10% = 1200.00
    # 7000.00 - 1200.00 - 690.00 = 5110.00 (matches legacy — single flat bracket)
    assert result == Decimal("5110.00")


def test_bc_tax_reduction_floors_at_zero_not_negative():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(
        Decimal("1000"), "BC", _FLAT_10_SLAB, {"bc_basic_tax_reduction": Rate(flat_amount=Decimal("690"))},
    )
    # tax_before = 1000*10% = 100.00; 100.00 - 690.00 would be negative -> 0
    assert result == Decimal("0")


def test_bc_tax_reduction_does_not_apply_to_other_provinces():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(Decimal("70000"), "ON", _FLAT_10_SLAB, _BC_REDUCTION_RATES)
    # Same rate_map (including a bc_basic_tax_reduction row) but work_state="ON" -> ignored.
    assert result == Decimal("5800.00")


def test_bc_tax_reduction_zero_when_not_configured():
    shared._CA_BC_TAX_REDUCTION_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_provincial_tax_ca(
        Decimal("70000"), "BC", _FLAT_10_SLAB, {"provincial_bpa": Rate(flat_amount=Decimal("12000"))},
    )
    assert result == Decimal("5800.00")  # no bc_basic_tax_reduction row -> 0 reduction


def test_quebec_tax_credit_method_keeps_worker_deduction_as_income_deduction():
    qc_slabs = [
        Slab(Decimal("0"), Decimal("54345"), Decimal("14.00")),
        Slab(Decimal("54345"), None, Decimal("19.00")),
    ]
    state_rates = {
        "quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952")),
        "qc_worker_deduction": Rate("qc_worker_deduction", flat_amount=Decimal("1450")),
    }
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    credit = _canada._calculate_quebec_provincial_tax(Decimal("70000"), qc_slabs, state_rates)
    # worker_deduction STAYS a deduction: taxable = 70000-1450 = 68550
    # tax_before_credits = 54345*14% + (68550-54345)*19% = 7608.30 + 2698.95 = 10307.25
    # bpa_credit = 18952 * 14% (Quebec's own lowest rate) = 2653.28
    # tax = 10307.25 - 2653.28 = 7653.97
    assert credit == Decimal("7653.97")


def test_calc_level_credit_method_switch_flows_through_to_tds():
    """End-to-end confirmation that the switch actually reaches
    StandardStrategy.calculate() -> canada.calculate() -> tds, not just
    the unit-level functions tested directly above."""
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # start from the legacy method
    legacy = calc("CA", Decimal("78523") / 12, {}, _CA_FEDERAL_2026_SLABS)
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    credit = calc("CA", Decimal("78523") / 12, {}, _CA_FEDERAL_2026_SLABS)
    assert credit.tds > legacy.tds


# ── Federal K2/K3 credits — CPP/EI premiums withheld this period ────────
# (§7's "T3 = (R×A) − K − K1 − K2 − K3 − K4"). Only meaningful within the
# credit method above; gated on its OWN switch since it's a genuinely
# NEW credit, not a correction of an existing one.

def test_federal_k2_k3_credit_dormant_even_with_credit_method_on():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")  # simulate K2/K3's own switch OFF
    result = _canada._calculate_annual_tax_ca(
        Decimal("58523"), _CA_FEDERAL_2026_SLABS, {},
        period_cpp_contribution=Decimal("300"), period_ei_contribution=Decimal("100"),
    )
    # tax_before_credits = 58523*14% = 8193.22; bpa_credit = 16452*14% = 2303.28
    # cea_credit = 1501*14% = 210.14 -> 8193.22-2303.28-210.14 = 5679.80
    # K2/K3 switch OFF -> the passed-in CPP/EI amounts are ignored entirely.
    assert result == Decimal("5679.80")


def test_federal_k2_k3_credit_reduces_tax_when_both_switches_enabled():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_annual_tax_ca(
        Decimal("58523"), _CA_FEDERAL_2026_SLABS, {},
        period_cpp_contribution=Decimal("300"), period_ei_contribution=Decimal("100"),
    )
    # k2_k3_credit = (300+100) * 12 * 14% = 672.00 -> 5679.80 - 672.00 = 5007.80
    assert result == Decimal("5007.80")


def test_federal_k2_k3_credit_inert_under_legacy_deduction_method():
    # Credit method itself is OFF -> K2/K3's own switch has nothing to
    # hook into; the legacy path never even looks at the CPP/EI amounts.
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = _canada._calculate_annual_tax_ca(
        Decimal("58523"), _CA_FEDERAL_2026_SLABS, {},
        period_cpp_contribution=Decimal("300"), period_ei_contribution=Decimal("100"),
    )
    assert result == Decimal("5679.80")  # unchanged legacy figure


def test_calc_level_k2_k3_credit_flows_through_to_tds():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")  # simulate K2/K3's own switch OFF
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
    }
    without_k2_k3 = calc("CA", 5000, rates, _CA_FEDERAL_2026_SLABS)
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.add("CA")
    with_k2_k3 = calc("CA", 5000, rates, _CA_FEDERAL_2026_SLABS)
    assert with_k2_k3.tds < without_k2_k3.tds


# ── Labour-sponsored funds credit (LCF, §6, Phase 8) ─────────────────────
# Dormant behind shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES — already a
# direct dollar credit by statute, so it applies identically under both
# the legacy and credit-method tax paths (no dependency between the two
# switches). gross=5000/mo on _FLAT_10_SLAB reproduces the exact
# baseline from test_canada_cea_credit_reduces_annual_tax_at_lowest_rate
# (annual_tax 4144.66) so the credit's effect is isolated and obvious.

def test_lsvcc_credit_dormant_by_default():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, lsvcc_investment_amount=Decimal("5000"))
    assert result.annual_tax == Decimal("4144.66")  # unaffected by switch being off


def test_lsvcc_credit_capped_at_750():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, lsvcc_investment_amount=Decimal("5000"))
    # 5000*15% = 750, already at the cap -> annual_tax = 4144.66 - 750.00
    assert result.annual_tax == Decimal("3394.66")


def test_lsvcc_credit_below_cap_uses_15_pct():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, lsvcc_investment_amount=Decimal("2000"))
    # 2000*15% = 300.00 (under the $750 cap) -> 4144.66 - 300.00
    assert result.annual_tax == Decimal("3844.66")


def test_lsvcc_credit_zero_when_no_investment_declared():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB)
    assert result.annual_tax == Decimal("4144.66")


def test_lsvcc_credit_applies_under_credit_method_too():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.add("CA")
    shared._CA_LSVCC_CREDIT_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, lsvcc_investment_amount=Decimal("5000"))
    # tax_before_credits (credit method, single flat bracket) = 60000*10% = 6000.00
    # bpa_credit = 16452*14% = 2303.28; cea_credit = 1501*14% = 210.14; lsvcc = 750.00
    assert result.annual_tax == Decimal("2736.58")


# ── Beyond-province/outside-Canada surtax (§6/§7, Phase 8) ──────────────
# Dormant behind shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES —
# applies only to a "XP" work_state employee (ZP-TAX-CA-2026-001 §3's
# CA-XP code), the same formula slot the Quebec abatement uses, just an
# increase instead of a reduction.

def test_beyond_province_surtax_dormant_by_default():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="XP")
    assert result.annual_tax == Decimal("4144.66")  # unaffected by switch being off


def test_beyond_province_surtax_increases_federal_tax_by_48_pct():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="XP")
    # 4144.66 * 148% = 6134.0968 -> 6134.10
    assert result.annual_tax == Decimal("6134.10")
    assert result.state_income_tax == Decimal("0")  # no province to tax


def test_beyond_province_surtax_does_not_apply_to_a_normal_province():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="ON")
    assert result.annual_tax == Decimal("4144.66")  # only "XP" triggers the surtax


def test_beyond_province_surtax_and_quebec_abatement_are_mutually_exclusive():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    shared._CA_BEYOND_PROVINCE_SURTAX_ENABLED_COUNTRIES.add("CA")
    # is_quebec branch wins even if the surtax switch is also on — the
    # two adjustments occupy the same formula slot and are for disjoint
    # jurisdictions, never both true for the same employee in practice.
    # Confirms the surtax switch doesn't leak into Quebec's own (already
    # pre-existing, Phase 2) federal-abatement branch: still exactly the
    # abated figure, not the surtaxed one.
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC")
    # qc_fed_abatement unconfigured -> falls back to 16.5%: 4144.66 * 83.5% = 3460.79
    assert result.annual_tax == Decimal("3460.79")


# ── EI/QPIP employer 1.4x-default premium (§11, Phase 7) ────────────────
# Dormant behind shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES —
# gross=5000/mo keeps annual (60,000) comfortably under the default MIE
# (68,900) so period_insurable is a clean 5,000.00, isolating the rate
# logic from any cap-related rounding.

def test_ei_employer_rate_dormant_by_default_uses_configured_row():
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    rates = {"ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("3.00"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB)
    assert result.employee_esi == Decimal("81.50")    # 5000 * 1.63%
    assert result.employer_esi == Decimal("150.00")   # 5000 * 3.00% (the configured row, NOT 1.4x)


def test_ei_employer_rate_defaults_to_1_4x_employee_rate_when_enabled():
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.add("CA")
    # employer_rate_pct=3.00 is deliberately inconsistent with 1.4x —
    # proving the switch IGNORES it entirely once enabled.
    rates = {"ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("3.00"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB)
    assert result.employee_esi == Decimal("81.50")    # unaffected — always the employee's own rate
    assert result.employer_esi == Decimal("114.10")   # 5000 * (1.63 * 1.4)% = 5000 * 2.282%


def test_ei_employer_rate_reduced_authorization_overrides_1_4x_default():
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.add("CA")
    rates = {"ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("3.00"))}
    profiles = {"EI_REDUCED": EmployerTaxProfileStub(employer_rate_pct=Decimal("1.00"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB, employer_tax_profiles=profiles)
    assert result.employer_esi == Decimal("50.00")  # 5000 * 1.00% (the reduced-rate authorization)


def test_qpip_employer_rate_also_defaults_to_1_4x_when_enabled():
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.add("CA")
    state_rates = {
        "qpip": Rate("qpip", employee_rate_pct=Decimal("1.30"), employer_rate_pct=Decimal("3.00")),
        "qpip_mie": Rate("qpip_mie", flat_amount=Decimal("103000")),
    }
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates)
    assert result.employer_esi == Decimal("91.00")  # 5000 * (1.30 * 1.4)% = 5000 * 1.82%


def test_ei_employer_rate_multiplier_zero_when_ei_not_configured():
    shared._CA_EI_EMPLOYER_MULTIPLIER_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 5000, {}, _FLAT_10_SLAB)
    assert result.employer_esi == Decimal("0")


def test_canada_quebec_uses_qpp_instead_of_cpp():
    cpp_rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    state_rates = {"qpp": Rate("qpp", employee_rate_pct=Decimal("6.30"), employer_rate_pct=Decimal("6.30"))}
    result = calc("CA", 5000, cpp_rates, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates)
    # annual 60000 <= YMPE (74600); pensionable = 60000 - 3500 = 56500.
    # QPP's 6.30% must apply, NOT CPP's 5.95% from rate_map: 56500*6.30%
    # = 3559.50 -> /12 = 296.625 -> 296.63.
    assert result.social_security == Decimal("296.63")
    assert result.employer_social_security == Decimal("296.63")


def test_canada_non_quebec_still_uses_cpp_not_qpp():
    cpp_rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    state_rates = {"qpp": Rate("qpp", employee_rate_pct=Decimal("6.30"), employer_rate_pct=Decimal("6.30"))}
    result = calc("CA", 5000, cpp_rates, _FLAT_10_SLAB, work_state="ON", state_rate_map=state_rates)
    # A stray "qpp" row in state_rate_map must never leak into a non-QC
    # calculation: 56500*5.95%/12 = 3361.75/12 = 280.1458 -> 280.15.
    assert result.social_security == Decimal("280.15")


def test_canada_quebec_uses_qpip_instead_of_ei():
    ei_rates = {"ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282"))}
    state_rates = {
        "qpip": Rate("qpip", employee_rate_pct=Decimal("0.430"), employer_rate_pct=Decimal("0.602")),
        "qpip_mie": Rate("qpip_mie", flat_amount=Decimal("103000")),
    }
    result = calc("CA", 5000, ei_rates, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates)
    # annual 60000 < QPIP MIE (103000) -> insurable = 60000.
    # QPIP must apply, NOT EI's rates from rate_map:
    # employee 60000*0.430%/12 = 21.50; employer 60000*0.602%/12 = 30.10.
    assert result.employee_esi == Decimal("21.50")
    assert result.employer_esi == Decimal("30.10")


def test_canada_quebec_qpip_zero_when_cap_not_configured():
    # Rate alone isn't enough — QPIP requires both its rate AND its MIE
    # cap configured before computing anything, never inferring one.
    state_rates = {"qpip": Rate("qpip", employee_rate_pct=Decimal("0.430"), employer_rate_pct=Decimal("0.602"))}
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates)
    assert result.employee_esi == Decimal("0")
    assert result.employer_esi == Decimal("0")


def test_canada_quebec_federal_abatement_reduces_federal_tax():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    result_qc = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC")
    result_on = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="ON")
    assert result_qc.federal_income_tax < result_on.federal_income_tax
    # Pre-abatement annual federal tax is 4144.66 (same inputs as the CEA
    # credit test above); 16.5% abatement -> 4144.66*0.835 = 3460.7911
    # -> 3460.79 -> /12 = 288.40.
    assert result_qc.federal_income_tax == Decimal("288.40")
    assert result_on.federal_income_tax == Decimal("345.39")


def test_canada_territorial_payroll_tax_nwt():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    state_rates = {"nwt_payroll_tax": Rate("nwt_payroll_tax", employee_rate_pct=Decimal("2"))}
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="NT", state_rate_map=state_rates)
    # annual 60000 * 2% / 12 = 100.00
    assert result.local_tax == Decimal("100.00")
    # Must be folded into tds (and therefore net_pay) — not left orphaned.
    assert result.tds == result.federal_income_tax + result.local_tax
    assert result.net_pay == Decimal("4554.61")  # 5000 - (345.39 + 100.00)


def test_canada_territorial_payroll_tax_nunavut():
    state_rates = {"nu_payroll_tax": Rate("nu_payroll_tax", employee_rate_pct=Decimal("2"))}
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="NU", state_rate_map=state_rates)
    assert result.local_tax == Decimal("100.00")


def test_canada_territorial_payroll_tax_zero_outside_territories():
    # A stray nwt_payroll_tax row must never leak into a non-territory
    # province's calculation.
    state_rates = {"nwt_payroll_tax": Rate("nwt_payroll_tax", employee_rate_pct=Decimal("2"))}
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="ON", state_rate_map=state_rates)
    assert result.local_tax == Decimal("0")


def test_canada_wcb_employer_levy_via_employer_tax_profile():
    profiles = {"WCB": EmployerTaxProfileStub(taxable_wage_base=Decimal("50000"), employer_rate_pct=Decimal("2.5"))}
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, employer_tax_profiles=profiles)
    # annual 60000 capped at wage base 50000 -> 50000 * 2.5% / 12 = 104.17
    assert result.employer_sui == Decimal("104.17")


def test_canada_wcb_zero_when_no_profile_configured():
    result = calc("CA", 5000, {}, _FLAT_10_SLAB)
    assert result.employer_sui == Decimal("0")


def test_canada_td1_claim_amount_overrides_dynamic_bpaf():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, td1_claim_amount=Decimal("20000"))
    # taxable = 60000 - 20000 (TD1, not the default 16452 BPAF) = 40000
    # * 10% = 4000.00, less CEA credit 210.14 = 3789.86 -> /12 = 315.82
    assert result.federal_income_tax == Decimal("315.82")


def test_canada_td1_claim_amount_zero_is_honored_not_treated_as_unset():
    # An employee who explicitly claims $0 must get $0 BPA, not silently
    # fall back to the dynamic default — only a real TD1 of None means
    # "no TD1 on file."
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, td1_claim_amount=Decimal("0"))
    # taxable = 60000 - 0 = 60000 * 10% = 6000.00, less CEA 210.14 =
    # 5789.86 -> /12 = 482.49
    assert result.federal_income_tax == Decimal("482.49")


def test_canada_no_td1_falls_back_to_dynamic_bpaf():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    result_no_td1 = calc("CA", 5000, {}, _FLAT_10_SLAB, td1_claim_amount=None)
    result_default = calc("CA", 5000, {}, _FLAT_10_SLAB)
    assert result_no_td1.federal_income_tax == result_default.federal_income_tax == Decimal("345.39")


# ── ZP-TAX-CA-2026-001 §18: provincial TD1 / Quebec TP-1015.3-V overrides ──

def test_canada_provincial_td1_claim_amount_overrides_provincial_bpa():
    provincial_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("12989"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_FLAT_10_SLAB, state_rate_map=provincial_rates,
        provincial_td1_claim_amount=Decimal("15000"),
    )
    # taxable = 60000 - 15000 (TD1, not the configured 12989 BPA) = 45000
    # * 10% = 4500.00 -> /12 = 375.00
    assert result.state_income_tax == Decimal("375.00")


def test_canada_provincial_td1_claim_amount_zero_is_honored():
    provincial_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("12989"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_FLAT_10_SLAB, state_rate_map=provincial_rates,
        provincial_td1_claim_amount=Decimal("0"),
    )
    # taxable = 60000 - 0 = 60000 * 10% = 6000.00 -> /12 = 500.00
    assert result.state_income_tax == Decimal("500.00")


def test_canada_no_provincial_td1_falls_back_to_provincial_bpa():
    provincial_rates = {"provincial_bpa": Rate("provincial_bpa", flat_amount=Decimal("10000"))}
    result_no_td1 = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_FLAT_10_SLAB, state_rate_map=provincial_rates, provincial_td1_claim_amount=None,
    )
    result_default = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_FLAT_10_SLAB, state_rate_map=provincial_rates,
    )
    assert result_no_td1.state_income_tax == result_default.state_income_tax == Decimal("416.67")


def test_canada_qc_tp1015_claim_amount_overrides_quebec_bpa():
    state_rates = {"quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952"))}
    result = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
        qc_tp1015_claim_amount=Decimal("10000"),
    )
    # taxable = 60000 - 10000 (TP-1015.3-V, not the configured 18952 BPA)
    # = 50000 * 10% = 5000.00 -> /12 = 416.67
    assert result.state_income_tax == Decimal("416.67")


def test_canada_no_qc_tp1015_falls_back_to_quebec_bpa():
    state_rates = {"quebec_bpa": Rate("quebec_bpa", flat_amount=Decimal("18952"))}
    result_no_claim = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates, qc_tp1015_claim_amount=None,
    )
    result_default = calc(
        "CA", 5000, {}, _FLAT_10_SLAB, work_state="QC",
        state_slabs=_FLAT_10_SLAB, state_rate_map=state_rates,
    )
    assert result_no_claim.state_income_tax == result_default.state_income_tax == Decimal("342.07")


def test_canada_td1_additional_tax_added_to_tds():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, td1_additional_tax=Decimal("50"))
    # 345.39 (federal, unchanged from the plain default-BPAF test) + 50
    # flat additional withholding, never touching the statutory base.
    assert result.tds == Decimal("395.39")
    assert result.federal_income_tax == Decimal("345.39")


def test_canada_td1_additional_tax_zero_when_unset():
    shared._CA_CREDIT_METHOD_ENABLED_COUNTRIES.discard("CA")  # isolate from Phase 1's credit-method default
    result = calc("CA", 5000, {}, _FLAT_10_SLAB)
    assert result.tds == Decimal("345.39")


def test_canada_cpt30_stopped_suppresses_cpp_and_cpp2():
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED")
    assert result.social_security == Decimal("0")
    assert result.employer_social_security == Decimal("0")
    assert result.cpp2 == Decimal("0")
    assert result.employer_cpp2 == Decimal("0")


def test_canada_cpt30_active_does_not_suppress_cpp():
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="ACTIVE")
    assert result.social_security > Decimal("0")


# ── CPT30 effective-dating (AC-16: "election status is effective-dated") ──

def test_canada_cpt30_stopped_is_effective_dated_not_yet_in_effect():
    from datetime import date as _date
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc(
        "CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED",
        cpp_election_effective_date=_date(2026, 8, 1), pay_date=_date(2026, 6, 30),
    )
    # Election filed for August, but this pay date is June -> CPP still applies.
    assert result.social_security > Decimal("0")


def test_canada_cpt30_stopped_applies_once_effective_date_reached():
    from datetime import date as _date
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc(
        "CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED",
        cpp_election_effective_date=_date(2026, 8, 1), pay_date=_date(2026, 8, 31),
    )
    assert result.social_security == Decimal("0")


def test_canada_cpt30_stopped_with_no_effective_date_applies_immediately():
    # Backward compatibility: an employee with no cpp_election_effective_date
    # set (every employee before this field existed) is unaffected.
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED")
    assert result.social_security == Decimal("0")


def test_canada_cpt30_stopped_does_not_affect_ei():
    # CPT30 is a CPP/QPP-specific election — EI must be untouched.
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
    }
    result = calc("CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED")
    assert result.social_security == Decimal("0")
    assert result.employee_esi > Decimal("0")


def test_canada_cpp2_employer_side_computed_from_own_rate():
    # $8,000/month = $96,000/year, crosses YMPE ($74,600) and sits inside
    # the CPP2 corridor up to YAMPE ($85,000) -> full $10,400 corridor.
    # Employee and employer rates configured independently (rate_pair),
    # matching how CPP's own first-tier rate is already split.
    rates = {"cpp2_rate": Rate("cpp2_rate", employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("4.00"))}
    result = calc("CA", 8000, rates, _FLAT_10_SLAB)
    assert result.cpp2 == Decimal("34.67")           # 10400 * 4% / 12
    assert result.employer_cpp2 == Decimal("34.67")


def test_canada_cpp2_employee_and_employer_rates_resolved_independently():
    rates = {"cpp2_rate": Rate("cpp2_rate", employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("3.50"))}
    result = calc("CA", 8000, rates, _FLAT_10_SLAB)
    assert result.cpp2 == Decimal("34.67")            # 10400 * 4.00% / 12
    assert result.employer_cpp2 == Decimal("30.33")   # 10400 * 3.50% / 12


def test_canada_cpp2_employer_side_never_reduces_net_pay():
    # employer_cpp2 is an employer-side contribution, not an employee
    # deduction — engine/standard.py's total_employee_deductions must
    # never include it (mirrors employer_social_security's own contract).
    # Two very different employer rates, same employee rate: net_pay must
    # be identical regardless, since only the employee side can affect it.
    rates_low = {"cpp2_rate": Rate("cpp2_rate", employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("4.00"))}
    rates_high = {"cpp2_rate": Rate("cpp2_rate", employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("20.00"))}
    result_low = calc("CA", 8000, rates_low, _FLAT_10_SLAB)
    result_high = calc("CA", 8000, rates_high, _FLAT_10_SLAB)
    assert result_low.net_pay == result_high.net_pay
    assert result_low.cpp2 == result_high.cpp2 == Decimal("34.67")
    assert result_low.employer_cpp2 == Decimal("34.67")
    assert result_high.employer_cpp2 == Decimal("173.33")  # 10400 * 20% / 12


# ── Canada CPP/CPP2/EI real YTD accumulator (ctx.ytd_* fields) ──────────
# Gated in production behind engine/countries/shared.py's
# _YTD_ACCUMULATOR_ENABLED_COUNTRIES ("CA" added 2026-09-18, production-
# readiness fix plan — see test_ca_ytd_accumulator.py's own
# test_ca_ytd_enabled_by_default) — these tests exercise the engine
# directly via ctx.ytd_* fields, independent of that service-layer
# rollout switch, proving the calculation itself is correct.

def test_canada_ytd_pensionable_room_mid_period_crossing():
    # Employee already has $74,000 YTD pensionable (room: $600 left to
    # YMPE $74,600) and $1,100 of a $1,200 (overridden, clean) annual
    # basic exemption already used ($100/mo remaining). A $8,000 gross
    # period both fills the remaining first-layer room AND crosses into
    # the CPP2 corridor within the SAME period.
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "cpp_basic_exemption": Rate("cpp_basic_exemption", flat_amount=Decimal("1200")),
    }
    result = calc(
        "CA", 8000, rates, _FLAT_10_SLAB,
        ytd_pensionable_earnings=Decimal("74000"), ytd_cpp2_pensionable_earnings=Decimal("0"),
        ytd_insurable_earnings=Decimal("0"), ytd_basic_exemption_used=Decimal("1100"),
    )
    # period_first_layer_pensionable = min(8000, room=600) - exemption(100) = 500
    assert result.social_security == Decimal("29.75")             # 500 * 5.95%
    assert result.employer_social_security == Decimal("29.75")
    assert result.ytd_pensionable_earnings == Decimal("74500.00")  # 74000 + 500
    assert result.ytd_basic_exemption_used == Decimal("1200.00")   # 1100 + 100
    # period_gross_over_ympe = 8000 - 600(room) = 7400, fits inside the
    # full $10,400 CPP2 corridor (ytd_cpp2 before = 0) with room to spare.
    assert result.cpp2 == Decimal("296.00")                        # 7400 * 4% (fallback rate)
    assert result.ytd_cpp2_pensionable_earnings == Decimal("7400.00")


def test_canada_ytd_cpp2_corridor_fills_exactly_at_boundary():
    # First layer already fully maxed (YTD == YMPE); CPP2 corridor has
    # exactly $400 of its $10,400 remaining — this period's $8,000 gross
    # must cap CPP2 pensionable at exactly that $400, not spill over.
    result = calc(
        "CA", 8000, {}, _FLAT_10_SLAB,
        ytd_pensionable_earnings=Decimal("74600"), ytd_cpp2_pensionable_earnings=Decimal("10000"),
        ytd_insurable_earnings=Decimal("0"), ytd_basic_exemption_used=Decimal("3500"),
    )
    assert result.social_security == Decimal("0")           # first-layer room is 0
    assert result.cpp2 == Decimal("16.00")                   # 400 * 4% (fallback rate)
    assert result.ytd_cpp2_pensionable_earnings == Decimal("10400.00")  # exactly the $10,400 cap


def test_canada_ytd_ei_stays_zero_after_mie_reached_regardless_of_raise():
    # EI already at its $68,900 MIE for the year; a raise to $10,000/mo
    # must not reopen room — EI stays $0. CPP is a SEPARATE accumulator
    # and must be completely unaffected by EI being maxed out.
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
        "cpp_basic_exemption": Rate("cpp_basic_exemption", flat_amount=Decimal("1200")),
    }
    result = calc(
        "CA", 10000, rates, _FLAT_10_SLAB,
        ytd_pensionable_earnings=Decimal("50000"), ytd_cpp2_pensionable_earnings=Decimal("0"),
        ytd_insurable_earnings=Decimal("68900"), ytd_basic_exemption_used=Decimal("1100"),
    )
    assert result.employee_esi == Decimal("0")
    assert result.employer_esi == Decimal("0")
    assert result.ytd_insurable_earnings == Decimal("68900.00")  # unchanged, still capped
    # CPP unaffected by EI's own accumulator being maxed:
    # room = 74600-50000=24600, period_pensionable = min(10000,24600)-100 = 9900
    assert result.social_security == Decimal("589.05")  # 9900 * 5.95%
    assert result.ytd_pensionable_earnings == Decimal("59900.00")  # 50000 + 9900


def test_canada_ytd_cpt30_stopped_freezes_accumulator_not_just_withheld_amounts():
    # CPT30-stopped must not just zero the withheld $, it must also leave
    # YTD unchanged — a later un-stopped period must see the SAME room as
    # if the stopped period never happened, not room reduced by earnings
    # nothing was ever collected against.
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "ei": Rate("ei", employee_rate_pct=Decimal("1.63"), employer_rate_pct=Decimal("2.282")),
    }
    result = calc(
        "CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED",
        ytd_pensionable_earnings=Decimal("50000"), ytd_cpp2_pensionable_earnings=Decimal("0"),
        ytd_insurable_earnings=Decimal("30000"), ytd_basic_exemption_used=Decimal("3500"),
    )
    assert result.social_security == Decimal("0")
    assert result.cpp2 == Decimal("0")
    assert result.ytd_pensionable_earnings == Decimal("50000")   # unchanged, not grown
    assert result.ytd_cpp2_pensionable_earnings == Decimal("0")  # unchanged
    # EI is untouched by CPT30 (a CPP/QPP-only election) — continues normally.
    assert result.employee_esi > Decimal("0")
    assert result.ytd_insurable_earnings == Decimal("37000.00")  # 30000 + 7000


# ── CPP/QPP age 18/70 mandatory window (Phase 7) ─────────────────────────
# Dormant behind shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES — reuses the
# same "freeze, don't just zero the withheld $" mechanism CPT30 already
# proved above.

def test_age_gated_cpp_stopped_below_min_age():
    assert _canada._is_age_gated_cpp_stopped(date(2010, 6, 15), date(2026, 1, 1)) is True  # age 15


def test_age_gated_cpp_not_stopped_exactly_at_18th_birthday():
    assert _canada._is_age_gated_cpp_stopped(date(2008, 1, 1), date(2026, 1, 1)) is False  # turns 18 on pay_date


def test_age_gated_cpp_not_stopped_between_18_and_70():
    assert _canada._is_age_gated_cpp_stopped(date(1980, 6, 15), date(2026, 1, 1)) is False  # age 45


def test_age_gated_cpp_stopped_exactly_at_70th_birthday():
    assert _canada._is_age_gated_cpp_stopped(date(1956, 1, 1), date(2026, 1, 1)) is True  # turns 70 on pay_date


def test_age_gated_cpp_stopped_above_70():
    assert _canada._is_age_gated_cpp_stopped(date(1950, 6, 15), date(2026, 1, 1)) is True  # age 75


def test_age_gated_cpp_false_when_inputs_missing():
    assert _canada._is_age_gated_cpp_stopped(None, date(2026, 1, 1)) is False
    assert _canada._is_age_gated_cpp_stopped(date(2010, 1, 1), None) is False


def test_calc_age_gating_dormant_by_default():
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB, date_of_birth=date(2015, 1, 1), pay_date=date(2026, 1, 1))
    assert result.social_security > Decimal("0")  # switch off -> date_of_birth never consumed


def test_calc_age_gating_stops_cpp_for_minor_when_enabled():
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.add("CA")
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB, date_of_birth=date(2015, 1, 1), pay_date=date(2026, 1, 1))
    assert result.social_security == Decimal("0")
    assert result.employer_social_security == Decimal("0")


def test_calc_age_gating_stops_cpp_for_senior_when_enabled():
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.add("CA")
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB, date_of_birth=date(1950, 1, 1), pay_date=date(2026, 1, 1))
    assert result.social_security == Decimal("0")


def test_calc_age_gating_does_not_affect_working_age_employee():
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.add("CA")
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 5000, rates, _FLAT_10_SLAB, date_of_birth=date(1980, 1, 1), pay_date=date(2026, 1, 1))
    assert result.social_security > Decimal("0")


def test_calc_age_gating_freezes_ytd_when_stopped():
    shared._CA_AGE_GATED_CPP_ENABLED_COUNTRIES.add("CA")
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc(
        "CA", 5000, rates, _FLAT_10_SLAB, date_of_birth=date(1950, 1, 1), pay_date=date(2026, 1, 1),
        ytd_pensionable_earnings=Decimal("50000"), ytd_basic_exemption_used=Decimal("1500"),
    )
    assert result.ytd_pensionable_earnings == Decimal("50000")  # unchanged, not advanced


# ── CPP/QPP first-layer base/first-additional breakdown (AC-11, Phase 7) ─
# Dormant behind shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES — the
# combined "cpp"/"qpp" row remains the sole source of truth for the
# actual deduction (social_security/employer_social_security) in every
# case; these tests confirm the breakdown never changes that deduction,
# only proportions it after the fact.

def test_cpp_component_split_dormant_by_default():
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "cpp_base": Rate(employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("4.00")),
        "cpp_first_additional": Rate(employee_rate_pct=Decimal("1.00"), employer_rate_pct=Decimal("1.00")),
    }
    result = calc("CA", 7000, rates, _FLAT_10_SLAB)
    assert result.social_security == Decimal("352.54")  # unaffected by switch being off
    assert result.cpp_base_amount == Decimal("0")
    assert result.cpp_first_additional_amount == Decimal("0")


def test_cpp_component_split_proportions_combined_amount_when_enabled():
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.add("CA")
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "cpp_base": Rate(employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("4.00")),
        "cpp_first_additional": Rate(employee_rate_pct=Decimal("1.00"), employer_rate_pct=Decimal("1.00")),
    }
    result = calc("CA", 7000, rates, _FLAT_10_SLAB)
    assert result.social_security == Decimal("352.54")  # combined deduction UNCHANGED
    assert result.cpp_base_amount == Decimal("282.03")
    assert result.cpp_first_additional_amount == Decimal("70.51")
    assert result.cpp_base_amount + result.cpp_first_additional_amount == result.social_security
    assert result.employer_cpp_base == Decimal("282.03")
    assert result.employer_cpp_first_additional == Decimal("70.51")


def test_cpp_component_split_zero_when_split_rows_not_configured():
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.add("CA")
    rates = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    result = calc("CA", 7000, rates, _FLAT_10_SLAB)
    assert result.social_security == Decimal("352.54")
    assert result.cpp_base_amount == Decimal("0")
    assert result.cpp_first_additional_amount == Decimal("0")


def test_cpp_component_split_zero_when_cpt30_stopped():
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.add("CA")
    rates = {
        "cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95")),
        "cpp_base": Rate(employee_rate_pct=Decimal("4.00"), employer_rate_pct=Decimal("4.00")),
        "cpp_first_additional": Rate(employee_rate_pct=Decimal("1.00"), employer_rate_pct=Decimal("1.00")),
    }
    result = calc("CA", 7000, rates, _FLAT_10_SLAB, cpp_qpp_election_status="STOPPED")
    assert result.social_security == Decimal("0")
    assert result.cpp_base_amount == Decimal("0")
    assert result.cpp_first_additional_amount == Decimal("0")


def test_qpp_component_split_uses_qpp_prefixed_keys_for_quebec():
    shared._CA_CPP_COMPONENT_SPLIT_ENABLED_COUNTRIES.add("CA")
    state_rates = {
        "qpp": Rate("qpp", employee_rate_pct=Decimal("6.30"), employer_rate_pct=Decimal("6.30")),
        "qpp_base": Rate(employee_rate_pct=Decimal("5.00"), employer_rate_pct=Decimal("5.00")),
        "qpp_first_additional": Rate(employee_rate_pct=Decimal("1.00"), employer_rate_pct=Decimal("1.00")),
    }
    result = calc("CA", 7000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates)
    assert result.social_security == Decimal("373.28")
    assert result.cpp_base_amount == Decimal("311.07")
    assert result.cpp_first_additional_amount == Decimal("62.21")


def test_canada_ytd_basic_exemption_never_exceeds_annual_total():
    # Only $50 of the $1,200 annual exemption remains (irregular pay
    # history) — this period's exemption must be capped at that $50, not
    # the usual $100/mo pro-rata share.
    rates = {"cpp_basic_exemption": Rate("cpp_basic_exemption", flat_amount=Decimal("1200"))}
    result = calc(
        "CA", 8000, rates, _FLAT_10_SLAB,
        ytd_pensionable_earnings=Decimal("0"), ytd_cpp2_pensionable_earnings=Decimal("0"),
        ytd_insurable_earnings=Decimal("0"), ytd_basic_exemption_used=Decimal("1150"),
    )
    assert result.ytd_basic_exemption_used == Decimal("1200.00")  # capped, not 1250


def test_canada_ytd_quebec_qpp_qpip_share_the_same_accumulator_mechanism():
    # Same ctx.ytd_* fields drive QPP/QPIP for a Quebec employee —
    # confirms the mechanism isn't CPP-name-specific. QPIP already at its
    # (Quebec-specific) MIE cap; QPP still has first-layer room.
    state_rates = {
        "qpp": Rate("qpp", employee_rate_pct=Decimal("6.30"), employer_rate_pct=Decimal("6.30")),
        "qpip": Rate("qpip", employee_rate_pct=Decimal("0.430"), employer_rate_pct=Decimal("0.602")),
        "qpip_mie": Rate("qpip_mie", flat_amount=Decimal("103000")),
    }
    result = calc(
        "CA", 8000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=state_rates,
        ytd_pensionable_earnings=Decimal("74000"), ytd_cpp2_pensionable_earnings=Decimal("0"),
        ytd_insurable_earnings=Decimal("103000"), ytd_basic_exemption_used=Decimal("3500"),
    )
    assert result.employee_esi == Decimal("0")           # QPIP already at its MIE cap
    assert result.ytd_insurable_earnings == Decimal("103000.00")  # unchanged
    assert result.social_security > Decimal("0")          # QPP still has first-layer room


# ── Taxability Matrix — per-program earning-component classification ────
# (ZP-TAX-CA-2026-001 §17/AC-17, gap-closure Phase 5, 2026-09-11).
# Dormant behind shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES (empty by
# default) — see canada.py's _calculate_ca_program_wages for the "every
# component counts unless excluded" default that makes an unconfigured
# org's numbers identical whether the switch is on or off.

def test_ca_taxability_matrix_dormant_by_default_ignores_ca_taxability_rules():
    from app.modules.payroll.engine.base import PayrollContext as _PC

    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    rate_map = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="CA", rate_map=rate_map, slabs=_FLAT_10_SLAB,
    )
    baseline = STRATEGY.calculate(_PC(**common))
    # Switch OFF — an excluding rule must have zero effect, exactly as if
    # ca_taxability_rules were never passed at all.
    excluded = STRATEGY.calculate(_PC(
        **common, ca_taxability_rules={"cpp_pensionable": {"special_allowance": False}},
    ))
    assert excluded.social_security == baseline.social_security


def test_ca_taxability_matrix_unconfigured_program_defaults_to_everything_included():
    from app.modules.payroll.engine.base import PayrollContext as _PC

    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("CA")
    rate_map = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="CA", rate_map=rate_map, slabs=_FLAT_10_SLAB,
    )
    switch_off = STRATEGY.calculate(_PC(**common))
    switch_on_unconfigured = STRATEGY.calculate(_PC(**common, ca_taxability_rules={}))
    assert switch_on_unconfigured.social_security == switch_off.social_security
    assert switch_on_unconfigured.federal_income_tax == switch_off.federal_income_tax


def test_ca_taxability_matrix_excludes_component_from_cpp_only():
    from app.modules.payroll.engine.base import PayrollContext as _PC

    # Isolate from the federal K2/K3 credit (on by default since Phase 1):
    # baseline/excluded withhold different CPP amounts by design here, and
    # K2/K3 (a credit on ACTUAL CPP/EI withheld this period) would
    # otherwise leak that CPP difference into federal tax too, defeating
    # this test's own "federal tax completely unaffected" assertion below.
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")
    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("CA")
    rate_map = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="CA", rate_map=rate_map, slabs=_FLAT_10_SLAB,
    )
    baseline = STRATEGY.calculate(_PC(**common))
    excluded = STRATEGY.calculate(_PC(
        **common, ca_taxability_rules={"cpp_pensionable": {"special_allowance": False}},
    ))
    # Both stay comfortably within the (unconfigured, hardcoded-fallback)
    # $3,500 basic exemption and $74,600 YMPE either way, so the drop is
    # EXACTLY special_allowance * cpp_rate — no cap/exemption interaction
    # to complicate the math.
    assert baseline.social_security - excluded.social_security == Decimal("178.50")  # 3000 * 5.95%
    # Federal tax must be COMPLETELY unaffected — this is a CPP-only
    # exclusion, proving the four programs are genuinely independent
    # (AC-17: "A benefit may be income-taxable but not pensionable").
    assert excluded.federal_income_tax == baseline.federal_income_tax


def test_ca_taxability_matrix_excludes_component_from_federal_tax_only():
    from app.modules.payroll.engine.base import PayrollContext as _PC

    shared._CA_TAXABILITY_MATRIX_ENABLED_COUNTRIES.add("CA")
    rate_map = {"cpp": Rate("cpp", employee_rate_pct=Decimal("5.95"), employer_rate_pct=Decimal("5.95"))}
    common = dict(
        gross=Decimal("4000"), basic=Decimal("1000"), special_allowance=Decimal("3000"),
        country="CA", rate_map=rate_map, slabs=_FLAT_10_SLAB,
    )
    baseline = STRATEGY.calculate(_PC(**common))
    excluded = STRATEGY.calculate(_PC(
        **common, ca_taxability_rules={"income_tax_federal": {"special_allowance": False}},
    ))
    assert excluded.federal_income_tax < baseline.federal_income_tax
    # CPP untouched — this is a federal-tax-only exclusion.
    assert excluded.social_security == baseline.social_security


def test_ca_calculate_program_wages_named_allowances_is_the_remainder():
    # Direct unit coverage of _calculate_ca_program_wages: gross minus the
    # five named components always lands in "named_allowances" — every
    # dollar in exactly one bucket, same contract india.py's
    # _calculate_code_wages already documents for its own version of this.
    from app.modules.payroll.engine.base import PayrollContext as _PC

    ctx = _PC(
        gross=Decimal("10000"), basic=Decimal("4000"), hra=Decimal("1000"),
        special_allowance=Decimal("2000"), overtime=Decimal("500"), additional_compensation=Decimal("500"),
        country="CA", ca_taxability_rules={"income_tax_federal": {"named_allowances": False}},
    )
    # named_allowances = 10000 - 4000 - 1000 - 2000 - 500 - 500 = 2000,
    # excluded here -> included total = gross - named_allowances = 8000.
    included = _canada._calculate_ca_program_wages(ctx, "income_tax_federal")
    assert included == Decimal("8000")


# ── Option 2: cumulative averaging income tax withholding ────────────────
# (ZP-TAX-CA-2026-001 §7, gap-closure Phase 9, 2026-09-11). Dormant
# behind shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES (empty by
# default). BPA/CEA are explicitly zeroed via rate_map overrides for the
# bracket-crossing tests below, purely so the expected figures are
# hand-verifiable against the raw bracket table without also tracking
# BPA/CEA's own (already separately tested) interaction — every number
# below was independently cross-checked by running this exact scenario
# through the real engine at authoring time, not just hand-derived.

_CA_OPTION2_ZEROED_BPA_RATES = {
    # Both bpaf_max (basic_personal_amt) AND bpaf_min zeroed — with only
    # bpaf_max overridden, _resolve_ca_bpaf's tapering formula (bpaf_max
    # BELOW the still-hardcoded-default bpaf_min of $14,829) produces a
    # confusing negative-reduction result once net_income enters the
    # taper band, not a clean $0. Zeroing both floor and ceiling avoids
    # the taper band mattering at all, regardless of income tested.
    "basic_personal_amt": Rate(flat_amount=Decimal("0")),
    "bpaf_min": Rate(flat_amount=Decimal("0")),
    "cea": Rate(flat_amount=Decimal("0")),
}
_CA_OPTION2_TWO_BRACKET_SLABS = [
    Slab(Decimal("0"), Decimal("50000"), Decimal("10")),
    Slab(Decimal("50000"), None, Decimal("20")),
]


def test_ca_option2_dormant_by_default_ignores_ctx_fields():
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    result = calc(
        "CA", 3000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
        option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
    )
    assert result.option2_cumulative_gross_after is None
    assert result.option2_periods_elapsed_after is None
    assert result.option2_federal_tax_withheld_after is None


def test_ca_option2_dormant_when_ctx_fields_absent_even_if_switch_on():
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    result = calc("CA", 3000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS)
    assert result.option2_cumulative_gross_after is None


def test_ca_option2_first_period_matches_option1_for_monthly_frequency():
    # Period 1 (periods_elapsed_before=0, cumulative_gross_before=0):
    # average = this period's gross / 1, re-inflated by periods_per_year
    # (12 for the default "Monthly" pay_frequency) -> mathematically
    # identical to Option 1's own gross*12 annualization for the very
    # first period under the method.
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    option1_result = calc("CA", 3000, {}, _CA_FEDERAL_2026_SLABS)
    option2_result = calc(
        "CA", 3000, {}, _CA_FEDERAL_2026_SLABS,
        option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
        option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
    )
    assert option2_result.federal_income_tax == option1_result.federal_income_tax
    assert option2_result.option2_periods_elapsed_after == 1
    assert option2_result.option2_cumulative_gross_after == Decimal("3000")


_CA_CPP_EI_RATES = {
    "cpp": Rate("cpp", Decimal("5.95"), Decimal("5.95")),
    "ei": Rate("ei", Decimal("1.63"), Decimal("2.282")),
}
_OPTION2_FIRST_PERIOD = dict(
    option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
    option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
)


def test_ca_option2_applies_the_cpp_ei_federal_credit_like_option1():
    # QA bug 2 (2026-12-15): Option 2 left out the K2/K3 credit for CPP/EI premiums, so the run preview withheld
    # (CPP + EI) x 12 x 14% / 12 more federal tax a month than the payslip (C$116.95 on an Ontario C$11,250 salary).
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    option1 = calc("CA", 11250, _CA_CPP_EI_RATES, _CA_FEDERAL_2026_SLABS)
    option2 = calc("CA", 11250, _CA_CPP_EI_RATES, _CA_FEDERAL_2026_SLABS, **_OPTION2_FIRST_PERIOD)
    assert option2.social_security > 0 and option2.employee_esi > 0
    assert option2.federal_income_tax == option1.federal_income_tax

    original = set(shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES)
    try:
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")
        without_credit = calc("CA", 11250, _CA_CPP_EI_RATES, _CA_FEDERAL_2026_SLABS, **_OPTION2_FIRST_PERIOD)
    finally:
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.clear()
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.update(original)
    monthly_credit = (option2.social_security + option2.cpp2 + option2.employee_esi) * Decimal("0.14")
    assert abs((without_credit.federal_income_tax - option2.federal_income_tax) - monthly_credit) <= Decimal("0.01")


def test_ca_option2_cpp_ei_credit_uses_the_pay_frequency_not_twelve():
    # Weekly under Option 2: the annual credit is this week's CPP/EI x 52 (not x 12), so per week it is CPP/EI x 14%.
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    with_credit = calc("CA", 2500, _CA_CPP_EI_RATES, _CA_FEDERAL_2026_SLABS, pay_frequency="Weekly", **_OPTION2_FIRST_PERIOD)
    original = set(shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES)
    try:
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")
        without_credit = calc("CA", 2500, _CA_CPP_EI_RATES, _CA_FEDERAL_2026_SLABS, pay_frequency="Weekly",
                              **_OPTION2_FIRST_PERIOD)
    finally:
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.clear()
        shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.update(original)
    weekly_credit = (with_credit.social_security + with_credit.cpp2 + with_credit.employee_esi) * Decimal("0.14")
    assert with_credit.employee_esi > 0
    assert abs((without_credit.federal_income_tax - with_credit.federal_income_tax) - weekly_credit) <= Decimal("0.01")


def test_ca_option2_steady_state_withholds_the_same_amount_each_period():
    # Identical gross every period -> the cumulative average never
    # changes -> each period's incremental withholding must be identical
    # (this period's newly-due amount, not a growing/shrinking one).
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    p1 = calc(
        "CA", 4000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
        option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
    )
    p2 = calc(
        "CA", 4000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        option2_cumulative_gross_before=p1.option2_cumulative_gross_after,
        option2_periods_elapsed_before=p1.option2_periods_elapsed_after,
        option2_federal_tax_withheld_before=p1.option2_federal_tax_withheld_after,
        option2_provincial_tax_withheld_before=Decimal("0"),
    )
    assert p1.federal_income_tax == p2.federal_income_tax == Decimal("400.00")  # (4000*12*10%) / 12


def test_ca_option2_smooths_a_bonus_period_instead_of_spiking_it():
    # The actual point of Option 2: a bonus in period 2 gets averaged
    # against the whole year's pay-to-date, not annualized on its own —
    # every figure below independently verified against the real engine
    # at authoring time (see this section's own header comment).
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    # The comparison "option1_p2" call below takes the plain Option 1
    # branch (no option2_* ctx fields set), which - unlike Option 2's own
    # path above, which deliberately never applies K2/K3 (see this
    # module's own Option 2 docstring) - DOES honor the federal K2/K3
    # credit (on by default since Phase 1) against the CPP/EI this test's
    # rate_map has no explicit rows for but still computes via hardcoded
    # fallback rates. Isolate that comparison from Phase 1's default.
    shared._CA_CPP_EI_FEDERAL_CREDIT_ENABLED_COUNTRIES.discard("CA")
    p1 = calc(
        "CA", 3000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
        option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
    )
    assert p1.federal_income_tax == Decimal("300.00")

    p2 = calc(
        "CA", 20000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        option2_cumulative_gross_before=p1.option2_cumulative_gross_after,
        option2_periods_elapsed_before=p1.option2_periods_elapsed_after,
        option2_federal_tax_withheld_before=p1.option2_federal_tax_withheld_after,
        option2_provincial_tax_withheld_before=Decimal("0"),
    )
    assert p2.federal_income_tax == Decimal("3466.67")
    assert p2.option2_federal_tax_withheld_after == Decimal("3766.67")

    # What Option 1 would have withheld for THIS SAME bonus period alone,
    # for comparison — genuinely different from Option 2's smoothed
    # figure above, proving the two methods are not coincidentally equal.
    option1_p2 = calc("CA", 20000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS)
    assert option1_p2.federal_income_tax == Decimal("3583.33")
    assert option1_p2.federal_income_tax != p2.federal_income_tax


def test_ca_option2_respects_non_monthly_pay_frequency():
    # Bi-Weekly (26 periods/year) must use 26, not the default 12, when
    # re-inflating the cumulative average — a real, pre-existing gap
    # this phase closes (canada.py never read ctx.pay_frequency at all
    # before Option 2 existed).
    shared._CA_OPTION2_WITHHOLDING_ENABLED_COUNTRIES.add("CA")
    result = calc(
        "CA", 3000, _CA_OPTION2_ZEROED_BPA_RATES, _CA_OPTION2_TWO_BRACKET_SLABS,
        pay_frequency="Bi-Weekly",
        option2_cumulative_gross_before=Decimal("0"), option2_periods_elapsed_before=0,
        option2_federal_tax_withheld_before=Decimal("0"), option2_provincial_tax_withheld_before=Decimal("0"),
    )
    # annual estimate = 3000 * 26 = 78000 -> tax = 50000*10% + 28000*20% = 5000+5600 = 10600
    # per-period = 10600/26 = 407.6923... -> period 1 (elapsed=1) = 407.69
    assert result.federal_income_tax == Decimal("407.69")


# ── Ontario EHT — org-level aggregate remuneration accumulator ──────────
# Dormant behind engine/countries/shared.py's
# _ORG_LEVY_ACCUMULATOR_ENABLED_COUNTRIES (CA not in it — only "UK" is,
# as of 2026-09-09 Phase 3) — these tests exercise canada.py directly via
# ctx.on_eht_ytd_remuneration_before, independent of that service-layer
# switch.

_ON_EHT_BANDS = [
    Slab(Decimal("0"), Decimal("200000"), Decimal("0.980"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("200000"), Decimal("230000"), Decimal("1.101"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("230000"), Decimal("260000"), Decimal("1.223"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("260000"), Decimal("290000"), Decimal("1.344"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("290000"), Decimal("320000"), Decimal("1.465"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("320000"), Decimal("350000"), Decimal("1.586"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("350000"), Decimal("380000"), Decimal("1.708"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("380000"), Decimal("400000"), Decimal("1.829"), rule_type="ON_EHT_BAND"),
    Slab(Decimal("400000"), None, Decimal("1.950"), rule_type="ON_EHT_BAND"),
]


def test_on_eht_incremental_amount_above_exemption():
    state_rates = {"on_eht_exemption": Rate("on_eht_exemption", flat_amount=Decimal("1000000"))}
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_ON_EHT_BANDS, state_rate_map=state_rates,
        on_eht_ytd_remuneration_before=Decimal("1200000"),
    )
    # before: (1,200,000-1,000,000)*1.95% = 3900.00
    # after:  (1,250,000-1,000,000)*1.95% = 4875.00 -> period = 975.00
    assert result.employer_eht == Decimal("975.00")
    assert result.on_eht_ytd_remuneration_after == Decimal("1250000")


def test_on_eht_exemption_cliff_when_crossing_5m_phaseout():
    state_rates = {"on_eht_exemption": Rate("on_eht_exemption", flat_amount=Decimal("1000000"))}
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_ON_EHT_BANDS, state_rate_map=state_rates,
        on_eht_ytd_remuneration_before=Decimal("4980000"),
    )
    # before: total 4,980,000 < 5,000,000 -> exemption applies: (4,980,000-1,000,000)*1.95% = 77610.00
    # after:  total 5,030,000 >= 5,000,000 -> exemption phased out entirely: 5,030,000*1.95% = 98085.00
    assert result.employer_eht == Decimal("20475.00")


def test_on_eht_zero_for_non_ontario_employee():
    state_rates = {"on_eht_exemption": Rate("on_eht_exemption", flat_amount=Decimal("1000000"))}
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC",
        state_slabs=_ON_EHT_BANDS, state_rate_map=state_rates,
        on_eht_ytd_remuneration_before=Decimal("1200000"),
    )
    assert result.employer_eht == Decimal("0")
    assert result.on_eht_ytd_remuneration_after is None


def test_on_eht_zero_when_accumulator_not_wired():
    state_rates = {"on_eht_exemption": Rate("on_eht_exemption", flat_amount=Decimal("1000000"))}
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=_ON_EHT_BANDS, state_rate_map=state_rates,
        on_eht_ytd_remuneration_before=None,
    )
    assert result.employer_eht == Decimal("0")
    assert result.on_eht_ytd_remuneration_after is None


def test_on_eht_zero_when_no_bands_configured():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="ON",
        state_slabs=[], state_rate_map={},
        on_eht_ytd_remuneration_before=Decimal("1200000"),
    )
    assert result.employer_eht == Decimal("0")


# ── BC EHT, Manitoba HE Levy, NL HAPSET — same org-level accumulator,   ──
# ── generic exemption/notch/flat-on-total shape (ZP-TAX-CA-2026-001 §15) ─
# Dormant behind the same _ORG_LEVY_ACCUMULATOR_ENABLED_COUNTRIES switch
# as Ontario EHT above — these exercise canada.py directly via each
# ctx.*_ytd_remuneration_before field.

_BC_EHT_RATES = {
    "bc_eht_exemption_threshold": Rate(flat_amount=Decimal("1000000")),
    "bc_eht_upper_threshold": Rate(flat_amount=Decimal("1500000")),
    "bc_eht_notch_rate": Rate(employer_rate_pct=Decimal("5.85")),
    "bc_eht_flat_rate": Rate(employer_rate_pct=Decimal("1.95")),
}
_BC_EHT_CHARITY_RATES = {
    "bc_eht_charity_exemption_threshold": Rate(flat_amount=Decimal("1500000")),
    "bc_eht_charity_upper_threshold": Rate(flat_amount=Decimal("4500000")),
    "bc_eht_charity_notch_rate": Rate(employer_rate_pct=Decimal("2.925")),
    "bc_eht_charity_flat_rate": Rate(employer_rate_pct=Decimal("1.95")),
}
_MB_HE_LEVY_RATES = {
    "mb_he_levy_exemption_threshold": Rate(flat_amount=Decimal("2500000")),
    "mb_he_levy_upper_threshold": Rate(flat_amount=Decimal("5000000")),
    "mb_he_levy_notch_rate": Rate(employer_rate_pct=Decimal("4.3")),
    "mb_he_levy_flat_rate": Rate(employer_rate_pct=Decimal("2.15")),
}
_NL_HAPSET_RATES = {
    "nl_hapset_exemption_threshold": Rate(flat_amount=Decimal("2000000")),
    "nl_hapset_flat_rate": Rate(employer_rate_pct=Decimal("2.0")),
}


def test_bc_eht_zero_below_exemption():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=_BC_EHT_RATES,
        bc_eht_ytd_remuneration_before=Decimal("900000"),
    )
    # before=900,000, after=950,000 — both <= $1M exemption
    assert result.employer_bc_eht == Decimal("0")
    assert result.bc_eht_ytd_remuneration_after == Decimal("950000")


def test_bc_eht_notch_tier_amount():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=_BC_EHT_RATES,
        bc_eht_ytd_remuneration_before=Decimal("1100000"),
    )
    # before: (1,100,000-1,000,000)*5.85% = 5,850.00
    # after:  (1,150,000-1,000,000)*5.85% = 8,775.00 -> period = 2,925.00
    assert result.employer_bc_eht == Decimal("2925.00")


def test_bc_eht_crossing_1_5m_switches_to_flat_on_total():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=_BC_EHT_RATES,
        bc_eht_ytd_remuneration_before=Decimal("1480000"),
    )
    # before: (1,480,000-1,000,000)*5.85% = 28,080.00
    # after:  1,530,000 > $1.5M -> flat 1.95% * 1,530,000 = 29,835.00 -> period = 1,755.00
    assert result.employer_bc_eht == Decimal("1755.00")


def test_bc_eht_charity_variant_uses_its_own_thresholds():
    combined_rates = {**_BC_EHT_RATES, **_BC_EHT_CHARITY_RATES}
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=combined_rates,
        bc_eht_ytd_remuneration_before=Decimal("2000000"),
        bc_eht_employer_classification="CHARITY_NONPROFIT",
    )
    # Ordinary thresholds would already be in the flat 1.95%-of-total tier
    # at $2M — proving this used the CHARITY notch tier instead:
    # before: (2,000,000-1,500,000)*2.925% = 14,625.00
    # after:  (2,200,000-1,500,000)*2.925% = 20,475.00 -> period = 5,850.00
    assert result.employer_bc_eht == Decimal("5850.00")


def test_bc_eht_charity_crossing_4_5m_switches_to_flat_on_total():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=_BC_EHT_CHARITY_RATES,
        bc_eht_ytd_remuneration_before=Decimal("4400000"),
        bc_eht_employer_classification="CHARITY_NONPROFIT",
    )
    # before: (4,400,000-1,500,000)*2.925% = 84,825.00
    # after:  4,600,000 > $4.5M -> flat 1.95% * 4,600,000 = 89,700.00 -> period = 4,875.00
    assert result.employer_bc_eht == Decimal("4875.00")


def test_bc_eht_default_classification_is_ordinary_not_charity():
    combined_rates = {**_BC_EHT_RATES, **_BC_EHT_CHARITY_RATES}
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=combined_rates,
        bc_eht_ytd_remuneration_before=Decimal("1100000"),
        bc_eht_employer_classification=None,
    )
    assert result.employer_bc_eht == Decimal("2925.00")  # ordinary notch, not charity's


def test_bc_eht_zero_for_non_bc_employee():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="ON", state_rate_map=_BC_EHT_RATES,
        bc_eht_ytd_remuneration_before=Decimal("1100000"),
    )
    assert result.employer_bc_eht == Decimal("0")
    assert result.bc_eht_ytd_remuneration_after is None


def test_bc_eht_zero_when_accumulator_not_wired():
    result = calc(
        "CA", 50000, {}, _FLAT_10_SLAB, work_state="BC", state_rate_map=_BC_EHT_RATES,
        bc_eht_ytd_remuneration_before=None,
    )
    assert result.employer_bc_eht == Decimal("0")


def test_mb_he_levy_zero_below_exemption():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="MB", state_rate_map=_MB_HE_LEVY_RATES,
        mb_he_levy_ytd_remuneration_before=Decimal("2300000"),
    )
    # before=2,300,000, after=2,500,000 — after is exactly at the exemption
    # threshold, which is still "<=" (exempt), so both resolve to 0.
    assert result.employer_mb_he_levy == Decimal("0")


def test_mb_he_levy_notch_tier_amount():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="MB", state_rate_map=_MB_HE_LEVY_RATES,
        mb_he_levy_ytd_remuneration_before=Decimal("3000000"),
    )
    # before: (3,000,000-2,500,000)*4.3% = 21,500.00
    # after:  (3,200,000-2,500,000)*4.3% = 30,100.00 -> period = 8,600.00
    assert result.employer_mb_he_levy == Decimal("8600.00")


def test_mb_he_levy_crossing_5m_switches_to_flat_on_total():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="MB", state_rate_map=_MB_HE_LEVY_RATES,
        mb_he_levy_ytd_remuneration_before=Decimal("4900000"),
    )
    # before: (4,900,000-2,500,000)*4.3% = 103,200.00
    # after:  5,100,000 > $5M -> flat 2.15% * 5,100,000 = 109,650.00 -> period = 6,450.00
    assert result.employer_mb_he_levy == Decimal("6450.00")


def test_mb_he_levy_zero_for_non_mb_employee():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="ON", state_rate_map=_MB_HE_LEVY_RATES,
        mb_he_levy_ytd_remuneration_before=Decimal("3000000"),
    )
    assert result.employer_mb_he_levy == Decimal("0")
    assert result.mb_he_levy_ytd_remuneration_after is None


def test_nl_hapset_zero_below_exemption():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="NL", state_rate_map=_NL_HAPSET_RATES,
        nl_hapset_ytd_remuneration_before=Decimal("1800000"),
    )
    # before=1,800,000, after=1,900,000 — both <= $2M exemption
    assert result.employer_nl_hapset == Decimal("0")


def test_nl_hapset_flat_rate_on_excess_no_upper_tier():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="NL", state_rate_map=_NL_HAPSET_RATES,
        nl_hapset_ytd_remuneration_before=Decimal("2200000"),
    )
    # before: (2,200,000-2,000,000)*2% = 4,000.00
    # after:  (2,400,000-2,000,000)*2% = 8,000.00 -> period = 4,000.00
    assert result.employer_nl_hapset == Decimal("4000.00")


def test_nl_hapset_zero_for_non_nl_employee():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="NS", state_rate_map=_NL_HAPSET_RATES,
        nl_hapset_ytd_remuneration_before=Decimal("2200000"),
    )
    assert result.employer_nl_hapset == Decimal("0")
    assert result.nl_hapset_ytd_remuneration_after is None


# ── Quebec HSF and labour standards — Phase 5 org/employer contributions ─
# HSF is a DIFFERENT shape from the notch levies above: the rate itself
# slides with total, and applies to the WHOLE total from $0 — there is no
# exemption tier. Labour standards is a per-employee capped contribution,
# no org accumulator at all.

_QC_HSF_GENERAL_RATES = {
    "qc_hsf_threshold_low": Rate(flat_amount=Decimal("1000000")),
    "qc_hsf_threshold_high": Rate(flat_amount=Decimal("7800000")),
    "qc_hsf_general_low_rate": Rate(employer_rate_pct=Decimal("1.65")),
    "qc_hsf_general_mid_base": Rate(employer_rate_pct=Decimal("1.2662")),
    "qc_hsf_general_mid_slope": Rate(employer_rate_pct=Decimal("0.3838")),
    "qc_hsf_general_high_rate": Rate(employer_rate_pct=Decimal("4.26")),
}
_QC_HSF_PRIMARY_RATES = {
    "qc_hsf_threshold_low": Rate(flat_amount=Decimal("1000000")),
    "qc_hsf_threshold_high": Rate(flat_amount=Decimal("7800000")),
    "qc_hsf_primary_low_rate": Rate(employer_rate_pct=Decimal("1.25")),
    "qc_hsf_primary_mid_base": Rate(employer_rate_pct=Decimal("0.8074")),
    "qc_hsf_primary_mid_slope": Rate(employer_rate_pct=Decimal("0.4426")),
    "qc_hsf_primary_high_rate": Rate(employer_rate_pct=Decimal("4.26")),
}
_QC_HSF_PUBLIC_RATES = {"qc_hsf_public_rate": Rate(employer_rate_pct=Decimal("4.26"))}
_QC_LABOUR_STANDARDS_RATES = {
    "qc_labour_standards_cap": Rate(flat_amount=Decimal("103000")),
    "qc_labour_standards_rate": Rate(employer_rate_pct=Decimal("0.07")),
}


def test_qc_hsf_low_tier_applies_flat_rate_to_whole_total():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"),
    )
    # No exemption tier — 1.65% applies to the WHOLE total, not an excess.
    # before: 500,000*1.65% = 8,250.00; after: 600,000*1.65% = 9,900.00
    assert result.employer_qc_hsf == Decimal("1650.00")
    assert result.qc_hsf_ytd_remuneration_after == Decimal("600000")


def test_qc_hsf_crossing_into_sliding_mid_tier():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("900000"),
    )
    # before: 900,000*1.65% = 14,850.00
    # after: rate = 1.2662 + 0.3838*(1,100,000/1,000,000) = 1.68838%
    #        1,100,000*1.68838% = 18,572.18 -> period = 3,722.18
    assert result.employer_qc_hsf == Decimal("3722.18")


def test_qc_hsf_crossing_into_high_flat_tier_at_7_8m():
    result = calc(
        "CA", 200000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("7700000"),
    )
    # before: rate = 1.2662 + 0.3838*7.7 = 4.22146% -> 7,700,000*4.22146% = 325,052.42
    # after: 7,900,000 > $7.8M -> flat 4.26% * 7,900,000 = 336,540.00
    # period = 11,487.58
    assert result.employer_qc_hsf == Decimal("11487.58")


def test_qc_hsf_public_sector_uses_one_flat_rate_regardless_of_total():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_PUBLIC_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category="PUBLIC_SECTOR",
    )
    # before: 500,000*4.26% = 21,300.00; after: 600,000*4.26% = 25,560.00
    assert result.employer_qc_hsf == Decimal("4260.00")


def test_qc_hsf_primary_manufacturing_uses_its_own_rates():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_PRIMARY_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category="PRIMARY_MANUFACTURING",
    )
    # General's 1.65% would give 1,650.00 — proving PRIMARY's 1.25% was used:
    # before: 500,000*1.25% = 6,250.00; after: 600,000*1.25% = 7,500.00
    assert result.employer_qc_hsf == Decimal("1250.00")


def test_qc_hsf_default_category_is_general():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category=None,
    )
    assert result.employer_qc_hsf == Decimal("1650.00")


def test_qc_hsf_temp_sector_exemption_dormant_by_default():
    # Switch off -> the EmployerTaxProfile row is ignored entirely, even
    # though it's present -> GENERAL category rate applies unchanged.
    shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES.discard("CA")  # simulate the switch OFF
    merged_rates = {**_QC_HSF_GENERAL_RATES, **_QC_HSF_PRIMARY_RATES}
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=merged_rates,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category="GENERAL",
        employer_tax_profiles={"QC_HSF_TEMP_SECTOR_EXEMPTION": Rate()},
    )
    assert result.employer_qc_hsf == Decimal("1650.00")


def test_qc_hsf_temp_sector_exemption_reclassifies_to_primary_when_active():
    shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES.add("CA")
    merged_rates = {**_QC_HSF_GENERAL_RATES, **_QC_HSF_PRIMARY_RATES}
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=merged_rates,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category="GENERAL",
        employer_tax_profiles={"QC_HSF_TEMP_SECTOR_EXEMPTION": Rate()},
    )
    # PRIMARY's 1.25% applied instead of GENERAL's 1.65% -> same figure
    # test_qc_hsf_primary_manufacturing_uses_its_own_rates proves directly.
    assert result.employer_qc_hsf == Decimal("1250.00")


def test_qc_hsf_temp_sector_exemption_no_effect_without_a_configured_profile():
    # Switch on, but no EmployerTaxProfile row at all -> unaffected.
    shared._CA_QC_HSF_TEMP_SECTOR_EXEMPTION_ENABLED_COUNTRIES.add("CA")
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"), qc_hsf_employer_category="GENERAL",
    )
    assert result.employer_qc_hsf == Decimal("1650.00")


def test_qc_hsf_zero_for_non_quebec_employee():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="ON", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=Decimal("500000"),
    )
    assert result.employer_qc_hsf == Decimal("0")
    assert result.qc_hsf_ytd_remuneration_after is None


def test_qc_hsf_zero_when_accumulator_not_wired():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_HSF_GENERAL_RATES,
        qc_hsf_ytd_remuneration_before=None,
    )
    assert result.employer_qc_hsf == Decimal("0")


def test_qc_hsf_zero_when_not_configured():
    result = calc(
        "CA", 100000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map={},
        qc_hsf_ytd_remuneration_before=Decimal("500000"),
    )
    assert result.employer_qc_hsf == Decimal("0")


def test_qc_labour_standards_below_cap():
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_LABOUR_STANDARDS_RATES)
    # annual 60,000 (< $103,000 cap) * 0.07% = 42.00 -> /12 = 3.50
    assert result.employer_qc_labour_standards == Decimal("3.50")


def test_qc_labour_standards_capped_at_103000():
    result = calc("CA", 10000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map=_QC_LABOUR_STANDARDS_RATES)
    # annual 120,000 > $103,000 cap -> subject capped at 103,000 * 0.07% = 72.10 -> /12 = 6.01
    assert result.employer_qc_labour_standards == Decimal("6.01")


def test_qc_labour_standards_zero_for_non_quebec_employee():
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="ON", state_rate_map=_QC_LABOUR_STANDARDS_RATES)
    assert result.employer_qc_labour_standards == Decimal("0")


def test_qc_labour_standards_zero_when_not_configured():
    result = calc("CA", 5000, {}, _FLAT_10_SLAB, work_state="QC", state_rate_map={})
    assert result.employer_qc_labour_standards == Decimal("0")


def test_unknown_country_falls_back_to_generic():
    slabs = [Slab(Decimal("0"), None, Decimal("10"))]
    result = calc("ZZ", 1000, {}, slabs)
    assert result.tds > 0
    assert result.employee_pf == 0


# ── Formula-based tax rule (Germany-style continuous formula) ───────────

def test_formula_rule_overrides_bracket_loop():
    """A FORMULA-type slab replaces the ordinary bracket loop inside the
    shared, country-agnostic `_calculate_annual_tax` — this is the actual
    mechanism under test, not any one country's `tds` field.

    Phase 8BY: this used to be exercised end-to-end through "DE". It no
    longer can be — Germany does not route income tax through the generic
    slab engine at all any more (there is no `_calculate_annual_tax_de`, no
    engine-level Grundfreibetrag constant and no engine-level Soli
    threshold; wage tax goes through the gated PAP path / the
    effective-dated internal §32a calculator, and a DE run without a
    statutory profile fails closed). A same-phase attempt to route this
    through "AU" instead also does not work on this codebase's current
    Australia engine: AU's own `tds` is unconditionally the real Schedule 1
    PAYG coefficient result (`_calculate_au_payg_schedule1`) — the generic
    `_calculate_annual_tax(annual_gross, ctx.slabs)` call in australia.py is
    explicitly commented "Reference/validation only ... never a substitute
    for the Schedule 1 result" and is not surfaced on the result at all, so
    no country's `calc()` wrapper can exercise this mechanism in isolation
    any more. Calling the shared function directly is therefore the
    correct, country-independent way to cover it."""
    slabs = [Slab(rule_type="FORMULA", formula_expression="income * 0.2")]
    annual_tax = _calculate_annual_tax(Decimal("120000"), slabs)
    assert annual_tax == Decimal("24000.00")


def test_evaluate_tax_formula_supports_min_max_and_arithmetic():
    assert evaluate_tax_formula("min(income, 1000) * 0.1", Decimal("5000")) == Decimal("100")
    assert evaluate_tax_formula("max(income - 500, 0) * 0.1", Decimal("300")) == Decimal("0")


def test_evaluate_tax_formula_rejects_unsafe_expressions():
    with pytest.raises(Exception):
        evaluate_tax_formula("__import__('os').system('echo hi')", Decimal("1000"))
    with pytest.raises(Exception):
        evaluate_tax_formula("income.__class__", Decimal("1000"))


# ── Phase 2 architecture consolidation: EnterpriseStrategy ══════════════
# EnterpriseStrategy used to carry its own independently-maintained copy
# of StandardStrategy.calculate() that had silently dropped
# `employee_pension` (UK workplace pension) from both the deduction sum
# and the returned PayrollResult. It is now a plain subclass inheriting
# StandardStrategy's calculate() outright, so the two can never again
# silently diverge. These tests prove (a) the previously-dropped field
# is present again, and (b) Standard and Enterprise produce identical
# results across representative jurisdictions/values.

ENTERPRISE_STRATEGY = EnterpriseStrategy()

UK_PENSION_RATES = {
    "national-insurance": Rate("national-insurance", Decimal("8.00"), Decimal("13.80")),
    "employer-pension": Rate("employer-pension", employee_rate_pct=Decimal("5.00"), employer_rate_pct=Decimal("3.00")),
}


def test_enterprise_includes_uk_employee_pension_previously_dropped():
    # Regression for the Phase 1-identified bug: EnterpriseStrategy's own
    # (now-removed) calculate() never read `employee_pension` out of the
    # UK deductions dict at all, so it was always 0 for Enterprise-mode
    # orgs even when a real employee-side pension rate was configured.
    ctx = PayrollContext(
        gross=Decimal("3000"), basic=Decimal("3000"), country="UK",
        rate_map=UK_PENSION_RATES, slabs=UK_SLABS,
    )
    result = ENTERPRISE_STRATEGY.calculate(ctx)
    assert result.employee_pension > 0
    # ... and it must actually reduce net pay / be counted in total_deductions,
    # not just be reported cosmetically.
    assert result.total_deductions >= result.employee_pension


# ── Phase 2 architecture consolidation: telescope_period_amount ────────
# Canada's Ontario EHT / BC-MB-NL notch levies / Quebec HSF, and the UK's
# Apprenticeship Levy, each independently implemented the identical
# "annual(after) - annual(before)" telescoping shape. Only that mechanical
# wrapper was extracted to countries/shared.py — each caller keeps its own
# jurisdiction-specific `annual_amount_fn` closure untouched. Country-level
# regression tests (test_ca_*/test_uk_apprenticeship_levy* etc., unchanged
# by this refactor and still passing with the same expected figures) are
# the primary behavioral-equivalence proof; these are a direct unit test
# of the shared helper in isolation.

def test_telescope_period_amount_sums_correctly_across_periods():
    # A flat 10% annual rate with no exemption: two 1000-gross periods
    # must sum to the same total as one 2000-gross period.
    annual_fn = lambda total: total * Decimal("0.10")
    first = shared.telescope_period_amount(Decimal("1000"), Decimal("0"), annual_fn)
    second = shared.telescope_period_amount(Decimal("1000"), Decimal("1000"), annual_fn)
    single = shared.telescope_period_amount(Decimal("2000"), Decimal("0"), annual_fn)
    assert first + second == single
    assert first == Decimal("100.00")


def test_telescope_period_amount_handles_a_threshold_crossed_mid_period():
    # annual_fn is 0 below 500, 20% above — crossing the threshold mid
    # -period must only charge the portion above it, not the whole period.
    annual_fn = lambda total: Decimal("0") if total <= Decimal("500") else (total - Decimal("500")) * Decimal("0.20")
    result = shared.telescope_period_amount(Decimal("1000"), Decimal("200"), annual_fn)
    # before=200 (below threshold, annual=0), after=1200 (annual=(1200-500)*0.2=140)
    assert result == Decimal("140.00")


def test_telescope_period_amount_zero_gross_is_zero():
    annual_fn = lambda total: total * Decimal("0.10")
    assert shared.telescope_period_amount(Decimal("0"), Decimal("5000"), annual_fn) == Decimal("0.00")


@pytest.mark.parametrize(
    "country,gross,rate_map,slabs",
    [
        ("IN", Decimal("0"), IN_RATES, IN_SLABS),
        ("IN", Decimal("20000"), IN_RATES, IN_SLABS),
        ("IN", Decimal("200000"), IN_RATES, IN_SLABS),
        ("UK", Decimal("0"), UK_PENSION_RATES, UK_SLABS),
        ("UK", Decimal("2000"), UK_PENSION_RATES, UK_SLABS),
        ("UK", Decimal("10000"), UK_PENSION_RATES, UK_SLABS),
        ("US", Decimal("5000"), {}, []),
        ("ZZ", Decimal("1000"), {}, [Slab(Decimal("0"), None, Decimal("10"))]),
    ],
)
def test_standard_and_enterprise_produce_identical_results(country, gross, rate_map, slabs):
    # Behavioral-equivalence proof for the consolidation: for every
    # non-Germany case (Germany's own suite covers DE separately, since it
    # additionally requires a statutory-profile fixture StandardStrategy's
    # generic test harness here doesn't build), Standard and Enterprise
    # must return byte-identical PayrollResult objects across zero/normal/
    # high values and an unrecognised-country fallback.
    ctx_kwargs = dict(gross=gross, basic=gross, country=country, rate_map=rate_map, slabs=slabs)
    standard_result = StandardStrategy().calculate(PayrollContext(**ctx_kwargs))
    enterprise_result = ENTERPRISE_STRATEGY.calculate(PayrollContext(**ctx_kwargs))
    assert standard_result == enterprise_result


# ── QA bug report 2026-11-18 / Bug 1 (Australia) ──────────────────────────

def test_australia_resident_with_tfn_and_tax_free_threshold_monthly_5000_has_payg_and_payslip_lists_it():
    from app.modules.payroll import service

    result = calc(
        "AU", 5000, {}, _AU_PAYG_SCALE2_SLABS, pay_frequency="Monthly",
        au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
    )
    assert result.tds > 0
    assert result.au_calculation_trace["payg"]["scale"] == "SCALE_2"
    assert service._au_payg_basis_label(result) == "Scale 2 (tax-free threshold)"      # not a stale slab "30%"

    data = {"basicPay": 5000, "hra": 0, "specialAllowance": 0, "tds": float(result.tds),
            "medicare": float(result.medicare), "auStatutoryDeductionsTotal": 0,
            "totalDeductions": float(result.total_deductions)}
    _earnings, deductions = service.payslip_line_items_coded(data, "AU")
    assert ("tds", "PAYG Withholding", float(result.tds)) in deductions
    assert round(sum(v for _c, _l, v in deductions), 2) == round(float(result.total_deductions), 2)


def test_australia_resident_without_a_matching_schedule1_band_blocks_instead_of_zero_payg():
    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    with pytest.raises(MissingComplianceConfigurationError, match="PAYG Schedule 1 coefficient band for SCALE_2"):
        calc(
            "AU", 5000, {}, _AU_PAYG_SCALE1_SLABS, pay_frequency="Monthly",     # Scale 1 rows only; employee is Scale 2
            au_tfn_status="PROVIDED", au_residency_status="RESIDENT", au_tax_free_threshold_claimed=True,
        )


def test_australia_garnishee_total_has_its_own_payslip_line():
    from app.modules.payroll import service

    data = {"basicPay": 5000, "hra": 0, "specialAllowance": 0, "tds": 800.0, "auStatutoryDeductionsTotal": 150.0,
            "totalDeductions": 950.0}
    _e, deductions = service.payslip_line_items_coded(data, "AU")
    assert any(label == "Child Support / Garnishee Orders" and v == 150.0 for _c, label, v in deductions)
