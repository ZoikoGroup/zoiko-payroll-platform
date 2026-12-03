"""
tests/test_no_evaluation_watermark.py
-------------------------------------
The free-trial "PREVIEW — EVALUATION ONLY" watermark was removed
(2026-12-02, product owner's decision): a free-trial (EVALUATION)
organization's payslips and bank transfer files look exactly like a paying
organization's. Trial limits are enforced by billing (Core plan,
require_production_workspace), not on paper.

Other markings stay and are covered by their own tests: Belgium DEMO,
Mexico PILOT / sandbox CANDIDATE, Belgian report PREVIEW.
"""

import io
from datetime import date
from decimal import Decimal

import pytest

from app.modules.organizations.models import Organization
from app.modules.payroll import service
from app.modules.payroll.bank_export.base import BankExportRow
from app.modules.payroll.bank_export.factory import get_exporter
from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem


def _pdf_text(pdf: bytes) -> str:
    from pypdf import PdfReader

    assert pdf[:4] == b"%PDF"
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)


def _evaluation_org(db, code):
    org = Organization(organization_name=f"Trial {code}", organization_code=code, country="IN",
                       workspace_type="EVALUATION")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _payslip(db, org):
    emp = PayrollEmployee(organization_id=org.id, employee_code=f"E-{org.id}", name="Asha Rao",
                          country_code="IN", ctc=Decimal("960000"))
    run = PayrollRun(organization_id=org.id, run_code=f"RUN-{org.id}", period_label="June 2026",
                     pay_date=date(2026, 6, 30), period_start=date(2026, 6, 1),
                     period_end=date(2026, 6, 30), status="Draft")
    db.add_all([emp, run])
    db.flush()
    item = PayslipItem(
        organization_id=org.id, payroll_run_id=run.id, employee_id=emp.id, employee_name="Asha Rao",
        country_code="IN", basic_salary=Decimal("50000"), hra=Decimal("20000"),
        special_allowance=Decimal("10000"), gross_pay=Decimal("80000"), tds=Decimal("5000"),
        pf=Decimal("1800"), professional_tax=Decimal("200"), total_deductions=Decimal("7000"),
        net_pay=Decimal("73000"), status="Pending",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def _row():
    return BankExportRow(
        employee_name="Asha Rao", employee_id="1", bank_name="XYZ Bank", account_number="9876543210",
        ifsc="HDFC0001234", branch=None, amount=73000.0, reference_number="PSL-1",
        narration="Salary Jun 2026", payment_date="2026-06-30", currency="INR", company_name="Trial Co",
        routing_label="IFSC", routing_value="HDFC0001234",
    )


def test_trial_payslip_pdf_has_no_watermark(db):
    org = _evaluation_org(db, "TRIAL_PS")
    item = _payslip(db, org)
    text = _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, org.id))
    assert "Asha Rao" in text
    assert "EVALUATION" not in text and "PREVIEW" not in text


def test_bank_transfer_pdf_has_no_watermark():
    text = _pdf_text(get_exporter("pdf").generate([_row()]))
    assert "Bank Transfer File" in text and "Asha Rao" in text
    assert "EVALUATION" not in text and "PREVIEW" not in text


@pytest.mark.parametrize("fmt", ["csv", "txt"])
def test_text_bank_files_are_plain(fmt):
    out = get_exporter(fmt).generate([_row()]).decode("utf-8")
    assert "Asha Rao" in out and "EVALUATION" not in out and "PREVIEW" not in out


def test_watermark_helper_needs_explicit_text():
    # Nothing can stamp the old free-trial text by default any more.
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(io.BytesIO())
    with pytest.raises(TypeError):
        service._draw_evaluation_watermark(c, 100, 100)
    service._draw_evaluation_watermark(c, 100, 100, text="DEMO")
    assert not hasattr(service, "_is_evaluation_workspace")
