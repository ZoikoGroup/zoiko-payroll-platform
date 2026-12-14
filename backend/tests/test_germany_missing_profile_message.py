"""Germany skip-and-continue (2026-12-14): a missing statutory profile, a missing employee fact, or a missing / out-of-date
statutory record no longer blocks the payslip. The engine uses a stated default or the published value for the payroll year
(engine/jurisdictions/germany/standard_values.py) and lists each one in the snapshot's "fallbacks" in plain language an admin
can act on (no raw HTTP method/path). An unknown employment classification code typed on the profile still blocks."""
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest


def _ctx(gross="4000", pay_date=date(2026, 12, 31), **kw):
    from app.modules.payroll.engine.base import PayrollContext

    gross = Decimal(gross)
    return PayrollContext(gross=gross, basic=gross, country="DE", rate_map={}, germany_payroll_date=pay_date, **kw)


def _calc(ctx):
    from app.modules.payroll.engine.countries import germany

    result = germany.calculate(ctx)
    return result, result["_germany_calculation_snapshot"]


def _codes(snap):
    return [f.split(":", 1)[0] for f in snap["fallbacks"]]


def _profile(**kw):
    base = dict(id=7, effective_from=date(2026, 1, 1), de_tax_class="I", de_health_insurance_status="PUBLIC", de_health_fund_code="TK",
                de_childless=False, de_child_count=1, de_saxony=False, de_church_tax_liable=False, de_church_tax_land=None,
                de_employment_classification="REGULAR", de_pension_insurance_exempt=False, de_unemployment_insurance_exempt=False,
                de_vocational_trainee=False)
    base.update(kw)
    return SimpleNamespace(**base)


def _ceiling(branch, monthly, year=2026):
    return SimpleNamespace(id=1, branch=branch, monthly_ceiling=Decimal(monthly), annual_ceiling=Decimal(monthly) * 12,
                           effective_from=date(year, 1, 1), effective_to=None)


def _fund(code="TK", rate="2.69", year=2026):
    return SimpleNamespace(id=3, health_fund_id=code, fund_name=code, supplementary_rate_pct=Decimal(rate), is_average_rate=False,
                           u1_rate_pct=None, u2_rate_pct=None, effective_from=date(year, 1, 1), effective_to=None)


def test_missing_profile_calculates_on_stated_defaults_with_a_plain_language_note():
    result, snap = _calc(_ctx())
    assert snap["calculationStatus"] == "COMPLETE"
    assert snap["statutoryProfileId"] is None
    assert snap["taxClassUsed"] == "I" and snap["employmentClassification"] == "REGULAR"
    assert snap["healthFundIsAverageRate"] is True and snap["healthFundSupplementaryRatePct"] == "2.9"
    assert snap["pvChildCategory"] == "CHILDLESS"
    assert result["tds"] > 0 and result["employee_pf"] > 0 and result["church_tax"] == Decimal("0")
    assert {"DE_PROFILE_DEFAULTED", "DE_HEALTH_FUND_AVERAGE_RATE"} <= set(_codes(snap))
    note = next(f for f in snap["fallbacks"] if f.startswith("DE_PROFILE_DEFAULTED"))
    assert not re.search(r"\b(POST|GET|PUT|PATCH|DELETE)\b", note)
    assert "/payroll" not in note and "{id}" not in note and "EmployeeStatutoryProfile" not in note
    assert "no Germany statutory profile" in note and "Germany statutory profile" in note


def test_january_2027_uses_the_2027_ceilings_instead_of_open_ended_2026_records():
    records = dict(germany_ceiling_gkv_pv=_ceiling("GKV_PV", "5812.50"), germany_ceiling_rv_alv=_ceiling("RV_ALV", "8450.00"))
    _, dec = _calc(_ctx("9000", date(2026, 12, 31), **records))
    _, jan = _calc(_ctx("9000", date(2027, 1, 31), **records))
    assert (dec["ceilingRvAlvMonthly"], dec["ceilingGkvPvMonthly"]) == ("8450.00", "5812.50")
    assert "DE_STANDARD_CEILING" not in _codes(dec)                      # a 2026 record in 2026 is used as it is
    assert (jan["ceilingRvAlvMonthly"], jan["ceilingGkvPvMonthly"]) == ("8850.00", "6375.00")
    assert _codes(jan).count("DE_STANDARD_CEILING") == 2


def test_a_record_that_starts_in_the_payroll_year_wins_over_the_built_in_value():
    records = dict(germany_ceiling_gkv_pv=_ceiling("GKV_PV", "6400.00", 2027), germany_ceiling_rv_alv=_ceiling("RV_ALV", "8900.00", 2027))
    _, snap = _calc(_ctx("9000", date(2027, 1, 31), **records))
    assert (snap["ceilingRvAlvMonthly"], snap["ceilingGkvPvMonthly"]) == ("8900.00", "6400.00")
    assert "DE_STANDARD_CEILING" not in _codes(snap)


