"""Belgium standard values configured in code (owner decision 2026-12-11).

Every Belgian employee calculates without Super Admin content: a key the pack
does not fill falls back to engine/jurisdictions/belgium/standard_values.py and
is listed in be_result["fallbacks"] (BE_STANDARD_VALUE). A pack value always
wins; a pack row recorded NOT_SUPPORTED still blocks. SYNTHETIC employees only.

Hand check, white-collar resident, gross 2 500, pay date 30 Jun 2026:
  ONSS 13.07 % = 326.75; social work bonus A 125.04 + B 168.62 - 0.2699 x
  (2 500 - 2 255.50) = 102.63 -> 227.67; employee ONSS 99.08.
  Taxable 2 400.92; annual 28 811.04 - expenses 6 070 = 22 741.04; scale
  4 469.93 + 6 031.04 x 42.80 % = 7 051.22; - 2 987.98 = 4 063.24; / 12 =
  338.60. Fiscal work bonus 33.14 % x 125.04 + 52.54 % x 102.63 = 95.36 ->
  withholding 243.24. Net 2 500 - 243.24 - 99.08 = 2 157.68.
  Employer 19.88 + 5.12 + 0.02 + 0.01 = 25.03 % = 625.75.
"""
from datetime import date
from decimal import Decimal

import pytest

from tests._be_engine_helpers import records


def _ctx(gross="2500", pay_date=date(2026, 6, 30), rate_map=None, slabs=None, category="EMPLOYEE", code="495",
         **over):
    from app.modules.payroll.engine.base import PayrollContext

    rec = records(**over)
    rec["be_registration"] = dict(rec["be_registration"], employer_category_code="000")
    rec["be_profile"] = dict(rec["be_profile"], worker_category=category, onss_worker_code=code)
    if "be_component_mappings" not in over:
        rec["be_component_mappings"] = {}
    return PayrollContext(gross=Decimal(gross), basic=Decimal(gross), country="BE", rate_map=rate_map or {},
                          slabs=slabs or [], pay_date=pay_date, be_pay_date=pay_date, **rec)


def _calc(ctx):
    from app.modules.payroll.engine.resolver import calculate_payroll

    return calculate_payroll(ctx, "standard")


def _production_like_pack():
    """Every key present; only the seeded VALUES filled; every earning class REVIEW (the live 2026 pack)."""
    from app.modules.payroll.engine.countries import belgium_content as c

    rate_map = {}
    for key in c.KEYS:
        row = {"component_key": key, "label": "seeded", "text_value": None, "employee_rate_pct": None,
               "employer_rate_pct": None, "flat_amount": None, "effective_from": "2026-01-01", "effective_to": None}
        if key in c.VALUES:
            name, value, start = c.VALUES[key]
            row[name] = value
            if start:
                row["effective_from"] = start
        rate_map[key] = row
    slabs = [{"rule_type": c.EARNING_CLASS_RULE, "tax_regime": o, "filing_status": comp, "assessment_basis": "REVIEW",
              "effective_from": "2026-01-01", "effective_to": None}
             for comp in c.COMPONENTS for o in c.OBLIGATIONS]
    return rate_map, slabs


def test_an_empty_pack_calculates_from_the_code_standard():
    r = _calc(_ctx())
    b = r.be_result
    assert (b["be_onss_employee"], b["be_social_work_bonus"], b["be_employee_total"]) == ("326.75", "227.67", "99.08")
    assert (b["be_fiscal_work_bonus"], b["be_withholding"], b["be_net"]) == ("95.36", "243.24", "2157.68")
    assert b["be_onss_employer"] == {"BASE": "497.00", "WAGE_MODERATION": "128.00", "SPECIAL_160": "0"}
    assert b["be_funds"] == {"ACCIDENTS_SPECIAL": "0.50", "ASBESTOS_FUND": "0.25"}
    assert r.employer_esi == Decimal("625.75") and r.tds == Decimal("243.24")
    assert {f["code"] for f in b["fallbacks"]} == {"BE_STANDARD_VALUE"}
    keys = {f["key"] for f in b["fallbacks"]}
    assert {"be_onss_employee_rate", "be_wht_annex3_regular_scale", "be_red_social_work_bonus",
            "BE_EARNING_CLASS:SALARY", "MAPPING:PLATFORM_FIELD:basic"} <= keys


def test_the_live_2026_pack_shape_gives_the_same_figures():
    rate_map, slabs = _production_like_pack()
    live = _calc(_ctx(rate_map=rate_map, slabs=slabs)).be_result
    empty = _calc(_ctx()).be_result
    for key in ("be_onss_employee", "be_social_work_bonus", "be_withholding", "be_net", "be_onss_employer",
                "be_funds"):
        assert live[key] == empty[key], key
    keys = {f["key"] for f in live["fallbacks"]}
    assert "be_onss_employee_rate" not in keys                 # the pack's own 13.07 is used
    assert "be_wht_annex3_regular_scale" in keys               # empty in the pack: code standard


def test_a_pack_value_wins_and_not_supported_still_blocks():
    from app.modules.payroll.engine.countries.belgium import BECalculationBlockedError

    rate_map, slabs = _production_like_pack()
    rate_map["be_onss_employee_rate"] = dict(rate_map["be_onss_employee_rate"], employee_rate_pct="10.00")
    assert _calc(_ctx(rate_map=rate_map, slabs=slabs)).be_result["be_onss_employee"] == "250.00"
    rate_map["be_onss_employee_rate"] = dict(rate_map["be_onss_employee_rate"], employee_rate_pct=None,
                                             text_value="NOT_SUPPORTED")
    with pytest.raises(BECalculationBlockedError) as raised:
        _calc(_ctx(rate_map=rate_map, slabs=slabs))
    assert raised.value.key == "BE_FEATURE_BLOCKED:be_onss_employee_rate"


