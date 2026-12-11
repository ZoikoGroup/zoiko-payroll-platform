"""Belgium standard values: the statutory content configured IN CODE (owner
decision 2026-12-11: "make values configure in code itself only so that it can
go back to default").

BePack reads the resolved pack first. A key whose pack row is missing, empty
or the legacy PENDING placeholder — and a slab rule type with no pack rows in
force — falls back to the rows below. Every fallback is listed on the result
(``be_result["fallbacks"]``, code BE_STANDARD_VALUE) so a payslip shows which
figures came from the code standard. A pack value always wins; a pack row a
Super Admin recorded NOT_SUPPORTED still blocks its feature. Deleting the pack
value therefore goes back to the default.

Sources (2026):
  * FPS Finance, Annex III to the Royal Decree implementing the Income Tax
    Code 1992 (withholding 2026): key formula, professional-expense lump sum
    30 % max EUR 6 070, scale 26.75 / 42.80 / 48.15 / 53.50 %, base tax-free
    reduction EUR 2 987.98 (to 31 Oct 2026) / EUR 3 089.63 (from 1 Nov 2026),
    reductions for dependent children, exceptional-pay rates, fiscal work
    bonus 33.14 % (part A) and 52.54 % / 63 % (part B, from 1 Aug 2026).
  * ONSS administrative instructions 2026: employer basic contribution
    19.88 % (category 000, worker codes 015 / 495), wage moderation 5.12 %,
    employee contribution 13.07 %, social work bonus parts A / B per window
    (1 Apr 2026, 1 Jul 2026, 1 Sep 2026), asbestos fund 0.01 % to
    30 Sep 2026, special work-accident fund 0.02 %.
  * Public holidays: Law of 4 Jan 1974 (ten statutory days), 2026 / 2027 dates.

Known simplifications (shown as fallbacks, never silent):
  * Social work bonus January-March 2026 uses the 1 April 2026 scale.
  * Social work bonus is for a full-time worker (no part-time pro rata).
  * Annex III: the monthly amount is not rounded to the EUR 15 bracket and the
    other reductions (single parent, disabled spouse, ...) are not applied.
  * Overtime withholding: no reduction (more is withheld, never less).
  * Index-centime limitation and arrears (previous-year average rate) have no
    standard value: they still block when they apply.

Pure: no ORM, no clock.
"""
from __future__ import annotations

from app.modules.payroll.engine.countries import belgium_content as content

STANDARD_VALUE = "BE_STANDARD_VALUE"
SOURCE = "ZOIKO-BE-STANDARD-2026"

_ANNEX3 = "FPS Finance Annex III 2026"
_ONSS = "ONSS instructions 2026"


# ── scalar rows (ContributionRate shape) ──────────────────────────────────
def _row(key, *, text=None, employee=None, employer=None, flat=None, start=None, end=None, source=_ONSS):
    return {"component_key": key, "text_value": text, "employee_rate_pct": employee, "employer_rate_pct": employer,
            "flat_amount": flat, "effective_from": start, "effective_to": end, "label": f"standard: {source}"}


