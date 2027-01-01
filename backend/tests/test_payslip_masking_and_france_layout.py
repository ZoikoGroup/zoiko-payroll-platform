"""Issue 3: payslip IBAN masking (every country), employee code instead of DB id, and the France bulletin de paie layout.
Lazy imports only (tests/conftest.py documents why)."""
from decimal import Decimal

FULL_IBAN = "FR7630006000011234567890188"
SNAP = {
    "net_social": "3700.00", "net_imposable": "3800.00", "net_a_payer": "3500.00", "employer_total": "1500.00",
    "bases": {"gross": "4333.33", "pas": "3800.00"},
    "pas": {"withheld": "200.00", "rate_type": "PERSONALISED", "rate_pct": "5.2632"},
    "contributions": [
        {"family": "vieillesse_capped", "code": "VC", "base": "4333.33", "ee": "299.00", "er": "372.67"},
        {"family": "csg_deductible", "code": "CSGD", "base": "4261.67", "ee": "261.00", "er": "0"},
        {"family": "sante", "code": "SA", "base": "4333.33", "ee": "0", "er": "333.00"},
    ],
    "calculation": {"relief_granted_period": "0"},
}
EMPLOYEE_LABELS = {"vieillesse_capped": "Old-Age Capped", "csg_deductible": "CSG Deductible"}
EMPLOYER_LABELS = {"sante": "Health (maladie)", "vieillesse_capped": "Old-Age Capped"}


def _data(total="760.00", net="3500.00"):
    return {"employee": "A B", "employeeCode": "FR015", "salary": "4333.33", "overtime": "0", "additionalCompensation": "0",
            "allowanceItems": [], "totalDeductions": total, "netPay": net,
            "complianceFields": {"cadre": "YES", "working_hours": "151.67"}, "designation": "Analyst", "payDate": "2026-11-30"}


def _view(**kw):
    from app.modules.payroll.france_payslip_pdf import fr_payslip_view

    data = kw.pop("data", None) or _data()
    snap = kw.pop("snap", SNAP)
    return fr_payslip_view(data, snap, employee_family_labels=EMPLOYEE_LABELS, employer_family_labels=EMPLOYER_LABELS, **kw)


def test_fr_view_lines_sum_to_total_deductions_to_the_cent():
    v = _view()
    assert v is not None
    assert sum(l["amount"] for l in v["employee_lines"]) + v["pas"]["amount"] == Decimal("760.00") == v["total_deductions"]
    assert [l["label"] for l in v["employee_lines"]] == ["Old-Age Capped", "CSG Deductible"]
    assert [l["label"] for l in v["employer_lines"]] == ["Old-Age Capped", "Health (maladie)"]


def test_fr_view_refuses_when_lines_do_not_reconcile():
    assert _view(data=_data(total="761.00")) is None
    assert _view(data=_data(net="3499.00")) is None
    assert _view(snap={}) is None


def test_fr_view_pas_block_and_nets():
    v = _view()
    assert v["pas"]["net_taxable"] == Decimal("3800.00") and v["pas"]["amount"] == Decimal("200.00")
    assert v["net_social"] == Decimal("3700.00") and v["net_pay"] == Decimal("3500.00")


def test_fr_view_single_base_salary_line_without_configured_components():
    v = _view()
    assert [e["label"] for e in v["earnings"]] == ["Base salary (salaire de base)"]
    assert v["earnings"][0]["amount"] == Decimal("4333.33")


def test_fr_amount_format_is_fr_fr():
    from app.modules.payroll.france_payslip_pdf import fmt_eur, fmt_pct

    assert fmt_eur(Decimal("4333.33")) == "4 333,33 €"      # ordinary spaces, as on screen (2026-12-23)
    assert fmt_eur("1234567.5") == "1 234 567,50 €"
    assert fmt_pct(Decimal("6.9")) == "6,90 %"


