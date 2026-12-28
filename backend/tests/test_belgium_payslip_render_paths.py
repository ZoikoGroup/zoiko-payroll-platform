"""Belgium (ZP-BE-ENG-001) Block H1: every payslip render path after main's PR #158 (templates).

A Belgian payslip PDF / view is produced only from its frozen be_calculation_snapshot (spec §11), prints the
NISS / BIS masked only, carries the DEMO watermark for a demo payslip, and is never rendered through an
organisation payslip template (HTML view, xhtml2pdf PDF, preview, import / assignment) — those refuse with a
clear message. A Belgian payslip without a snapshot is refused, never printed in a generic layout."""
import io
import re

import pytest
from fastapi import HTTPException

LABEL = "DEMO — NOT FOR PAYROLL"


@pytest.fixture
def demo_month(db, monkeypatch):
    from app.config import settings
    from app.core import code_generation
    from app.modules.payroll import belgium_demo
    from tests._mx_employer_helpers import make_org

    counter = iter(range(1, 10_000))                   # SQLite seam: no PostgreSQL advisory lock
    monkeypatch.setattr(code_generation, "generate_business_code",
                        lambda db, org, prefix, *a, **k: f"TEST{prefix}{next(counter):05d}")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "BE_DEMO_PACKS_ENABLED", True)
    t = make_org(db, name="DEMO Belgium BV", code="BEDEMO", admins=2, country="BE")
    monkeypatch.setattr(settings, "BE_DEMO_ORG_IDS", str(t.org.id))
    belgium_demo.be_seed_demo_pack(db)
    db.commit()
    out = belgium_demo.be_seed_demo_month(db, t.org.id, t.users[0].id, t.users[1].id)
    return t, out


def _pdf_pages(pdf: bytes):
    import pdfplumber

    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return [((page.filter(lambda o: o.get("object_type") != "char" or not _rotated(o)).extract_text() or ""),
                 "".join(c["text"] for c in page.chars if _rotated(c)))
                for page in doc.pages]


def _rotated(char) -> bool:                                                  # the diagonal watermark glyphs
    return abs((char.get("matrix") or (1, 0))[1]) > 0.5


def test_demo_payslip_pdf_is_watermarked_on_every_page_shows_s11_and_no_niss(db, demo_month):
    from app.modules.payroll import service

    t, out = demo_month
    for payslip_id in out["payslips"]:
        pdf = service.generate_payslip_pdf_bytes(db, payslip_id, t.org.id)
        assert pdf.startswith(b"%PDF")
        pages = _pdf_pages(pdf)
        assert pages
        for text, rotated in pages:
            flat = rotated.replace(" ", "")                                   # the diagonal watermark, every page
            assert flat.startswith("DEMO") and flat.endswith("NOTFORPAYROLL")
        body = "\n".join(text for text, _ in pages)
        assert "Joint committee" in body and "NET PAY" in body and "Employee ONSS" in body
        assert not re.search(r"\d{2}\.?\d{2}\.?\d{2}-?\d{3}\.?\d{2}", body.replace(" ", ""))   # no NISS shape


def test_a_digit_in_the_snapshot_identifier_is_never_printed(db, demo_month):
    from sqlalchemy.orm.attributes import flag_modified

    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    t, out = demo_month
    item = db.get(PayslipItem, out["payslips"][0])
    snap = dict(item.be_calculation_snapshot)
    snap["identifierMasked"] = "85073003300"                             # checksum-invalid synthetic value
    item.be_calculation_snapshot = snap
    flag_modified(item, "be_calculation_snapshot")
    db.commit()
    body = "\n".join(text for text, _ in _pdf_pages(service.generate_payslip_pdf_bytes(db, item.id, t.org.id)))
    assert "85073003300" not in body.replace(" ", "") and "identifier vault" in body


def test_a_belgian_payslip_without_snapshot_is_refused_never_generic(db, demo_month):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    t, out = demo_month
    item = db.get(PayslipItem, out["payslips"][0])
    item.be_calculation_snapshot = None
    db.commit()
    with pytest.raises(HTTPException) as raised:
        service.generate_payslip_pdf_bytes(db, item.id, t.org.id)
    assert raised.value.status_code == 409 and raised.value.detail["code"] == "BE_PAYSLIP_NO_SNAPSHOT"