_SCALARS = [
    # scope
    _row("be_supported_pay_frequencies", text="MONTHLY", source="release-1 scope (G-11)"),
    _row("be_supported_pay_bases", text="SALARIED,HOURLY", source="release-1 scope (BE-004)"),
    _row("be_supported_worker_categories", text="MANUAL,EMPLOYEE", source="release-1 scope (D6)"),
    _row("be_supported_contract_types", text="INDEFINITE,FIXED_TERM,SPECIFIC_WORK,REPLACEMENT",
         source="release-1 scope (G-23)"),
    _row("be_onss_supported_employer_categories", text="000", source=_ONSS + " (ordinary employer)"),
    _row("be_onss_supported_worker_codes", text="015,495", source=_ONSS + " (ordinary manual / white-collar)"),
    _row("be_onss_manual_base_categories", text="MANUAL", source=_ONSS + " (108 % base)"),
    # rounding
    _row("be_rounding_onss", text="CENT_HALF_UP"),
    _row("be_rounding_withholding", text="CENT_HALF_UP", source=_ANNEX3),
    _row("be_rounding_holiday", text="CENT_HALF_UP"),
    # withholding policy
    _row("be_wht_applicability_rule", text="ANNEX3_RESIDENT", source=_ANNEX3),
    _row("be_wht_taxable_basis_rule", text="GROSS_MINUS_ONSS", source=_ANNEX3),
    _row("be_wht_period_strategy", text="ANNUALISE_MONTHLY", source=_ANNEX3),
    _row("be_wht_nonresident_rule", text=content.NOT_SUPPORTED, source="release-1 scope (G-27)"),
    # ONSS
    _row("be_onss_employee_rate", employee="13.07"),
    _row("be_onss_manual_base_uplift", employee="8"),
    _row("be_onss_wage_moderation", employer="5.12"),
    _row("be_onss_special_160", employer="1.60"),
    _row("be_onss_pension_special", employer="8.86"),
    _row("be_red_structural", text=content.NOT_SUPPORTED, source="release-1 scope (G-27)"),
    _row("be_red_target_group", text=content.NOT_SUPPORTED, source="release-1 scope (G-27)"),
    # holiday pay
    _row("be_hol_entitlement_weeks", flat="4", source="annual holiday laws"),
    _row("be_hol_wc_simple_rule", text="CONTINUED_SALARY", source="annual holiday laws"),
    _row("be_hol_wc_double_pct", employee="92", source="annual holiday laws"),
    _row("be_hol_wc_double_contribution_rule", text="ONSS_ON_DOUBLE_PAY", source="annual holiday laws"),
    _row("be_hol_manual_quarterly_contribution", employer="5.57"),
    _row("be_hol_manual_annual_debit", employer="10.27"),
    # wages and working time
    _row("be_wage_rmmmg", flat="2233.61", source="CNT/NAR CCT 43 (RMMMG, 1 Jul 2026)"),
    _row("be_wage_rmmmg_min_age", flat="18", source="CNT/NAR CCT 43"),
    _row("be_wage_index_centime_threshold", flat="4000", source="CP 200 indexation 2026"),
    _row("be_wage_norm_margin", employer="0", source="wage norm 2025-2026"),
    _row("be_wt_daily_limit_hours", flat="8", source="Labour Act 1971"),
    _row("be_wt_weekly_limit_hours", flat="40", source="Labour Act 1971"),
    _row("be_wt_weekly_reduced_hours", flat="38", source="Labour Act 1971"),
    _row("be_ot_threshold_rule", text="ANNUAL_HOURS_LIMIT", source="Labour Act 1971"),
    _row("be_ot_premium_weekday", employee="50", source="Labour Act 1971"),
    _row("be_ot_premium_sunday_holiday", employee="100", source="Labour Act 1971"),
    # absence
    _row("be_abs_wc_guaranteed_days", flat="30", source="Employment Contracts Act 1978"),
    _row("be_abs_wc_guaranteed_pct", employer="100", source="Employment Contracts Act 1978"),
    _row("be_abs_relapse_window_weeks", flat="8", source="Employment Contracts Act 1978 (from 1 Jan 2026)"),
    _row("be_abs_maternity_weeks", flat="15", source="Labour Act 1971"),
    _row("be_abs_birth_leave_days", flat="20", source="Employment Contracts Act 1978"),
    _row("be_abs_birth_leave_window_months", flat="4", source="Employment Contracts Act 1978"),
    _row("be_abs_birth_leave_employer_days", flat="3", source="Employment Contracts Act 1978"),
]

# Slab keys whose marker is SLAB_ROWS in the standard (their rows are below).
_SLAB_MARKERS = ("be_wht_annex3_regular_scale", "be_wht_annex3_amendment_2026", "be_wht_family_reductions",
                 "be_wht_fiscal_work_bonus", "be_wht_exceptional_rule", "be_wht_holiday_pay_rule",
                 "be_wht_overtime_rule", "be_onss_employer_base_rate", "be_onss_fund_contributions",
                 "be_red_social_work_bonus", "be_ot_compensatory_rest_rule", "be_public_holidays")
_SCALARS += [_row(key, text=content.SLAB_ROWS) for key in _SLAB_MARKERS]


# ── slab rows (TaxSlab shape) ─────────────────────────────────────────────
def _slab(key, *, low="0", high=None, pct="0", flat=None, formula=None, name=None, dims=None, start=None, end=None,
          source=_ONSS):
    return {"rule_type": content.RULE_TYPES[key], "filing_status": dims, "min_amount": low, "max_amount": high,
            "rate_pct": pct, "flat_amount": flat, "formula_expression": formula, "tax_formula": name or key,
            "rate_label": f"standard: {source}", "effective_from": start, "effective_to": end, "sort_order": 0}


