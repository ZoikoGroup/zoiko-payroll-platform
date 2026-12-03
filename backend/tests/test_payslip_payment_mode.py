"""
Tests for per-country payslip Payment Mode wording (bank_routing.payslip_payment_mode_text).

Every jurisdiction's payslip PDF, template, and on-screen stub must use its
own payment rail (e.g. Direct Entry for Australia, BACS for the UK, NEFT for
India) rather than hard-coding "Bank Transfer (NEFT)".
"""

from datetime import date
from decimal import Decimal as D
import io
from pathlib import Path

import pypdf
import pytest

from app.modules.payroll import bank_routing, employee_validation, service
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

BACKEND_APP = Path(__file__).resolve().parents[1] / "app"


def test_every_validator_country_has_payment_mode_label():
    expected = set(employee_validation._STRATEGIES) | set(employee_validation._DORMANT_STRATEGIES)
    missing = sorted(c for c in expected if c not in bank_routing.PAYMENT_MODE_LABEL)
    assert not missing, f"Countries missing from PAYMENT_MODE_LABEL: {missing}"
    for code in sorted(expected):
        label = bank_routing.PAYMENT_MODE_LABEL[code]
        assert bank_routing.payment_mode_label(code) == label
        assert bank_routing.payslip_payment_mode_text(code) == f"Bank Transfer ({label})"


@pytest.mark.parametrize(
    "country,expected_text",
    [
        ("AU", "Bank Transfer (Direct Entry)"),
        ("IN", "Bank Transfer (NEFT)"),
        ("UK", "Bank Transfer (BACS)"),
        ("GB", "Bank Transfer (BACS)"),
        ("US", "Bank Transfer (ACH)"),
        ("DE", "Bank Transfer (SEPA)"),
        ("MX", "Bank Transfer (SPEI)"),
        ("HK", "Bank Transfer (FPS / Autopay)"),
        ("SG", "Bank Transfer (GIRO / FAST)"),
        ("SE", "Bank Transfer (Bankgiro)"),
        ("IT", "Bank Transfer (SEPA)"),
        ("JP", "Bank Transfer (Zengin)"),
        ("NZ", "Bank Transfer (Direct Credit)"),
        ("XX", "Bank Transfer"),
        ("", "Bank Transfer"),
        (None, "Bank Transfer"),
    ],
)
def test_payslip_payment_mode_text(country, expected_text):
    assert bank_routing.payslip_payment_mode_text(country) == expected_text


def test_no_hardcoded_neft_outside_bank_routing():
    offenders = []
    for py_file in BACKEND_APP.rglob("*.py"):
        if py_file.name == "bank_routing.py":
            continue
        if "Bank Transfer (NEFT)" in py_file.read_text(encoding="utf-8"):
            offenders.append(str(py_file.relative_to(BACKEND_APP)))
    assert not offenders, f"Hardcoded 'Bank Transfer (NEFT)' found outside bank_routing.py: {offenders}"


@pytest.mark.parametrize(
    "country,expected_mode",
    [
        ("AU", "Bank Transfer (Direct Entry)"),
        ("SG", "Bank Transfer (GIRO / FAST)"),
        ("IN", "Bank Transfer (NEFT)"),
    ],
)
def test_rendered_payslip_pdf_prints_country_payment_mode(db, organization, country, expected_mode):
    emp = PayrollEmployee(
        organization_id=organization.id,
        name=f"{country} Employee",
        employee_code=f"PM-{country}",
        email=f"pm-{country.lower()}@example.com",
        country_code=country,
    )
    db.add(emp)
    db.flush()
    run = PayrollRun(
        organization_id=organization.id,
        period_label="Nov 2026",
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        pay_date=date(2026, 11, 30),
        status="Approved",
    )
    db.add(run)
    db.flush()
    item = PayslipItem(
        payroll_run_id=run.id,
        employee_id=emp.id,
        organization_id=organization.id,
        employee_name=emp.name,
        country_code=country,
        status="Pending",
        basic_salary=D("4000.00"),
        gross_pay=D("4000.00"),
        tds=D("400.00"),
        total_deductions=D("400.00"),
        net_pay=D("3600.00"),
    )
    db.add(item)
    db.commit()

    pdf_bytes = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    text = "".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(pdf_bytes)).pages)
    assert expected_mode in text
    if country != "IN":
        assert "NEFT" not in text
