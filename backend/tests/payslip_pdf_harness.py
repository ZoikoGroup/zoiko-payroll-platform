"""Helpers to render a real payslip PDF from the generic renderer and read its text.

Used by the payslip golden tests (India must stay byte-for-byte the same text) and by the
country payslip profile tests. Lazy imports only (tests/conftest.py documents why)."""
from datetime import date
from decimal import Decimal
import io


def _pdf_text(pdf_bytes: bytes) -> str:
    from pypdf import PdfReader

    pages = PdfReader(io.BytesIO(pdf_bytes)).pages
    return "\n".join((p.extract_text() or "") for p in pages)


def render_payslip(db, organization, monkeypatch, country, *, code="E1", ctc="240000", compliance=None,
                   work_state=None, bank=True, rates=(), slabs=()):
    """Create an employee of `country`, generate a one-employee run and return
    (PayslipItem, pdf_bytes, text). `rates`/`slabs` are org-scoped ContributionRate / TaxSlab rows."""
    import app.core.code_generation as cg
    from app.modules.payroll import service
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee, PayrollRun, PayslipItem

    counter = {"n": 0}

    def fake(db_, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"G{prefix}{counter['n']:05d}"

    monkeypatch.setattr(cg, "generate_business_code", fake)
    db.add(CompanyComplianceDetails(organization_id=organization.id, jurisdiction_country=country, name="Golden Co",
                                    address="1 Test Street"))
    for r in rates:
        db.add(r)
    for s in slabs:
        db.add(s)
    emp = PayrollEmployee(
        organization_id=organization.id, employee_code=code, name="Golden Employee", country_code=country,
        ctc=Decimal(ctc), basic=Decimal(ctc) / 2, hra=Decimal(ctc) / 5, department="Ops", designation="Analyst",
        date_of_joining=date(2024, 4, 1), work_state=work_state,
        bank_name="Test Bank" if bank else None, bank_account="123456789012" if bank else None,
        ifsc="HDFC0001234" if country == "IN" else None, pan="ABCDE1234F" if country == "IN" else None, uan="100200300400" if country == "IN" else None, compliance_fields=compliance or {},
    )
    db.add(emp)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="2026-11", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30), pay_date=date(2026, 11, 30))
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, organization.id)
    item = db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).one()
    pdf = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    return item, pdf, _pdf_text(pdf)
