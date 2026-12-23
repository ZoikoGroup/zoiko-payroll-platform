"""
modules/payroll/engine/resolver
-------------------------------
Resolves the organization's payroll policy to the correct strategy
and provides the top-level ``calculate_payroll()`` entry point.

The core payroll engine ORCHESTRATES only — all calculation logic
lives in the resolved strategy.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from app.modules.payroll.engine.base import (
    PAYROLL_DAYS,
    PayrollContext,
    PayrollResult,
    PayrollStrategy,
    _round2,
)
from app.modules.payroll.engine.simple import SimpleStrategy
from app.modules.payroll.engine.standard import StandardStrategy
from app.modules.payroll.engine.enterprise import EnterpriseStrategy

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# ── Strategy registry ──────────────────────────────────────────────────────

_STRATEGY_MAP: dict[str, type[PayrollStrategy]] = {
    "simple": SimpleStrategy,
    "standard": StandardStrategy,
    "enterprise": EnterpriseStrategy,
}

# Singleton instances (stateless strategies — safe to reuse)
_STRATEGY_INSTANCES: dict[str, PayrollStrategy] = {
    k: cls() for k, cls in _STRATEGY_MAP.items()
}


def resolve_strategy(calculation_mode: str | None = None) -> PayrollStrategy:
    """Return the strategy instance for the given calculation mode.

    Falls back to ``StandardStrategy`` for unknown / ``None`` modes.
    """
    key = (calculation_mode or "standard").lower().strip()
    return _STRATEGY_INSTANCES.get(key, _STRATEGY_INSTANCES["standard"])


def calculate_payroll(
    ctx: PayrollContext,
    calculation_mode: str | None = None,
) -> PayrollResult:
    """Convenience entry point — resolve strategy and calculate in one call.

    This is the single function that the rest of the payroll module should
    call.  It replaces the old ``_calculate_employee_monthly_payroll()``
    and the duplicated logic in ``preview_payroll_run``.
    """
    key = (calculation_mode or "standard").lower().strip()
    ctx.trace_id = ctx.trace_id or uuid.uuid4().hex
    logger = logging.getLogger("zoiko")
    # DEBUG, not INFO: a full payroll run calls this once per employee, so an
    # always-on per-employee log line here would flood production logs.
    logger.debug(
        "[payroll-calc trace_id=%s] country=%s mode=%s starting",
        ctx.trace_id, ctx.country, key,
    )
    # Owner decision 2026-12-10: Simple Payroll (gross minus unpaid leave, no statutory
    # deductions) is available in EVERY country - small companies that handle tax and
    # social security outside the platform choose it in Payroll Policy. The former
    # per-country refusals (DE FR IE NL MX BR ZA JP NZ PL MY BE AE ES) are removed;
    # Standard / Enterprise still run each country's full statutory engine.

    strategy = resolve_strategy(calculation_mode)
    try:
        result = _calculate_with_overtime_treatment(strategy, ctx)
    except Exception:
        logger.warning(
            "[payroll-calc trace_id=%s] country=%s mode=%s failed",
            ctx.trace_id, ctx.country, key,
        )
        raise
    result.trace_id = ctx.trace_id
    return result


OVERTIME_INCOME_TAX_ONLY = "INCOME_TAX_ONLY"
OVERTIME_NOT_TAXED = "NOT_TAXED"

# Per country: what its INCOME TAX is in a PayrollResult. With "Income tax on overtime" on, these come from the calculation WITH
# overtime and everything else from the calculation without it.
#   amount: the income tax inside the employee's deductions - a field, ("a", "-b") for a minus b, or ("record", "key") for a value
#           inside a dict field. The difference between the two calculations is the extra deduction.
#   copy:   its breakdown / projection fields, kept consistent with that amount.
#   totals: combined employee totals that already contain the income tax (they move by the same difference).
#   records: {dict field: keys} - year-to-date / result records whose income-tax keys come from the overtime calculation.
# A country not listed uses _DEFAULT_INCOME_TAX (income tax in `tds`, as the general calculator and most countries return it; 0 where
# there is no income tax: Cayman, Bahamas, UAE). Countries with their own overtime engine (overtime.COUNTRY_MANAGED) never get here.
_DEFAULT_INCOME_TAX = {"amount": "tds", "copy": ("tds", "annual_tax", "taxable_income_annual")}
OVERTIME_INCOME_TAX_FIELDS: dict[str, dict] = {
    "IN": {"amount": "tds", "copy": ("tds", "annual_tax", "surcharge", "cess", "taxable_income_annual", "in_calculation_snapshot")},
    "UK": _DEFAULT_INCOME_TAX,
    "US": {"amount": "tds", "copy": ("tds", "federal_income_tax", "state_income_tax", "local_tax", "annual_tax", "taxable_income_annual")},
    "CA": {"amount": "tds", "copy": ("tds", "federal_income_tax", "state_income_tax", "local_tax", "annual_tax", "taxable_income_annual",
                                     "option2_cumulative_gross_after", "option2_periods_elapsed_after",
                                     "option2_federal_tax_withheld_after", "option2_provincial_tax_withheld_after")},
    "AU": _DEFAULT_INCOME_TAX,
    # Ireland: PAYE only (USC and PRSI are contributions here: ie_employee_total, ie_ytd_after stay on the regular pay).
    "IE": {"amount": "tds", "copy": ("tds", "ie_paye", "ie_paye_basis", "ie_paye_unrounded", "ie_standard_rate_pay", "ie_higher_rate_pay",
                                     "ie_tax_credit_applied", "annual_tax", "taxable_income_annual")},
    # France: PAS (tds) is also inside fr_employee_total; the RGDU / CSG accumulators (fr_ytd_after) are contributions.
    "FR": {"amount": "tds", "copy": ("tds", "fr_pas_withheld", "fr_pas_rate_type", "fr_pas_rate_pct", "fr_pas_rate_id"),
           "totals": ("fr_employee_total",)},
    # Sweden: preliminary tax is inside se_employee_total (no tds).
    "SE": {"amount": "se_preliminary_tax", "copy": ("se_preliminary_tax", "se_tax_strategy", "se_withholding_unrounded", "se_tax_table",
                                                    "se_tax_column", "se_tax_status"),
           "totals": ("se_employee_total",)},
    # Switzerland: withholding tax (QST) is inside ch_employee_total and the ch_result record.
    "CH": {"amount": ("ch_result", "ch_qst_total"), "totals": ("ch_employee_total",),
           "records": {"ch_result": ("ch_qst_periodic", "ch_qst_aperiodic", "ch_qst_total", "ch_qst_model", "ch_qst_determination_periodic",
                                     "ch_qst_determination_aperiodic")}},
    # Italy: IRPEF withheld less any refund is inside it_employee_total; its YTD taxable / withheld pair is it_ytd_after["it_irpef"].
    # The tax-wedge sum, local surtaxes and INPS stay on the regular pay.
    "IT": {"amount": ("it_irpef", "-it_irpef_refund"),
           "copy": ("it_taxable_income", "it_irpef", "it_irpef_refund", "it_irpef_annual", "it_irpef_gross_annual", "it_detrazione_lavoro"),
           "totals": ("it_employee_total",), "records": {"it_ytd_after": ("it_irpef",)}},
}


def _income_tax_spec(country: str | None) -> dict:
    c = (country or "").strip().upper()
    return OVERTIME_INCOME_TAX_FIELDS.get("UK" if c == "GB" else c, _DEFAULT_INCOME_TAX)


def _income_tax_amount(result: PayrollResult, amount) -> Decimal:
    if isinstance(amount, str):
        return getattr(result, amount, None) or Decimal("0")
    first, second = amount
    if second.startswith("-"):
        return (getattr(result, first, None) or Decimal("0")) - (getattr(result, second[1:], None) or Decimal("0"))
    record = getattr(result, first, None) or {}
    return Decimal(str(record.get(second) or 0))


def _calculate_with_overtime_treatment(strategy: PayrollStrategy, ctx: PayrollContext) -> PayrollResult:
    """strategy.calculate(ctx), with policy overtime kept out of statutory contributions (ctx.overtime_tax_mode).

    Nothing changes when there is no overtime or no mode. Otherwise the country is calculated on the REGULAR pay (overtime taken out of
    gross): every contribution, levy, year-to-date total and the unpaid-leave day rate come from that. The overtime is then added to gross
    and to net pay. INCOME_TAX_ONLY also calculates the pay WITH overtime and takes only the country's income tax from it
    (OVERTIME_INCOME_TAX_FIELDS), so the income tax is the country's own tax on the month's full pay; the difference is the only extra
    deduction. NOT_TAXED adds nothing."""
    mode = ctx.overtime_tax_mode
    overtime = ctx.overtime or Decimal("0")
    if overtime <= 0 or mode not in (OVERTIME_INCOME_TAX_ONLY, OVERTIME_NOT_TAXED):
        return strategy.calculate(ctx)
    spec = _income_tax_spec(ctx.country)

    regular = strategy.calculate(dataclasses.replace(ctx, gross=ctx.gross - overtime, overtime=Decimal("0"), overtime_tax_mode=None))
    regular_tax = _income_tax_amount(regular, spec["amount"])
    extra_tax = Decimal("0")
    facts = {"mode": mode, "overtime": str(overtime), "incomeTaxWithoutOvertime": str(regular_tax)}
    if mode == OVERTIME_INCOME_TAX_ONLY:
        with_overtime = strategy.calculate(dataclasses.replace(ctx, overtime_tax_mode=None))
        overtime_tax = _income_tax_amount(with_overtime, spec["amount"])
        extra_tax = overtime_tax - regular_tax
        for field in spec.get("copy", ()):
            setattr(regular, field, getattr(with_overtime, field))
        for field in spec.get("totals", ()):
            setattr(regular, field, (getattr(regular, field, None) or Decimal("0")) + extra_tax)
        for record, keys in spec.get("records", {}).items():
            mine, theirs = getattr(regular, record, None), getattr(with_overtime, record, None)
            if isinstance(mine, dict) and isinstance(theirs, dict):
                merged = {**mine, **{k: theirs[k] for k in keys if k in theirs}}
                for field in spec.get("totals", ()):
                    if field in merged and merged[field] is not None:
                        merged[field] = Decimal(str(merged[field])) + extra_tax
                setattr(regular, record, merged)
        facts["incomeTaxWithOvertime"] = str(overtime_tax)
    facts["overtimeIncomeTax"] = str(extra_tax)
    facts["applied"] = mode

    regular.gross = (regular.gross or Decimal("0")) + overtime
    regular.overtime = overtime
    regular.total_deductions = (regular.total_deductions or Decimal("0")) + extra_tax
    regular.net_pay = max(_round2((regular.net_pay or Decimal("0")) + overtime - extra_tax), Decimal("0"))
    regular.overtime_tax = facts
    return regular


def build_context_from_employee(
    employee,
    gross: Decimal,
    basic: Decimal,
    hra: Decimal = Decimal("0"),
    special_allowance: Decimal = Decimal("0"),
    overtime: Decimal = Decimal("0"),
    additional_compensation: Decimal = Decimal("0"),
    unpaid_leave_days: int = 0,
    country: str = "IN",
    rate_map: dict | None = None,
    slabs: list | None = None,
    code_wages_rules: dict | None = None,
    epf_base_rules: dict | None = None,
    pf_on_full_basic: bool = False,
    esi_base_rules: dict | None = None,
    pt_base_rules: dict | None = None,
    ca_taxability_rules: dict | None = None,
    us_taxability_rules: dict | None = None,
    au_taxability_rules: dict | None = None,
    other_income_for_tds: Decimal = Decimal("0"),
    tds_already_deducted: Decimal = Decimal("0"),
    annual_claims_total: Decimal = Decimal("0"),
    annual_perquisites_total: Decimal = Decimal("0"),
    payroll_days: int = PAYROLL_DAYS,
    calendar_days: int | None = None,
    work_state: str | None = None,
    state_rate_map: dict | None = None,
    state_slabs: list | None = None,
    employer_tax_profiles: dict | None = None,
    reciprocity_suppresses_work_state: bool = False,
    resident_state_rate_map: dict | None = None,
    resident_state_slabs: list | None = None,
    locality_rate=None,
    residence_locality_rate=None,
    germany_statutory_profile=None,
    germany_pap_asset=None,
    germany_health_fund=None,
    germany_u1_tariff=None,
    germany_ceiling_gkv_pv=None,
    germany_ceiling_rv_alv=None,
    germany_pv_configuration=None,
    germany_employee_id: int | None = None,
    germany_organization_id: int | None = None,
    germany_payroll_date=None,
    germany_sonstb=None,
    germany_earning_taxability: dict | None = None,
    germany_church_tax_exception=None,
    germany_minijob_midijob_parameters: dict | None = None,
    germany_employer_state: str | None = None,
    ytd_pensionable_earnings: Decimal | None = None,
    ytd_cpp2_pensionable_earnings: Decimal | None = None,
    ytd_insurable_earnings: Decimal | None = None,
    ytd_basic_exemption_used: Decimal | None = None,
    ytd_ss_wages_before: Decimal | None = None,
    ytd_futa_wages_before: Decimal | None = None,
    ytd_medicare_wages_before: Decimal | None = None,
    ytd_sg_qualifying_earnings_before: Decimal | None = None,
    ytd_whm_earnings_before: Decimal | None = None,
    # Puerto Rico YTD wage bases (service._load_pr_ytd returns these five kwargs). They were on
    # PayrollContext and in the loader but missing here, so a PR preview/run raised TypeError.
    ytd_pr_ss_wages_before: Decimal | None = None,
    ytd_pr_medicare_wages_before: Decimal | None = None,
    ytd_pr_futa_wages_before: Decimal | None = None,
    ytd_pr_unemployment_wages_before: Decimal | None = None,
    ytd_pr_sinot_wages_before: Decimal | None = None,
    ytd_ky_mandatory_pensionable_earnings_before: Decimal | None = None,
    ytd_cpf_ow_subject_before: Decimal | None = None,
    ytd_cpf_aw_subject_before: Decimal | None = None,
    ytd_cpf_aw_paid_before: Decimal | None = None,
    sgp_aw_ledger: list | None = None,
    sgp_employer_hires_foreign_workers: bool | None = None,
    sgp_cpf_wage_classification: dict | None = None,
    sgp_named_allowance_items: list | None = None,
    sgp_iras_classification: dict | None = None,
    sgp_overtime_facts: dict | None = None,
    sgp_deduction_orders: list | None = None,
    sgp_employment_facts: dict | None = None,
    sgp_month_to_date: list | None = None,
    hk_worker_facts: dict | None = None,
    hk_hours: dict | None = None,
    hk_rule_segments: dict | None = None,
    hk_earning_sources: dict | None = None,
    period_start=None,
    period_end=None,
    ytd_gy_paye_credit_before: Decimal | None = None,
    option2_cumulative_gross_before: Decimal | None = None,
    option2_periods_elapsed_before: int | None = None,
    option2_federal_tax_withheld_before: Decimal | None = None,
    option2_provincial_tax_withheld_before: Decimal | None = None,
    on_eht_ytd_remuneration_before: Decimal | None = None,
    jm_heart_ytd_remuneration_before: Decimal | None = None,
    appr_levy_ytd_pay_bill_before: Decimal | None = None,
    employer_ni_ytd_before: Decimal | None = None,
    bc_eht_ytd_remuneration_before: Decimal | None = None,
    mb_he_levy_ytd_remuneration_before: Decimal | None = None,
    nl_hapset_ytd_remuneration_before: Decimal | None = None,
    bc_eht_employer_classification: str | None = None,
    qc_hsf_ytd_remuneration_before: Decimal | None = None,
    qc_hsf_employer_category: str | None = None,
    au_state_payroll_tax_ytd_remuneration_before: Decimal | None = None,
    au_payroll_tax_regional_status: str | None = None,
    au_payroll_tax_charity_exempt: bool | None = None,
    au_national_taxable_wages_ytd_before: Decimal | None = None,
    au_statutory_deduction_orders: list | None = None,
    pay_date=None,
    ytd_director_ni_gross: Decimal | None = None,
    ytd_director_ni_employee_paid: Decimal | None = None,
    ytd_director_ni_employer_paid: Decimal | None = None,
    is_final_ni_period: bool = False,
    ni_category_override: str | None = None,
    france_inputs: dict | None = None,
    ireland_inputs: dict | None = None,
    sweden_inputs: dict | None = None,
    italy_inputs: dict | None = None,
    saudi_inputs: dict | None = None,
    netherlands_inputs: dict | None = None,
    mexico_inputs: dict | None = None,
    brazil_inputs: dict | None = None,
    south_africa_inputs: dict | None = None,
    japan_inputs: dict | None = None,
    nz_inputs: dict | None = None,
    poland_inputs: dict | None = None,
    malaysia_inputs: dict | None = None,
    belgium_inputs: dict | None = None,
    pay_frequency_override: str | None = None,
) -> PayrollContext:
    """Helper to build a PayrollContext from a PayrollEmployee ORM object
    and pre-computed salary components. Tax-profile fields (tax_code,
    ni_category, study_loan_plan/balance, church_tax_liable) are read
    directly off `employee` here rather than added as more explicit
    params to every caller — they're genuinely employee-sourced, exactly
    like the identity/bank fields _compute_payslip_values already reads
    straight off `employee` elsewhere."""
    return PayrollContext(
        gross=gross,
        basic=basic,
        hra=hra,
        special_allowance=special_allowance,
        overtime=overtime,
        additional_compensation=additional_compensation,
        unpaid_leave_days=unpaid_leave_days,
        payroll_days=payroll_days,
        calendar_days=calendar_days,
        country=country,
        rate_map=rate_map or {},
        slabs=slabs or [],
        code_wages_rules=code_wages_rules or {},
        epf_base_rules=epf_base_rules or {},
        pf_on_full_basic=bool(pf_on_full_basic),
        esi_base_rules=esi_base_rules or {},
        pt_base_rules=pt_base_rules or {},
        ca_taxability_rules=ca_taxability_rules or {},
        us_taxability_rules=us_taxability_rules or {},
        au_taxability_rules=au_taxability_rules or {},
        option2_cumulative_gross_before=option2_cumulative_gross_before,
        option2_periods_elapsed_before=option2_periods_elapsed_before,
        option2_federal_tax_withheld_before=option2_federal_tax_withheld_before,
        option2_provincial_tax_withheld_before=option2_provincial_tax_withheld_before,
        other_income_for_tds=other_income_for_tds,
        tds_already_deducted=tds_already_deducted,
        annual_claims_total=annual_claims_total,
        annual_perquisites_total=annual_perquisites_total,
        work_state=work_state,
        state_rate_map=state_rate_map or {},
        state_slabs=state_slabs or [],
        employer_tax_profiles=employer_tax_profiles or {},
        reciprocity_suppresses_work_state=reciprocity_suppresses_work_state,
        resident_state_rate_map=resident_state_rate_map or {},
        resident_state_slabs=resident_state_slabs or [],
        locality_rate=locality_rate,
        residence_locality_rate=residence_locality_rate,
        tax_code=getattr(employee, "tax_code", None),
        # ZP-TAX-UK-2026-27-001 §9.1/§9.3 gap-closure Part 2 (2026-09-09):
        # a derived category (from real Freeport/Investment Zone/veteran/
        # apprentice facts — see uk.py's derive_ni_category, called by
        # service.py's callers of this function) takes precedence over
        # the manually-set field when the caller supplies one; None
        # (every caller today, and every caller for any non-UK employee)
        # preserves the exact existing behavior.
        ni_category=ni_category_override or getattr(employee, "ni_category", None),
        study_loan_plan=getattr(employee, "study_loan_plan", None),
        study_loan_balance=getattr(employee, "study_loan_balance", None),
        has_postgrad_loan=bool(getattr(employee, "has_postgrad_loan", False)),
        church_tax_liable=bool(getattr(employee, "church_tax_liable", False)),
        tax_regime=getattr(employee, "tax_regime", None),
        # A non-monthly payroll run's own schedule wins over the employee's
        # stored frequency (the run's gross is CTC / that schedule's periods).
        pay_frequency=pay_frequency_override or getattr(employee, "pay_frequency", None) or "Monthly",
        au_tfn_status=getattr(employee, "au_tfn_status", None),
        au_residency_status=getattr(employee, "au_residency_status", None),
        au_tax_free_threshold_claimed=getattr(employee, "au_tax_free_threshold_claimed", None),
        au_medicare_levy_exemption=getattr(employee, "au_medicare_levy_exemption", None),
        au_withholding_variation_pct=getattr(employee, "au_withholding_variation_pct", None),
        au_extra_pay_calendar=getattr(employee, "au_extra_pay_calendar", None),
        au_sapto_category=getattr(employee, "au_sapto_category", None),
        w4_filing_status=getattr(employee, "w4_filing_status", None),
        w4_form_vintage=getattr(employee, "w4_form_vintage", None),
        w4_step2_checkbox=bool(getattr(employee, "w4_step2_checkbox", False)),
        w4_allowances_claimed=getattr(employee, "w4_allowances_claimed", None),
        is_nonresident_alien=bool(getattr(employee, "is_nonresident_alien", False)),
        w4_dependents_credit_annual=getattr(employee, "w4_dependents_credit_annual", None),
        w4_other_income_annual=getattr(employee, "w4_other_income_annual", None),
        w4_extra_withholding_per_period=getattr(employee, "w4_extra_withholding_per_period", None),
        ct_withholding_code=getattr(employee, "ct_withholding_code", None),
        nj_rate_table=getattr(employee, "nj_rate_table", None),
        ks_k4_dependents=getattr(employee, "ks_k4_dependents", None),
        residence_locality=getattr(employee, "residence_locality", None),
        state_income_tax_election_pct=getattr(employee, "state_income_tax_election_pct", None),
        germany_statutory_profile=germany_statutory_profile,
        germany_pap_asset=germany_pap_asset,
        germany_health_fund=germany_health_fund,
        germany_u1_tariff=germany_u1_tariff,
        germany_ceiling_gkv_pv=germany_ceiling_gkv_pv,
        germany_ceiling_rv_alv=germany_ceiling_rv_alv,
        germany_pv_configuration=germany_pv_configuration,
        germany_employee_id=germany_employee_id,
        germany_organization_id=germany_organization_id,
        germany_payroll_date=germany_payroll_date,
        germany_sonstb=germany_sonstb,
        germany_earning_taxability=germany_earning_taxability,
        germany_church_tax_exception=germany_church_tax_exception,
        germany_minijob_midijob_parameters=germany_minijob_midijob_parameters,
        germany_employer_state=germany_employer_state,
        td1_claim_amount=getattr(employee, "td1_claim_amount", None),
        provincial_td1_claim_amount=getattr(employee, "provincial_td1_claim_amount", None),
        qc_tp1015_claim_amount=getattr(employee, "qc_tp1015_claim_amount", None),
        td1_additional_tax=getattr(employee, "td1_additional_tax", None),
        lsvcc_investment_amount=getattr(employee, "lsvcc_investment_amount", None),
        cpp_qpp_election_status=getattr(employee, "cpp_qpp_election_status", None),
        cpp_election_effective_date=getattr(employee, "cpp_election_effective_date", None),
        date_of_birth=getattr(employee, "date_of_birth", None),
        gender=getattr(employee, "gender", None),
        tax_residency_status=getattr(employee, "tax_residency_status", None),
        is_director=bool(getattr(employee, "is_director", False)),
        director_ni_method=getattr(employee, "director_ni_method", None),
        ytd_director_ni_gross=ytd_director_ni_gross,
        ytd_director_ni_employee_paid=ytd_director_ni_employee_paid,
        ytd_director_ni_employer_paid=ytd_director_ni_employer_paid,
        is_final_ni_period=is_final_ni_period,
        pay_date=pay_date,
        ytd_pensionable_earnings=ytd_pensionable_earnings,
        ytd_cpp2_pensionable_earnings=ytd_cpp2_pensionable_earnings,
        ytd_insurable_earnings=ytd_insurable_earnings,
        ytd_basic_exemption_used=ytd_basic_exemption_used,
        ytd_ss_wages_before=ytd_ss_wages_before,
        ytd_futa_wages_before=ytd_futa_wages_before,
        ytd_medicare_wages_before=ytd_medicare_wages_before,
        ytd_sg_qualifying_earnings_before=ytd_sg_qualifying_earnings_before,
        ytd_whm_earnings_before=ytd_whm_earnings_before,
        ytd_pr_ss_wages_before=ytd_pr_ss_wages_before,
        ytd_pr_medicare_wages_before=ytd_pr_medicare_wages_before,
        ytd_pr_futa_wages_before=ytd_pr_futa_wages_before,
        ytd_pr_unemployment_wages_before=ytd_pr_unemployment_wages_before,
        ytd_pr_sinot_wages_before=ytd_pr_sinot_wages_before,
        ytd_ky_mandatory_pensionable_earnings_before=ytd_ky_mandatory_pensionable_earnings_before,
        ytd_cpf_ow_subject_before=ytd_cpf_ow_subject_before,
        ytd_cpf_aw_subject_before=ytd_cpf_aw_subject_before,
        ytd_cpf_aw_paid_before=ytd_cpf_aw_paid_before,
        sgp_aw_ledger=sgp_aw_ledger,
        sgp_employer_hires_foreign_workers=sgp_employer_hires_foreign_workers,
        sgp_cpf_wage_classification=sgp_cpf_wage_classification,
        sgp_named_allowance_items=sgp_named_allowance_items,
        sgp_iras_classification=sgp_iras_classification,
        sgp_overtime_facts=sgp_overtime_facts,
        sgp_deduction_orders=sgp_deduction_orders,
        sgp_employment_facts=sgp_employment_facts,
        sgp_month_to_date=sgp_month_to_date,
        hk_worker_facts=hk_worker_facts,
        hk_hours=hk_hours,
        hk_rule_segments=hk_rule_segments,
        hk_earning_sources=hk_earning_sources,
        period_start=period_start,
        period_end=period_end,
        date_of_joining=getattr(employee, "date_of_joining", None),
        date_of_leaving=getattr(employee, "date_of_leaving", None),
        # United Arab Emirates (ZP-AE-ENG-001): the routing facts the UAE
        # calculator reads (nationality, pension scheme, end-of-service regime,
        # ...) straight from the employee's own fields. None for other countries.
        ae_facts=({**(getattr(employee, "compliance_fields", None) or {}),
                   "work_state": getattr(employee, "work_state", None)}
                  if (country or "").upper() == "AE" else None),
        # Spain (ZP-ES-ENG-001): contract type, contribution group, extra-pay
        # policy, AT/EP rate, Modelo 145 facts ... from the employee's own fields.
        es_facts=({**(getattr(employee, "compliance_fields", None) or {}),
                   "work_state": getattr(employee, "work_state", None)}
                  if (country or "").upper() == "ES" else None),
        employment_type=getattr(employee, "employment_type", None),
        # Singapore CPF cohort facts — dedicated columns fed from
        # compliance_fields via SGEmployeeValidation.FIELD_COLUMN_MAP.
        sgp_cpf_residency_status=getattr(employee, "sgp_cpf_residency_status", None),
        sgp_spr_effective_date=getattr(employee, "sgp_spr_effective_date", None),
        sgp_cpf_contribution_arrangement=getattr(employee, "sgp_cpf_contribution_arrangement", None),
        sgp_work_pass_type=getattr(employee, "sgp_work_pass_type", None),
        sgp_work_pass_issue_date=getattr(employee, "sgp_work_pass_issue_date", None),
        sgp_work_pass_end_date=getattr(employee, "sgp_work_pass_end_date", None),
        sgp_work_pass_end_reason=(getattr(employee, "compliance_fields", None) or {}).get("work_pass_end_reason"),
        sgp_shg_funds=getattr(employee, "sgp_shg_funds", None),
        sgp_wp_sector=getattr(employee, "sgp_wp_sector", None),
        sgp_wp_skill_level=getattr(employee, "sgp_wp_skill_level", None),
        sgp_wp_levy_tier=getattr(employee, "sgp_wp_levy_tier", None),
        ytd_gy_paye_credit_before=ytd_gy_paye_credit_before,
        on_eht_ytd_remuneration_before=on_eht_ytd_remuneration_before,
        jm_heart_ytd_remuneration_before=jm_heart_ytd_remuneration_before,
        appr_levy_ytd_pay_bill_before=appr_levy_ytd_pay_bill_before,
        employer_ni_ytd_before=employer_ni_ytd_before,
        bc_eht_ytd_remuneration_before=bc_eht_ytd_remuneration_before,
        mb_he_levy_ytd_remuneration_before=mb_he_levy_ytd_remuneration_before,
        nl_hapset_ytd_remuneration_before=nl_hapset_ytd_remuneration_before,
        bc_eht_employer_classification=bc_eht_employer_classification,
        qc_hsf_ytd_remuneration_before=qc_hsf_ytd_remuneration_before,
        qc_hsf_employer_category=qc_hsf_employer_category,
        au_state_payroll_tax_ytd_remuneration_before=au_state_payroll_tax_ytd_remuneration_before,
        au_payroll_tax_regional_status=au_payroll_tax_regional_status,
        au_payroll_tax_charity_exempt=au_payroll_tax_charity_exempt,
        au_national_taxable_wages_ytd_before=au_national_taxable_wages_ytd_before,
        au_statutory_deduction_orders=au_statutory_deduction_orders or [],
        # France (ZP-FR-ENG-001): the france_* context fields resolved by
        # service._resolve_france_calc_inputs (PAS, SIRET rate pack, YTD).
        **(france_inputs or {}),
        # Ireland (ZP-IE-ENG-001): the ireland_* context fields resolved by
        # service._resolve_ie_calc_inputs (frozen RPN snapshot, MyFutureFund
        # authority status, independent YTD bases, preflight PRSI class).
        **(ireland_inputs or {}),
        # Sweden (ZP-SE-ENG-001): sweden_statutory_profile + se_* context
        # fields resolved by service._resolve_se_calc_inputs.
        **(sweden_inputs or {}),
        # Italy (ZP-IT-ENG-001): italy_statutory_profile + it_* context fields
        # resolved by italy_service.resolve_it_calc_inputs.
        **(italy_inputs or {}),
        # Saudi Arabia (ZP-SA-ENG-001): sa_statutory_profile + sa_* context
        # fields resolved by saudi_arabia_service.resolve_sa_calc_inputs.
        **(saudi_inputs or {}),
        # Netherlands (ZP-NL-ENG-001): nl_statutory_profile + nl_* context
        # fields resolved by netherlands_service.resolve_nl_calc_inputs.
        **(netherlands_inputs or {}),
        # Mexico (ZP-MX-ENG-001): the mx_* context fields resolved by
        # mexico_service (Phase 6).
        **(mexico_inputs or {}),
        # Brazil (ZP-BR-ENG-001): the brazil_* context fields (brazil_inputs,
        # brazil_is_apprentice, ...) resolved by brazil_service (Phase 6
        # calc_inputs). Keys are PayrollContext field names.
        **(brazil_inputs or {}),
        # South Africa (ZP-ZA-ENG-001): za_statutory_profile + za_* context
        # fields resolved by south_africa_service (Phase 5 calc_inputs).
        **(south_africa_inputs or {}),
        # Japan (ZP-JP-ENG-001): jp_worker_tax_profile, jp_employer_registration,
        # jp_social_insurance_enrollment, jp_employment_insurance_profile,
        # jp_resident_tax_assessments and jp_* context fields resolved by
        # japan_service (Phase 5 calc_inputs).
        **(japan_inputs or {}),
        # New Zealand (ZP-NZ-ENG-001): nz_* context fields resolved by
        # new_zealand_service.calc_inputs as of the run's payday (NZ-008).
        **(nz_inputs or {}),
        # Poland (ZP-PL-ENG-001): pl_* context fields resolved by
        # poland_service.calc_inputs as of the run's pay date (Phase 4).
        **(poland_inputs or {}),
        # Malaysia (ZP-MY-ENG-001): my_* context fields resolved by
        # malaysia_service.calc_inputs as of the run's pay date (Phase 5).
        **(malaysia_inputs or {}),
        # Belgium (ZP-BE-ENG-001 Block A3): be_* context fields resolved by
        # belgium_service.calc_inputs as of the run's pay date.
        **(belgium_inputs or {}),
    )
