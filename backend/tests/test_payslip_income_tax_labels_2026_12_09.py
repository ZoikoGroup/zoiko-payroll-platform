"""2026-12-09: a Netherlands payslip PDF labelled wage tax "TDS" (India's term); and the run review showed "SUCCESSOR NEEDED
... payroll after 2026-12-31 blocks" for countries that now carry their pack forward and do not block."""
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll import readiness, service
from app.modules.payroll.engine.tax_resolver import CARRY_FORWARD_COUNTRIES


@pytest.mark.parametrize("country,label", [
    ("NL", "Loonheffing (wage tax)"), ("SE", "Preliminary Tax"), ("CH", "Source Tax (QST)"),
    ("NZ", "PAYE (incl. ACC earner levy)"), ("IE", "PAYE"), ("IN", "TDS"),
])
def test_income_tax_line_uses_the_jurisdictions_own_term(country, label):
    data = {"basicPay": 3000, "hra": 0, "specialAllowance": 0, "tds": 400, "pf": 0, "esi": 0}
    _earnings, deductions = service.payslip_line_items_coded(data, country)
    assert ("tds", label, 400) in [(c, lbl, amt) for c, lbl, amt in deductions]


def test_unlisted_country_keeps_the_historic_default():
    assert service._income_tax_label({}, "XX") == "TDS"


@pytest.mark.parametrize("country", sorted(CARRY_FORWARD_COUNTRIES))
def test_no_successor_notice_for_countries_that_carry_their_pack_forward(country):
    ctx = SimpleNamespace(country=country, pay_date=date(2026, 12, 1), db=None)
    assert readiness._pack_window_warning(ctx) is None