@pytest.mark.parametrize("pay_date", [date(2026, 1, 31), date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30),
                                      date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 31)])
def test_every_month_of_2026_and_january_2027_calculates(pay_date):
    b = _calc(_ctx(pay_date=pay_date)).be_result
    assert Decimal(b["be_withholding"]) > 0 and Decimal(b["be_net"]) > 0
    assert b["be_onss_employee"] == "326.75"


def test_the_november_base_reduction_lowers_withholding():
    october = _calc(_ctx(gross="4000", pay_date=date(2026, 10, 31))).be_result
    november = _calc(_ctx(gross="4000", pay_date=date(2026, 11, 30))).be_result
    # (3 089.63 - 2 987.98) / 12 = 8.47 less tax each month from November
    assert Decimal(october["be_withholding"]) - Decimal(november["be_withholding"]) == Decimal("8.47")


def test_the_asbestos_fund_ends_on_30_september_2026():
    assert "ASBESTOS_FUND" in _calc(_ctx(pay_date=date(2026, 9, 30))).be_result["be_funds"]
    assert "ASBESTOS_FUND" not in _calc(_ctx(pay_date=date(2026, 10, 31))).be_result["be_funds"]


def test_a_manual_worker_is_on_the_108_percent_base_with_the_manual_bonus():
    b = _calc(_ctx(category="MANUAL", code="015", pay_date=date(2026, 9, 30))).be_result
    assert b["trace"]["onss"]["employeeBase"] == "2700.00" and b["be_onss_employee"] == "352.89"
    # manual Sep 2026: A 137.74 + B 185.75 - 0.2915 x (2 500 - 2 300.62) = 127.63 -> 265.37
    assert b["be_social_work_bonus"] == "265.37"


def test_dependants_reduce_withholding_by_the_annex3_amount():
    declaration = {"id": 9, "declaration_type": "DEPENDANTS", "status": "APPROVED", "value": {"count": 2},
                   "effective_from": "2026-01-01", "effective_to": None}
    b = _calc(_ctx(be_declarations=[declaration])).be_result
    # 1 656 / 12 = 138 less than 243.24
    assert b["be_withholding"] == "105.24"


def test_a_bonus_uses_twelve_times_the_regular_gross_as_its_reference():
    ctx = _ctx(gross="3500")
    ctx.basic, ctx.additional_compensation = Decimal("2500"), Decimal("1000")
    b = _calc(ctx).be_result
    line = b["be_withholding_exceptional"]["EXCEPTIONAL"]
    # reference 30 000 -> band 26 340-31 830 at 40.38 %
    assert Decimal(line["withholding"]) == (Decimal(line["taxable"]) * Decimal("40.38") / 100).quantize(Decimal("0.01"))
    assert "exceptional_reference" in {f["key"] for f in b["fallbacks"]}


def test_the_default_split_maps_to_salary_without_organisation_mappings():
    ctx = _ctx(gross="2500")
    ctx.basic, ctx.hra, ctx.special_allowance = Decimal("1250"), Decimal("500"), Decimal("750")
    b = _calc(ctx).be_result
    assert b["be_net"] == "2157.68"
    assert b["trace"]["bases"]["ONSS_EMPLOYEE"]["components"] == ["SALARY"]


def test_every_standard_formula_parses_and_every_key_is_known():
    from app.modules.payroll.engine.countries import belgium_content as c
    from app.modules.payroll.engine.jurisdictions.belgium import formula as F
    from app.modules.payroll.engine.jurisdictions.belgium import standard_values as S

    variables = {n: Decimal("1000") for n in ("x", "low", "high", "rate", "flat", "tax", "taxable", "social_bonus",
                                              "wage", "amount", "reference", "overtime", "contribution")}
    variables["manual"] = Decimal("0")
    for row in S.all_slab_rows():
        if row.get("formula_expression"):
            F.evaluate_be_formula(row["formula_expression"], variables)
    rule_types = set(c.RULE_TYPES.values()) | {c.PUBLIC_HOLIDAY_RULE}
    assert {r["rule_type"] for r in S.all_slab_rows()} <= rule_types
    assert {r["component_key"] for r in S.all_scalar_rows()} <= set(c.KEYS)
    assert set(S.EARNING_CLASSES.values()) <= {"INCLUDED", "EXCLUDED"}


def test_a_frozen_payslip_replays_with_the_same_standard_values():
    from app.modules.payroll import belgium_service as be

    ctx = _ctx()
    frozen = be.be_freeze_context(ctx)
    assert frozen["standardValues"]
    thawed = be.be_thaw_context({**frozen, "version": 1, "rateMap": {}, "slabs": []})
    assert thawed.be_standard_values is True
    assert _calc(thawed).be_result["be_net"] == "2157.68"
    old = be.be_thaw_context({k: v for k, v in frozen.items() if k != "standardValues"} | {"version": 1,
                                                                                         "rateMap": {}, "slabs": []})
    assert old.be_standard_values is False                     # snapshots from before 2026-12-11: pack only