# Annex III 2026 key formula on the monthly taxable x (gross - ONSS):
#   annual = 12x; net = annual - min(30 % of annual, 6 070); tax on net by the
#   scale; minus the base tax-free reduction; / 12.
def _annex3_scale(base_reduction: str) -> str:
    net = "(12 * x - min(12 * x * 0.30, 6070))"
    tax = (f"({net} * 0.2675 if {net} <= 16710 else "
           f"(4469.93 + ({net} - 16710) * 0.4280 if {net} <= 29500 else "
           f"(9944.05 + ({net} - 29500) * 0.4815 if {net} <= 51050 else "
           f"20320.38 + ({net} - 51050) * 0.5350)))")
    return f"max(0, {tax} - {base_reduction}) / 12"


# Annex III 2026 reductions for dependent children, annual tax -> monthly (/12).
_CHILDREN_TO_OCT = ("624", "1656", "4404", "7620", "11100", "14592", "18120", "21996")
_CHILDREN_EXTRA_TO_OCT = "3864"
_CHILDREN_FROM_NOV = ("684", "1644", "4344", "7488", "10884", "14292", "17712", "21492")
_CHILDREN_EXTRA_FROM_NOV = "3780"


def _children(amounts, extra, start, end) -> list:
    rows = [_slab("be_wht_family_reductions", low="0", high="1", flat="0", start=start, end=end, source=_ANNEX3)]
    for count, annual in enumerate(amounts, start=1):
        rows.append(_slab("be_wht_family_reductions", low=str(count), high=str(count + 1),
                          formula=f"{annual} / 12", start=start, end=end, source=_ANNEX3))
    rows.append(_slab("be_wht_family_reductions", low=str(len(amounts) + 1),
                      formula=f"({amounts[-1]} + (x - {len(amounts)}) * {extra}) / 12", start=start, end=end,
                      source=_ANNEX3))
    return rows


# Annex III 2026 exceptional remuneration: rate by the annual normal gross
# (reference). (upper bound, holiday-pay %, other exceptional pay %).
_EXCEPTIONAL = (("10675", "0", "0"), ("13660", "19.17", "23.22"), ("17375", "21.20", "25.23"),
                ("20840", "26.25", "30.28"), ("23580", "31.30", "35.33"), ("26340", "34.33", "38.36"),
                ("31830", "36.34", "40.38"), ("34640", "39.37", "43.41"), ("45860", "42.39", "46.44"),
                ("59900", "47.44", "51.48"), (None, "53.50", "53.50"))


def _holiday_pay_formula() -> str:
    text = "amount * 0.5350"
    for upper, holiday, _other in reversed(_EXCEPTIONAL[:-1]):
        text = f"(amount * {holiday} / 100 if reference <= {upper} else {text})"
    return text


def _exceptional_bands() -> list:
    rows, low = [], "0"
    for upper, _holiday, other in _EXCEPTIONAL:
        rows.append(_slab("be_wht_exceptional_rule", low=low, high=upper, pct=other, source=_ANNEX3))
        low = upper
    return rows


# ONSS social work bonus (employee reduction), per window. S = monthly wage at
# 100 % (variable ``wage``), ``manual`` = 1 for a manual worker (108 % base).
# (start, end, {category: ((A full, A S1, A coeff), (B full, B S1, B coeff))})
_SOCIAL_BONUS = (
    (None, "2026-06-30", {"EMPLOYEE": (("125.04", "2880.32", "0.2738"), ("168.62", "2255.50", "0.2699")),
                          "MANUAL": (("135.04", "2880.32", "0.2957"), ("182.11", "2255.50", "0.2915"))}),
    ("2026-07-01", "2026-08-31", {"EMPLOYEE": (("127.54", "2937.93", "0.3196"), ("171.99", "2300.62", "0.2699")),
                                  "MANUAL": (("137.74", "2937.93", "0.3452"), ("185.75", "2300.62", "0.2915"))}),
    ("2026-09-01", None, {"EMPLOYEE": (("127.54", "2937.93", "0.2739"), ("171.99", "2300.62", "0.2699")),
                          "MANUAL": (("137.74", "2937.93", "0.2958"), ("185.75", "2300.62", "0.2915"))}),
)


