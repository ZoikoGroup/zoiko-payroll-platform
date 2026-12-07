"""Issue 3: payslip IBAN masking (every country), employee code instead of DB id, and the France bulletin de paie layout.
Lazy imports only (tests/conftest.py documents why)."""
from decimal import Decimal

FULL_IBAN = "FR7630006000011234567890189"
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

    assert fmt_eur(Decimal("4333.33")) == "4 333,33 €"
    assert fmt_eur("1234567.5") == "1 234 567,50 €"
    assert fmt_pct(Decimal("6.9")) == "6,90 %"


def test_fr_pdf_renders_header_fields():
    from app.modules.payroll.france_payslip_pdf import render_fr_payslip
    from tests.payslip_pdf_harness import _pdf_text

    v = _view(profile={"legal_name": "Zoiko SAS", "address": "1 rue X", "siren": "123456789", "idcc": "1486"},
              establishment={"siret": "12345678900011"}, full_time_hours=Decimal("151.67"))
    text = _pdf_text(render_fr_payslip(v)).replace(" ", " ")
    for needle in ("Zoiko SAS", "SIRET 12345678900011", "IDCC 1486", "FR015", "salaire de base", "4 333,33"):
        assert needle in text, needle


def test_mask_iban_keeps_country_and_last_four_only():
    from app.modules.payroll.employee_validation import mask_iban

    masked = mask_iban(FULL_IBAN)
    assert masked.startswith("FR") and masked.endswith("0189") and FULL_IBAN not in masked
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
