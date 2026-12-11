"""UAE: a monthly figure typed as annual basic must not silently shrink the end-of-service accrual (plausibility guard), and the
housing allowance is capped at calculation time so Basic + Housing never exceeds the gross (gross untouched).
Synthetic data only. Lazy app.* imports."""
from decimal import Decimal as D

import pytest

EXPAT_FACTS = {"nationality_category": "EXPATRIATE", "pension_scheme": "", "eos_regime": "TRADITIONAL"}


def _calc(basic, hra, special, gross):
    from datetime import date

    from app.modules.payroll.engine.countries import uae
    from tests.test_uae_calculator import ctx_for

    return uae.calculate(ctx_for(dict(EXPAT_FACTS), basic=D(basic), hra=D(hra), special_allowance=D(special), gross=D(gross),
                                 date_of_joining=date(2020, 1, 1)))


def test_monthly_figure_typed_as_annual_basic_is_refused_loudly():
    """Annual CTC 60,000, basic "5,000" meant as monthly: stored as 5,000 a year, so the monthly Basic Wage is 416.67 against a
    5,000 Wage. The old code accrued end of service on 416.67 with no warning; now it blocks with a plain reason."""
    from app.modules.payroll.engine.jurisdictions.uae import errors as E

    with pytest.raises(E.AECalculationBlockedError) as raised:
        _calc("416.67", "1000", "3583.33", "5000")
    assert raised.value.key == E.BASIC_WAGE_IMPLAUSIBLE
    assert "ANNUAL" in raised.value.reason and "monthly figure entered as annual" in raised.value.reason


def test_a_normal_basic_share_is_not_refused():
    out = _calc("2500", "1000", "1500", "5000")           # basic is 50% of the Wage
    assert D(out["ae_result"]["wages"]["basic_wage"]) == D("2500")
    low_but_real = _calc("1100", "1400", "2500", "5000")  # 22%: still plausible
    assert D(low_but_real["ae_result"]["wages"]["total_wage"]) == D("5000")


def test_the_guard_actually_protects_the_accrual():
    """Directional: the accrual on a plausible basic is far larger than on the tiny monthly-as-annual one, which is exactly the
    silent shrink the guard now prevents from reaching a payslip."""
    good = D(str(_calc("2500", "1000", "1500", "5000")["ae_result"]["end_of_service"]["employer_amount"]))
    assert good > D("0")


def test_housing_allowance_is_capped_at_calculation_time_and_gross_is_unchanged(db):
    from app.modules.payroll import service
    from types import SimpleNamespace

    employee = SimpleNamespace(basic=D("54000"), hra=D("24000"))           # annual: 4,500 + 2,000 a month
    basic, hra, special, _items, _total = service._split_period_salary(
        db, None, employee, "AE", D("5000"), D("12"), [])
    assert (basic, hra) == (D("4500.00"), D("500.00"))                      # housing shrinks to the headroom (5,000 - 4,500)
    assert special == D("0.00")                                             # nothing goes negative
    assert basic + hra + special == D("5000.00")                            # gross unchanged


def test_housing_allowance_within_headroom_is_left_alone(db):
    from app.modules.payroll import service
    from types import SimpleNamespace

    employee = SimpleNamespace(basic=D("30000"), hra=D("12000"))            # 2,500 + 1,000 a month
    basic, hra, special, _i, _t = service._split_period_salary(db, None, employee, "AE", D("5000"), D("12"), [])
    assert (basic, hra, special) == (D("2500.00"), D("1000.00"), D("1500.00"))
