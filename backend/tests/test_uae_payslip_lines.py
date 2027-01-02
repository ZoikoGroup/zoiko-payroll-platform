"""UAE payslip: each employee deduction line the AE engine calculated (pension with base / rate), employer contributions in their own
section, "No deductions" for an expatriate, IBAN masking and the employee code (blocked and normal layouts). Lazy imports only."""
from datetime import date
from decimal import Decimal

from tests.test_uae_preview_blocks import ae  # noqa: F401  (fixture)

FULL_IBAN = "AE070331234567890123457"


def _generate(db, ae_ns, names, monkeypatch):
    import app.core.code_generation as cg
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun, PayslipItem

    counter = {"n": 0}

    def fake(db_, organization_id, prefix, table, code_column, date_format=None, seq_width=3):
        counter["n"] += 1
        return f"G{prefix}{counter['n']:05d}"

    monkeypatch.setattr(cg, "generate_business_code", fake)
    for n in names:
        ae_ns.emps[n].compliance_fields = {**(ae_ns.emps[n].compliance_fields or {}), "iban": FULL_IBAN,
                                                                      **({"pension_contribution_salary": "18000"} if n == "Omar Al Mansoori" else {})}
    db.commit()
    run = PayrollRun(organization_id=ae_ns.org.id, period_label="2026-12", period_start=date(2026, 12, 1),
                     period_end=date(2026, 12, 31), pay_date=date(2026, 12, 31))
    db.add(run)
    db.commit()
    service.generate_payslips_for_run(db, run, ae_ns.org.id,
                                      employee_ids=[ae_ns.emps[n].id for n in names]) if "employee_ids" in service.generate_payslips_for_run.__code__.co_varnames \
        else service.generate_payslips_for_run(db, run, ae_ns.org.id)
    items = {i.employee_name: i for i in db.query(PayslipItem).filter(PayslipItem.payroll_run_id == run.id).all()}
    return service, items


def _text(db, service, item, org_id):
    from tests.payslip_pdf_harness import _pdf_text

    return _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, org_id))


def test_emirati_payslip_lists_pension_line_with_base_rate_and_lines_sum_to_total(db, ae, monkeypatch):
    service, items = _generate(db, ae, ["Omar Al Mansoori", "Ahmed Hassan"], monkeypatch)
    item = items["Omar Al Mansoori"]
    assert item.status != "Failed" and item.total_deductions > 0
    snap = item.ae_calculation_snapshot
    from app.modules.payroll.uae_payslip_pdf import ae_payslip_view

    data, _i, run = service.get_payslip_by_id(db, item.id, ae.org.id)
    earnings, deductions = service.payslip_line_items_coded(dict(data), "AE")
    view = ae_payslip_view(data, snap, earnings, deductions, total_deductions=item.total_deductions, net_pay=item.net_pay)
    assert view is not None
    assert sum(l["amount"] for l in view["deductions"]) == Decimal(str(item.total_deductions)).quantize(Decimal("0.01"))
    pension = [l for l in view["deductions"] if l["code"] == "employee_pension"][0]
    assert pension["base"] is not None and pension["rate"] is not None and Decimal(str(pension["rate"])) == Decimal("0.11")
    text = _text(db, service, item, ae.org.id)
    assert "Pension - employee share" in text and "Employer contributions" in text and "No deductions" not in text
    assert FULL_IBAN not in text.replace(" ", "")
    assert "OMAR" in text                                    # employee code, not the database id


def test_expatriate_payslip_shows_no_deduction_lines_and_net_equals_gross(db, ae, monkeypatch):
    service, items = _generate(db, ae, ["Omar Al Mansoori", "Ahmed Hassan"], monkeypatch)
    item = items["Ahmed Hassan"]
    assert Decimal(str(item.total_deductions)) == 0 and Decimal(str(item.net_pay)) == Decimal(str(item.gross_pay))
    text = _text(db, service, item, ae.org.id)
    assert "No deductions" in text and "Total deductions" not in text
    assert "Pension - employee share" not in text
    assert "AHMED" in text


def test_blocked_ae_payslip_prints_the_employee_code_and_no_full_iban(db, ae, monkeypatch):
    service, items = _generate(db, ae, ["Hamad Al Shamsi", "Ahmed Hassan"], monkeypatch)
    item = items["Hamad Al Shamsi"]                     # below the AED 6,000 Emirati minimum -> blocked payslip
    assert item.status == "Failed"
    text = _text(db, service, item, ae.org.id)
    assert "BLOCKED" in text and "HAMAD" in text
    assert FULL_IBAN not in text.replace(" ", "")


def test_uae_payslip_shows_the_organisations_own_logo_and_powered_by(db, ae, monkeypatch, tmp_path):
    """payslip_branding (2027-01-01): the UAE masthead shows the organisation's logo (or its initials badge); the footer reads
    "Issued by <organisation> · Powered by" with the Zoiko Payroll logo."""
    import io

    from PIL import Image as PILImage
    from pypdf import PdfReader

    service, items = _generate(db, ae, ["Omar Al Mansoori"], monkeypatch)
    item = items["Omar Al Mansoori"]
    pdf = service.generate_payslip_pdf_bytes(db, item.id, ae.org.id)
    text = " ".join(_text(db, service, item, ae.org.id).split())
    assert "Issued by " in text and "· Powered by" in text and "Author" not in text
    assert len(PdfReader(io.BytesIO(pdf)).pages[0]["/Resources"].get("/XObject") or {}) == 1       # the footer logo only
    logo = tmp_path / "logo.jpg"
    PILImage.new("RGB", (400, 120), (30, 60, 140)).save(logo, format="JPEG")
    ae.org.logo_path = str(logo)
    db.commit()
    pdf = service.generate_payslip_pdf_bytes(db, item.id, ae.org.id)
    assert len(PdfReader(io.BytesIO(pdf)).pages[0]["/Resources"].get("/XObject") or {}) == 2       # + the organisation's logo