def test_fr_pdf_renders_header_fields():
    """Bug 19: the French statutory detail is page 2 of the standard payslip (draw_fr_details_page)."""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from app.modules.payroll.france_payslip_pdf import draw_fr_details_page
    from tests.payslip_pdf_harness import _pdf_text

    v = _view(profile={"legal_name": "Zoiko SAS", "address": "1 rue X", "siren": "123456789", "idcc": "1486"},
              establishment={"siret": "12345678900011"}, full_time_hours=Decimal("151.67"))
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    draw_fr_details_page(c, v, *A4)
    c.showPage()
    c.save()
    text = _pdf_text(buf.getvalue()).replace("\u202f", " ").replace("\xa0", " ")
    for needle in ("Zoiko SAS", "12345678900011", "1486", "FR015", "Net taxable", "net social", "Old-Age Capped", "Health (maladie)", "3 500,00"):
        assert needle in text, needle


# Hugo Petit, Jul 2026 (QA Bug 19): 4 833,33 gross, 10 employee contribution lines 1 004,20, PAS 472,05, net 3 357,08.
HUGO_EE = [("vieillesse_capped", "4005.00", "276.35"), ("vieillesse_uncapped", "4833.33", "19.33"), ("agirc_t1", "4005.00", "126.16"),
           ("agirc_t2", "828.33", "71.57"), ("ceg_t1", "4005.00", "34.44"), ("ceg_t2", "828.33", "8.95"), ("cet", "4833.33", "6.77"),
           ("csg_deductible", "4748.75", "322.92"), ("csg_nondeductible", "4748.75", "113.97"), ("crds", "4748.75", "23.74")]
HUGO_SNAP = {
    "net_social": "3829.13", "net_imposable": "3966.84", "net_a_payer": "3357.08", "employee_total": "1004.20", "employer_total": "2047.96",
    "bases": {"gross": "4833.33", "pas": "3966.84"},
    "pas": {"withheld": "472.05", "rate_type": "NEUTRAL", "rate_pct": "11.90"},
    "contributions": [{"family": f, "code": f.upper(), "base": b, "ee": ee, "er": "0"} for f, b, ee in HUGO_EE]
    + [{"family": "sante", "code": "SA", "base": "4833.33", "ee": "0", "er": "628.33"}],
    "calculation": {"relief_granted_period": "112.28"},
}


def _hugo(db, organization, monkeypatch):
    """A France payslip carrying Hugo's stored figures and frozen France calculation."""
    from app.modules.payroll.models import PayslipItem, PayslipStatus
    from tests.payslip_pdf_harness import render_payslip

    item, _pdf, _text = render_payslip(db, organization, monkeypatch, "FR", code="EMP005", ctc="58000")
    item = db.query(PayslipItem).filter(PayslipItem.id == item.id).one()
    for field, value in (("gross_salary", "4833.33"), ("basic_salary", "1933.33"), ("hra", "966.67"), ("special_allowance", "1933.33"),
                         ("tds", "472.05"), ("total_deductions", "1476.25"), ("net_pay", "3357.08")):
        setattr(item, field, Decimal(value))
    for field in ("pf", "esi", "professional_tax", "lop_deduction", "overtime", "additional_compensation"):
        if hasattr(item, field):
            setattr(item, field, Decimal("0"))
    item.status = PayslipStatus.PENDING
    item.fr_calculation_snapshot = HUGO_SNAP
    db.commit()
    return item