def test_templates_never_render_or_attach_to_a_belgian_payslip(db, demo_month):
    from app.modules.payroll import payslip_template_service as tpl
    from app.modules.payroll.models import PayslipItem, PayslipTemplateAssignment

    t, out = demo_month
    org, actor = t.org.id, t.users[0].id
    for data in ({"name": "BE layout", "country": "BE"}, {"name": "BE layout", "country": "be"}):
        with pytest.raises(HTTPException, match="do not apply to Belgium"):
            tpl.create_template(db, org, actor, data)
    created = tpl.create_template(db, org, actor, {"name": "All countries"})
    template_id = created.get("id") or created.get("template", {}).get("id")
    tpl.publish_template(db, org, template_id, actor)
    with pytest.raises(HTTPException, match="do not apply to Belgium"):
        tpl.assign_template(db, org, actor, template_id, "BE")
    with pytest.raises(HTTPException, match="do not apply to Belgium"):
        tpl.preview("<p>{{ employee.name }}</p>", None, None, "BE", db, org)
    tpl.assign_template(db, org, actor, template_id, "ALL")                    # covers every country ...
    db.commit()
    assert db.query(PayslipTemplateAssignment).filter_by(organization_id=org).count() == 1
    payslip_id = out["payslips"][0]
    for render in (tpl.render_payslip, tpl.render_payslip_pdf):                 # ... but never a Belgian payslip
        with pytest.raises(HTTPException) as raised:
            render(db, org, payslip_id)
        assert raised.value.status_code == 409 and "Belgium" in raised.value.detail["message"]
    assert tpl.template_pdf_or_none(db, payslip_id, org) is None
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollRun

    run = db.get(PayrollRun, db.get(PayslipItem, payslip_id).payroll_run_id)
    tpl.freeze_run_templates(db, run)
    db.commit()
    assert all(i.template_version_id is None for i in db.query(PayslipItem).filter_by(payroll_run_id=run.id))
    body = "\n".join(text for text, _ in _pdf_pages(service.generate_payslip_pdf_bytes(db, payslip_id, org)))
    assert "Joint committee" in body and "NISS / BIS" in body                   # still the Belgian PDF


def test_download_routes_serve_the_belgian_pdf(db, demo_month, monkeypatch):
    from app.modules.payroll import belgium_payslip_pdf as bpdf
    from app.modules.payroll import service

    t, out = demo_month
    calls = []                                                                   # 2026-12-28: page 2 is no longer printed
    monkeypatch.setattr(bpdf, "draw_be_details_page", lambda *a, **k: calls.append(a))
    for payslip_id in out["payslips"]:
        pdf = service.generate_payslip_pdf_bytes(db, payslip_id, t.org.id)      # single download / ZIP / e-mail
        assert len(_pdf_pages(pdf)) == 1 and "Joint committee" in _pdf_pages(pdf)[0][0]
    assert calls == []


def test_the_pdf_uses_the_standard_layout_and_the_deductions_add_up(db, demo_month):
    """Bug 24 (2026-12-24): page 1 is the standard payslip (Earnings and Deductions side by side, the summary, net pay
    in words, payment) with only the deducted lines (ONSS after the social work bonus, the withholding) adding up to
    Total deductions. Since 2026-12-28 there is no page 2 (as for France)."""
    from decimal import Decimal

    from app.modules.payroll import belgium_payslip_pdf as bpdf
    from app.modules.payroll import service
    from app.modules.payroll.models import PayslipItem

    t, out = demo_month
    for payslip_id in out["payslips"]:
        item = db.get(PayslipItem, payslip_id)
        body = "\n".join(text for text, _ in _pdf_pages(service.generate_payslip_pdf_bytes(db, payslip_id, t.org.id)))
        pages = [text for text, _ in _pdf_pages(service.generate_payslip_pdf_bytes(db, payslip_id, t.org.id))]
        for words in ("Earnings", "Deductions", "Gross Salary", "Total Deductions", "NET PAY", "Net Salary in Words",
                      "Payment Mode", "Employee ONSS (after social work bonus)", "Professional withholding", "NISS / BIS"):
            assert words in pages[0], words
        assert len(pages) == 1                                                  # one page, like France (2026-12-28)
        for words in ("Belgium - payslip details", "Employer contributions (not deducted)", "Bases", "BE-PAYSLIP-1",
                      "Taxable pay for withholding (after employee ONSS)", "Sector minimum wage"):
            assert words not in body, words
        assert "onss employee" not in body and "withholding regular" not in body      # no raw snapshot keys
        rows = bpdf.be_deduction_rows(item.be_calculation_snapshot, item.total_deductions)
        assert sum((amount for _l, _n, amount in rows), Decimal(0)) == Decimal(str(item.total_deductions)).quantize(
            Decimal("0.01"))
        assert [label for label, _n, _a in rows][:2] == ["Employee ONSS (after social work bonus)",
                                                         "Professional withholding"]


def test_deduction_rows_show_the_reductions_as_notes_and_balance_to_the_total():
    from decimal import Decimal

    from app.modules.payroll.belgium_payslip_pdf import be_deduction_rows

    snap = {"be_onss_employee": "392.10", "be_social_work_bonus": "110.54", "be_employee_total": "281.56",
            "be_withholding": "429.40", "be_withholding_regular": "429.40", "be_fiscal_work_bonus": "36.63"}
    rows = be_deduction_rows(snap, "710.96")
    assert [(label, amount) for label, _n, amount in rows] == [
        ("Employee ONSS (after social work bonus)", Decimal("281.56")), ("Professional withholding", Decimal("429.40"))]
    assert "social work bonus € 110,54" in rows[0][1] and "fiscal work bonus € 36,63" in rows[1][1]
    rows = be_deduction_rows(snap, "760.96")                          # an extra stored deduction is never lost
    assert rows[-1][0] == "Other deductions" and rows[-1][2] == Decimal("50.00")


def test_the_payslip_response_keeps_the_belgian_snapshot():
    """Bug 12: response_model stripped beCalculationSnapshot, so the preview fell back to the generic lines."""
    from app.modules.payroll.schemas import PayslipItemResponse

    assert "beCalculationSnapshot" in PayslipItemResponse.model_fields
