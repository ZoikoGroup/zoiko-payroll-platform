"""QA 2026-12-15 (payslip 1060): the itemised deductions must add up to Total Deductions. The engine's
total_deductions = LOP (attendance) deduction + every statutory component; the payslip used to list only the statutory
fields it knew by name, so the LOP deduction and the employee Labour Welfare Fund were in the total but had no row."""
import os
from decimal import Decimal

os.environ.setdefault("PAYROLL_DATABASE_URL", "sqlite:///x")

import pytest  # noqa: E402

from app.modules.payroll import service  # noqa: E402
from app.modules.payroll.engine.base import PayrollContext  # noqa: E402
from app.modules.payroll.engine.standard import StandardStrategy  # noqa: E402


def _data(**kw):
    base = dict(basicPay=0, hra=0, specialAllowance=0, overtime=0, additionalCompensation=0, allowanceItems=[],
                tds=0, pf=0, esi=0, professionalTax=0, employeeLwf=0, attendanceDeduction=0, socialSecurity=0, medicare=0,
                niEmployee=0, employeePension=0, studyLoanDeduction=0, postgradLoanDeduction=0, churchTax=0,
                stateDisabilityInsurance=0, stateProgramDeductions=0, federalIncomeTax=0, stateIncomeTax=0, localTax=0)
    base.update(kw)
    return base


CASES = [
    ("IN", _data(pf=1800, professionalTax=200, attendanceDeduction=1000, unpaidLeaveDays=1, totalDeductions=3000)),   # payslip 1060
    ("IN", _data(pf=1800, esi=150, professionalTax=200, employeeLwf=20, tds=500, totalDeductions=2670)),
    ("IN", _data(pf=1800, professionalTax=200, employeeLwf=25, attendanceDeduction=500, unpaidLeaveDays=2, totalDeductions=2525)),
    ("US", _data(tds=900, federalIncomeTax=900, socialSecurity=620, medicare=145, totalDeductions=1665)),
    ("UK", _data(tds=400, niEmployee=250, employeePension=100, totalDeductions=750)),
]


@pytest.mark.parametrize("country, data", CASES)
def test_the_itemised_deductions_add_up_to_total_deductions(country, data):
    _earn, items = service.payslip_line_items_coded(data, country)
    assert round(sum(float(v) for _c, _l, v in items), 2) == float(data["totalDeductions"]), items


def test_payslip_1060_the_missing_1000_is_the_lop_deduction_and_it_has_a_row():
    _e, items = service.payslip_line_items_coded(CASES[0][1], "IN")
    assert any(c == "lop" and v == 1000 for c, _l, v in items)


def test_employee_lwf_has_its_own_row():
    _e, items = service.payslip_line_items_coded(CASES[1][1], "IN")
    assert any(c == "employee_lwf" and v == 20 for c, _l, v in items)


def test_the_engine_total_is_lop_plus_the_named_components():
    """The composition the rows must mirror: for India, total = LOP + PF + ESI + PT + LWF + TDS."""
    ctx = PayrollContext(country="IN", gross=Decimal("30000"), basic=Decimal("15000"), unpaid_leave_days=1,
                         payroll_days=30, calendar_days=30)
    r = StandardStrategy().calculate(ctx)
    parts = (r.attendance_deduction + r.employee_pf + r.employee_esi + r.professional_tax + r.employee_lwf + r.tds)
    assert r.total_deductions == parts and r.attendance_deduction > 0


def test_unknown_component_becomes_an_other_line_and_is_logged(caplog):
    """F4: PF 1,800 + PT 200 listed, Total Deductions 3,000 -> a 1,000 'Other deductions' line so the lines add up; a warning is logged."""
    import logging
    from app.modules.payroll import service

    data = _data(pf=1800, professionalTax=200, totalDeductions=3000)  # 1,000 of the total has no line
    with caplog.at_level(logging.WARNING, logger="zoiko"):
        _earn, deductions = service.payslip_line_items(dict(data), "IN")
    total = sum(float(v) for _l, v in deductions)
    assert round(total, 2) == 3000.0
    assert any(l == "Other deductions" for l, _v in deductions)
    assert any("do not add up" in r.message for r in caplog.records)