def test_fr_payslip_lists_every_contribution_line_on_screen_and_pdf_in_the_standard_layout(db, organization, monkeypatch):
    """Bug 19 (2026-12-16): the on-screen payslip listed only PAS (total deductions 1 476,25) and the PDF was a different design.
    Now the screen, the PDF and templates list the same 10 contribution lines + PAS, and the PDF is the standard layout, one page
    (the statutory detail page 2 was removed 2026-12-28)."""
    import pdfplumber
    import io

    from app.modules.payroll import service

    item = _hugo(db, organization, monkeypatch)
    data, _item, _run = service.get_payslip_by_id(db, item.id, organization.id)
    lines = data["snapshotDeductionLines"]
    assert [l["label"] for l in lines] == ["Old-Age Capped", "Old-Age Uncapped", "Agirc-Arrco T1", "Agirc-Arrco T2", "CEG T1", "CEG T2",
                                           "CET", "CSG Deductible", "CSG Non-Deductible", "CRDS"]
    assert round(sum(l["amount"] for l in lines) + 472.05, 2) == 1476.25

    _earn, deductions = service.payslip_line_items(dict(data), "FR")
    assert [label for label, _a in deductions][-10:] == [l["label"] for l in lines]       # PDF / templates: the same lines

    pdf = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert len(doc.pages) == 1
        page1 = doc.pages[0]
        text1 = (page1.extract_text() or "").replace("\u202f", " ").replace("\xa0", " ")
        # The footer starts at "Issued by ... Powered by" (payslip_branding, 2027-01-01), above the disclaimer line.
        footer = [w for w in page1.extract_words() if w["text"] == "Issued"][0]
        lowest = max(w["bottom"] for w in page1.extract_words() if w["top"] < footer["top"] - 1)
    assert "Employee Details" in text1 and "BULLETIN DE PAIE" not in text1
    assert "1 933,33" in text1 and "966,67" in text1                    # the stored earnings lines, as on the screen
    for needle in ("Basic Salary", "Housing Allowance", "Other Allowances", "Old-Age Capped", "CRDS", "CSG Non-Deductible", "NET PAY"):
        assert needle in text1, needle
    assert "476,25" in text1 and "357,08" in text1
    # PAS has the same name as on the screen and in the run review (frontend jurisdictionLabels.js), not "Prélèvement à la Source"
    from pathlib import Path
    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")
    assert 'FR: "PAS (income tax at source)"' in js and "PAS (income tax at source)" in text1 and "Prélèvement à la Source" not in text1
    assert lowest < footer["top"] - 2 * 2.83                        # nothing runs into the footer
    for gone in ("statutory details", "Total employer contributions", "RGDU", "Rates shown"):
        assert gone not in text1, gone


def test_mask_iban_keeps_country_and_last_four_only():
    from app.modules.payroll.employee_validation import mask_iban

    masked = mask_iban(FULL_IBAN)
    assert masked.startswith("FR") and masked.endswith("0188") and FULL_IBAN not in masked
    assert mask_iban(masked) == masked
    assert mask_iban(None) is None


def test_safe_compliance_and_routing_never_carry_a_full_iban():
    from app.modules.payroll.payslip_profile import safe_compliance_fields, safe_routing

    cf = safe_compliance_fields({"iban": FULL_IBAN, "nir": "269054958815780"}, "FR")
    assert FULL_IBAN not in str(cf) and "269054958815780" not in str(cf)
    routing = safe_routing([{"key": "iban", "label": "IBAN", "value": FULL_IBAN}, {"key": "bic", "label": "BIC", "value": "BNPAFRPP"}])
    assert FULL_IBAN not in str(routing) and "BNPAFRPP" in str(routing)


def test_generic_payslip_pdf_and_json_mask_iban_and_print_employee_code(db, organization, monkeypatch):
    from app.modules.payroll import service
    from tests.payslip_pdf_harness import render_payslip

    item, _pdf, text = render_payslip(db, organization, monkeypatch, "DE", code="DE042", ctc="60000", compliance={"iban": FULL_IBAN})
    assert FULL_IBAN not in text and FULL_IBAN not in text.replace(" ", "")
    data, _item, _run = service.get_payslip_by_id(db, item.id, organization.id)
    assert FULL_IBAN not in str(data)
    assert data["employeeCode"] == "DE042"


def test_blocked_payslip_prints_the_employee_code_not_the_database_id(db, organization, monkeypatch):
    from tests.payslip_pdf_harness import render_payslip

    item, _pdf, text = render_payslip(db, organization, monkeypatch, "FR", code="FR015", ctc="52000")
    assert "FR015" in text                      # whichever renderer ran (blocked or full), the code is what is printed