def _part(full, s1, coeff) -> str:
    return f"max(0, min({full}, {full} - {coeff} * (wage - {s1})))"


def social_bonus_parts(window: dict) -> tuple:
    """(part A text, part B text) as formulas in wage / manual."""
    (ea, eb), (ma, mb) = window["EMPLOYEE"], window["MANUAL"]
    part_a = f"({_part(*ma)} if manual == 1 else {_part(*ea)})"
    part_b = f"({_part(*mb)} if manual == 1 else {_part(*eb)})"
    return part_a, part_b


def _social_bonus_rows() -> list:
    rows = []
    for start, end, window in _SOCIAL_BONUS:
        part_a, part_b = social_bonus_parts(window)
        rows.append(_slab("be_red_social_work_bonus", formula=f"{part_a} + {part_b}", start=start, end=end))
    return rows


# Fiscal work bonus: 33.14 % of the part-A reduction granted + 52.54 % (to
# 31 Jul 2026) / 63 % (from 1 Aug 2026) of the part-B reduction granted. The
# social bonus is capped on part B first, so part A granted = min(A, bonus).
def _fiscal_rows() -> list:
    rows = []
    windows = ((None, "2026-06-30", _SOCIAL_BONUS[0][2], "0.5254"),
               ("2026-07-01", "2026-07-31", _SOCIAL_BONUS[1][2], "0.5254"),
               ("2026-08-01", "2026-08-31", _SOCIAL_BONUS[1][2], "0.63"),
               ("2026-09-01", None, _SOCIAL_BONUS[2][2], "0.63"))
    for start, end, window, pct_b in windows:
        part_a, _part_b = social_bonus_parts(window)
        granted_a = f"min({part_a}, social_bonus)"
        rows.append(_slab("be_wht_fiscal_work_bonus", formula=f"0.3314 * {granted_a} + {pct_b} * "
                                                              f"(social_bonus - {granted_a})",
                          start=start, end=end, source=_ANNEX3))
    return rows


_EMPLOYER = (("000", "015"), ("000", "495"))


def _employer_rows() -> list:
    rows = []
    for ec, wc in _EMPLOYER:
        dims = content.format_dimension(EC=ec, WC=wc)
        rows.append(_slab("be_onss_employer_base_rate", pct="19.88", dims=dims))
        rows.append(_slab("be_onss_fund_contributions", pct="0.02", dims=dims, name="ACCIDENTS_SPECIAL"))
        rows.append(_slab("be_onss_fund_contributions", pct="0.01", dims=dims, name="ASBESTOS_FUND",
                          end="2026-09-30"))
    return rows


_HOLIDAYS = {
    2026: (("2026-01-01", "New Year's Day"), ("2026-04-06", "Easter Monday"), ("2026-05-01", "Labour Day"),
           ("2026-05-14", "Ascension Day"), ("2026-05-25", "Whit Monday"), ("2026-07-21", "National Day"),
           ("2026-08-15", "Assumption Day"), ("2026-11-01", "All Saints' Day"), ("2026-11-11", "Armistice Day"),
           ("2026-12-25", "Christmas Day")),
    2027: (("2027-01-01", "New Year's Day"), ("2027-03-29", "Easter Monday"), ("2027-05-01", "Labour Day"),
           ("2027-05-06", "Ascension Day"), ("2027-05-17", "Whit Monday"), ("2027-07-21", "National Day"),
           ("2027-08-15", "Assumption Day"), ("2027-11-01", "All Saints' Day"), ("2027-11-11", "Armistice Day"),
           ("2027-12-25", "Christmas Day")),
}


def _holiday_rows() -> list:
    return [{"rule_type": content.PUBLIC_HOLIDAY_RULE, "effective_from": day, "effective_to": day, "tax_formula": name,
             "rate_label": "standard: Law of 4 Jan 1974", "min_amount": "0"}
            for days in _HOLIDAYS.values() for day, name in days]


