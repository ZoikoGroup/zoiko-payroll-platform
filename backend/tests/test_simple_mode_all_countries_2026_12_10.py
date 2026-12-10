"""Owner decision 2026-12-10: Simple Payroll works in every country.

Simple = gross minus unpaid leave, no statutory deductions. The former refusals for
DE FR IE NL MX BR ZA JP NZ PL MY BE AE ES are removed; Standard keeps each country's
full statutory engine.
"""
from decimal import Decimal

import pytest

from app.modules.payroll.engine.base import PayrollContext
from app.modules.payroll.engine.resolver import calculate_payroll

FORMERLY_REFUSED = ["DE", "FR", "IE", "NL", "MX", "BR", "ZA", "JP", "NZ", "PL", "MY", "BE", "AE", "ES"]
OTHERS = ["IN", "GB", "US", "CA", "AU", "SE", "CH", "SA", "SG", "HK", "IT"]


@pytest.mark.parametrize("country", FORMERLY_REFUSED + OTHERS)
def test_simple_mode_pays_gross_with_no_statutory_deductions(country):
    result = calculate_payroll(PayrollContext(gross=Decimal("5000"), basic=Decimal("3000"), country=country), "simple")
    assert result.net_pay == Decimal("5000")
    assert result.total_deductions == Decimal("0")
    assert result.tds == 0 and result.employee_pf == 0


@pytest.mark.parametrize("country", FORMERLY_REFUSED)
def test_simple_mode_still_deducts_unpaid_leave(country):
    ctx = PayrollContext(gross=Decimal("3000"), basic=Decimal("3000"), country=country,
                         payroll_days=30, calendar_days=30, unpaid_leave_days=3)
    result = calculate_payroll(ctx, "simple")
    assert result.attendance_deduction == Decimal("300.00")
    assert result.net_pay == Decimal("2700.00")


def test_resolver_has_no_country_simple_refusal_left():
    import inspect
    from app.modules.payroll.engine import resolver

    assert "SIMPLE_MODE_UNSUPPORTED" not in inspect.getsource(resolver)