def test_minijob_limit_is_603_in_2026_and_633_in_2027():
    _, dec = _calc(_ctx("620", date(2026, 12, 31)))
    _, jan = _calc(_ctx("620", date(2027, 1, 31)))
    assert dec["employmentClassification"] == "MIDIJOB"
    assert jan["employmentClassification"] == "MINIJOB"
    # A recorded Minijob earning 620 is consistent in 2027 (limit 633) even with the 2026 registry row of 603 on file.
    row = SimpleNamespace(value=Decimal("603"), effective_from=date(2026, 1, 1))
    _, rec = _calc(_ctx("620", date(2027, 1, 31), germany_statutory_profile=_profile(de_employment_classification="MINIJOB"),
                        germany_minijob_midijob_parameters={"minijob_upper_threshold": row}))
    assert rec["employmentClassification"] == "MINIJOB" and "DE_CLASSIFICATION_FROM_PAY" not in _codes(rec)
    assert "DE_STANDARD_MINIJOB_MIDIJOB_VALUE" in _codes(rec)


def test_a_classification_that_does_not_fit_the_pay_is_worked_out_from_the_pay():
    _, snap = _calc(_ctx("4000", germany_statutory_profile=_profile(de_employment_classification="MINIJOB"), germany_health_fund=_fund()))
    assert snap["employmentClassification"] == "REGULAR" and "DE_CLASSIFICATION_FROM_PAY" in _codes(snap)
    _, trainee = _calc(_ctx("1500", germany_statutory_profile=_profile(de_employment_classification="MIDIJOB", de_vocational_trainee=True),
                            germany_health_fund=_fund()))
    assert trainee["employmentClassification"] == "REGULAR"                 # a vocational trainee is never a Midijob


def test_an_unknown_classification_code_still_blocks():
    from app.modules.payroll.engine.jurisdictions.germany.pap.core import GermanyInvalidEmploymentClassificationError

    with pytest.raises(GermanyInvalidEmploymentClassificationError):
        _calc(_ctx(germany_statutory_profile=_profile(de_employment_classification="FOO"), germany_health_fund=_fund()))


def test_missing_health_status_children_and_fund_use_the_stated_defaults():
    profile = _profile(de_health_insurance_status=None, de_child_count=None, de_childless=None, de_health_fund_code="UNKNOWN-FUND")
    result, snap = _calc(_ctx(germany_statutory_profile=profile))
    codes = _codes(snap)
    assert {"DE_HEALTH_STATUS_DEFAULTED", "DE_PV_CHILDLESS_DEFAULTED", "DE_HEALTH_FUND_AVERAGE_RATE"} <= set(codes)
    assert snap["pvChildCategory"] == "CHILDLESS" and snap["healthFundSupplementaryRatePct"] == "2.9"
    assert "'UNKNOWN-FUND'" in next(f for f in snap["fallbacks"] if f.startswith("DE_HEALTH_FUND_AVERAGE_RATE"))
    assert result["employee_esi"] > 0


def test_the_real_profile_object_is_never_modified():
    profile = _profile(de_health_insurance_status=None, de_child_count=None, de_childless=None, de_employment_classification="MINIJOB")
    before = dict(vars(profile))
    _calc(_ctx("4000", germany_statutory_profile=profile, germany_health_fund=_fund()))
    assert vars(profile) == before


def test_church_tax_state_missing_uses_the_employer_state_then_nine_percent():
    profile = _profile(de_church_tax_liable=True, de_church_tax_land=None)
    result, bayern = _calc(_ctx(germany_statutory_profile=profile, germany_health_fund=_fund(), germany_employer_state="Bayern"))
    assert bayern["calculationStatus"] == "COMPLETE" and bayern["churchTaxRateUsed"] == "8"
    assert result["church_tax"] > 0 and "DE_CHURCH_TAX_LAND_DEFAULTED" in _codes(bayern)
    _, none = _calc(_ctx(germany_statutory_profile=profile, germany_health_fund=_fund()))
    assert none["calculationStatus"] == "COMPLETE" and none["churchTaxRateUsed"] == "9"
    assert none["unavailableComponents"] == []


def test_a_fund_rate_from_an_earlier_year_is_carried_with_a_note():
    _, snap = _calc(_ctx(pay_date=date(2027, 1, 31), germany_statutory_profile=_profile(), germany_health_fund=_fund()))
    assert snap["healthFundSupplementaryRatePct"] == "2.69" and "DE_FUND_RATE_CARRIED" in _codes(snap)
    _, same_year = _calc(_ctx(germany_statutory_profile=_profile(), germany_health_fund=_fund()))
    assert "DE_FUND_RATE_CARRIED" not in _codes(same_year)


def test_a_complete_2026_profile_with_2026_records_has_no_fallbacks():
    from app.modules.payroll.engine.jurisdictions.germany import standard_values as std

    pv = std.pv_configuration("1", False, date(2026, 12, 31))
    pv.id = 9
    _, snap = _calc(_ctx(germany_statutory_profile=_profile(), germany_health_fund=_fund(), germany_pv_configuration=pv,
                         germany_ceiling_gkv_pv=_ceiling("GKV_PV", "5812.50"), germany_ceiling_rv_alv=_ceiling("RV_ALV", "8450.00")))
    assert snap["fallbacks"] == []


def test_land_code_reads_the_organization_state_text():
    from app.modules.payroll.engine.jurisdictions.germany.standard_values import land_code

    assert land_code("Bayern") == land_code("bavaria") == land_code("BY") == land_code("DE-BY") == "DE-BY"
    assert land_code("Nordrhein-Westfalen") == "DE-NW" and land_code("") is None and land_code("Texas") is None