_SLABS = [
    _slab("be_wht_annex3_regular_scale", formula=_annex3_scale("2987.98"), end="2026-10-31", source=_ANNEX3),
    _slab("be_wht_annex3_regular_scale", formula=_annex3_scale("3089.63"), start="2026-11-01", source=_ANNEX3),
    _slab("be_wht_annex3_amendment_2026", formula="tax", source=_ANNEX3),
    *_children(_CHILDREN_TO_OCT, _CHILDREN_EXTRA_TO_OCT, None, "2026-10-31"),
    *_children(_CHILDREN_FROM_NOV, _CHILDREN_EXTRA_FROM_NOV, "2026-11-01", None),
    *_fiscal_rows(),
    *_exceptional_bands(),
    _slab("be_wht_holiday_pay_rule", formula=_holiday_pay_formula(), source=_ANNEX3),
    _slab("be_wht_overtime_rule", formula="tax", source=_ANNEX3 + " (no overtime reduction applied)"),
    *_employer_rows(),
    *_social_bonus_rows(),
    _slab("be_ot_compensatory_rest_rule", formula="overtime", source="Labour Act 1971"),
    *_holiday_rows(),
]

# Earning classification (component -> treatment per obligation, in
# content.OBLIGATIONS order; I = INCLUDED, E = EXCLUDED). PROFIT_SHARING has no
# standard (its own regime): it stays REVIEW and blocks when paid.
_CLASSES = {
    "SALARY": "IIIIEIIIII",
    "HOURLY_PAY": "IIIIEIIIII",
    "OVERTIME_PREMIUM": "IIIIEEEEEI",
    "SUNDAY_HOLIDAY_PREMIUM": "IIIIEEEEEI",
    "SECTOR_PREMIUM": "IIIIEIIEII",
    "BONUS": "IIIEIEEEEI",
    "THIRTEENTH_MONTH": "IIIEIEEEEI",
    "HOLIDAY_PAY_SIMPLE": "IIEIEEEEEI",
    "HOLIDAY_PAY_DOUBLE": "IEEEIEEEEI",
    "DEPARTURE_HOLIDAY_PAY": "IEEEIEEEEI",
    "GUARANTEED_SALARY": "IIIIEIEEEI",
    "BIRTH_LEAVE_PAY": "IIIIEIEEEI",
    "BENEFIT_IN_KIND": "IIEIEEEEEI",
    "MEAL_VOUCHER_EMPLOYER": "EEEEEEEEEE",
    "ECOCHEQUE": "EEEEEEEEEE",
    "REIMBURSEMENT": "EEEEEEEEEE",
    "ARREARS": "IIIEIEEEEI",
}
EARNING_CLASSES = {(obligation, component): ("INCLUDED" if flags[i] == "I" else "EXCLUDED")
                   for component, flags in _CLASSES.items() for i, obligation in enumerate(content.OBLIGATIONS)}


def scalar_rows(key: str) -> list:
    return [r for r in _SCALARS if r["component_key"] == key]


def slab_rows(rule_type: str) -> list:
    return [r for r in _SLABS if r["rule_type"] == rule_type]


def all_scalar_rows() -> list:
    return list(_SCALARS)


def all_slab_rows() -> list:
    return list(_SLABS)


# ── standard facts: missing Belgian records (owner decision D2, 2026-12-11) ─
# An employee with no Belgian record still calculates: the record that is
# missing is filled with the ordinary case below, and every filled fact is a
# fallback on the payslip. A recorded fact always wins.
STANDARD_EMPLOYER_CATEGORY = "000"                   # ONSS: ordinary private-sector employer
STANDARD_WORKER_CODES = {"EMPLOYEE": "495", "MANUAL": "015"}
STANDARD_JOINT_COMMITTEE = "200"                     # auxiliary joint committee for white-collar workers
STANDARD_WEEKLY_HOURS = "38"
STANDARD_FACTS = {"worker_category": "EMPLOYEE", "residency": "RESIDENT", "pay_basis": "SALARIED",
                  "contract_type": "INDEFINITE", "special_160": "NOT_APPLICABLE", "regime": "EFFECTIVE"}


def _active(record) -> bool:
    return isinstance(record, dict) and str(record.get("status") or "").upper() in ("ACTIVE", "SUPERSEDED")


def standard_records(registration, profile, classifications, schedules, note, declared=None) -> tuple:
    """(registration, profile, classifications, schedules) with the missing
    records / facts filled; note(key, detail) records each fallback. `declared`
    = the optional be_* facts of the employee record (import / form): they
    come before the standard values and are not fallbacks."""
    declared = {str(k).lower(): str(v).strip().upper() for k, v in (declared or {}).items() if str(v or "").strip()}

    def fact(name, standard, key, detail):
        if declared.get(name):
            return declared[name]
        note(key, detail)
        return standard

    if registration is None:
        registration = {"id": None, "legal_entity_id": None, "status": "ACTIVE", "verification_state": "VERIFIED",
                        "employer_category_code": STANDARD_EMPLOYER_CATEGORY,
                        "onss_special_160_status": STANDARD_FACTS["special_160"],
                        "effective_from": None, "effective_to": None}
        note("RECORD:employer_registration", "no Belgian employer registration: ordinary employer (category 000, "
                                             "1.60 % special contribution not applied)")
    else:
        registration = dict(registration)
        if not registration.get("employer_category_code"):
            registration["employer_category_code"] = STANDARD_EMPLOYER_CATEGORY
            note("FACT:employer_category_code", "employer category not recorded: 000")
        if str(registration.get("onss_special_160_status") or "").upper() not in ("APPLIES", "NOT_APPLICABLE"):
            registration["onss_special_160_status"] = STANDARD_FACTS["special_160"]
            note("FACT:onss_special_160_status", "1.60 % special contribution status not recorded: not applied")
        if _active(registration) and str(registration.get("verification_state") or "").upper() != "VERIFIED":
            registration["verification_state"] = "VERIFIED"
            note("FACT:verification_state", "the ACTIVE registration is used as verified (one-person records)")
    if profile is None:
        category = fact("be_worker_category", STANDARD_FACTS["worker_category"], "FACT:worker_category",
                        "worker category not recorded: EMPLOYEE (white-collar)")
        profile = {"id": None, "status": "ACTIVE", "worker_category": category,
                   "onss_worker_code": fact("be_worker_code", STANDARD_WORKER_CODES.get(category, "495"),
                                            "FACT:onss_worker_code", "ONSS worker code not recorded: "
                                            f"{STANDARD_WORKER_CODES.get(category, '495')}"),
                   "residency": STANDARD_FACTS["residency"], "special_status": None,
                   "pay_basis": STANDARD_FACTS["pay_basis"], "effective_from": None, "effective_to": None}
        note("RECORD:worker_profile", "no Belgian worker profile: resident, salaried (facts from the employee record "
                                      "or the standard)")
    else:
        profile = dict(profile)
        category = str(profile.get("worker_category") or "").upper() or STANDARD_FACTS["worker_category"]
        for name, value in (("worker_category", category),
                            ("onss_worker_code", STANDARD_WORKER_CODES.get(category)),
                            ("residency", STANDARD_FACTS["residency"]), ("pay_basis", STANDARD_FACTS["pay_basis"])):
            if not profile.get(name) and value:
                profile[name] = value
                note(f"FACT:{name}", f"{name.replace('_', ' ')} not recorded: {value}")
    classifications = [dict(c) for c in (classifications or [])]
    if not classifications:
        classifications = [{"id": None, "employment_line": "MAIN", "status": "ACTIVE",
                            "joint_committee": declared.get("be_joint_committee"), "sub_committee": None,
                            "collective_agreement_id": None, "function_class": None, "seniority_months": None,
                            "establishment_unit_id": None, "work_schedule_id": None,
                            "contract_type": declared.get("be_contract_type"), "effective_from": None,
                            "effective_to": None}]
        note("RECORD:employment_classification", "no employment classification: one main line")
    for c in classifications:
        if _active(c):
            if not c.get("joint_committee"):
                c["joint_committee"] = fact("be_joint_committee", STANDARD_JOINT_COMMITTEE, "FACT:joint_committee",
                                            "joint committee not recorded: 200")
            if not c.get("contract_type"):
                c["contract_type"] = fact("be_contract_type", STANDARD_FACTS["contract_type"], "FACT:contract_type",
                                          "contract type not recorded: INDEFINITE")
    schedules = [dict(s) for s in (schedules or [])]
    if not schedules:
        hours = fact("be_weekly_hours", STANDARD_WEEKLY_HOURS, "FACT:weekly_hours",
                     "weekly hours not recorded: 38 (full time)")
        schedules = [{"id": None, "status": "ACTIVE", "regime": STANDARD_FACTS["regime"], "weekly_hours": hours,
                      "effective_from": None, "effective_to": None}]
        note("RECORD:work_schedule", "no work schedule: one effective-hours schedule")
    return registration, profile, classifications, schedules
