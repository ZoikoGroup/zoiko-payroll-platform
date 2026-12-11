"""QA BUG-004: the shared payslip shows each country's own structure; India is untouched (see
test_payslip_india_golden.py) and the dedicated UK / Belgium / Mexico payslips do not use the profile."""
import inspect
from decimal import Decimal

import pytest

INDIA_ONLY_TEXT = ["House Rent Allowance", "HRA", "Special Allowance", "NEFT", "IFSC", "PAN", "UAN", "Provident Fund",
                   "Rupees", "Lakh", "Crore", "Professional Tax"]


def _tt_rows(org_id):
    from tests.test_payroll_run_payslip_match import _tt_rows as rows

    return rows(org_id)


def _lines(text):
    return [ln.strip() for ln in text.splitlines()]


def test_tt_payslip_pdf_uses_trinidad_and_tobago_structure(db, organization, monkeypatch):
    from tests.payslip_pdf_harness import render_payslip

    rates, slabs = _tt_rows(organization.id)
    _item, _pdf, text = render_payslip(
        db, organization, monkeypatch, "TT", ctc="240000", rates=rates, slabs=slabs,
        compliance={"bir_file_number": "BIR-123", "nibtt_number": "NIB-9", "bank_branch_code": "001-02"})
    lines = _lines(text)
    for expected in ("Basic Salary", "Housing Allowance", "Other Allowances", "PAYE", "NIS", "Health Surcharge",
                     "BIR File No.", "NIBTT No.", "Bank/Branch Code", "Bank Transfer (EFT)"):
        assert expected in lines, expected
    assert "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars Only" in lines
    for banned in INDIA_ONLY_TEXT:
        assert not any(banned in ln for ln in lines), banned
    assert "-" not in lines                                   # no blank "-" rows


def test_tt_payslip_pdf_drops_rows_it_has_no_value_for(db, organization, monkeypatch):
    from tests.payslip_pdf_harness import render_payslip

    rates, slabs = _tt_rows(organization.id)
    _item, _pdf, text = render_payslip(db, organization, monkeypatch, "TT", ctc="240000", rates=rates, slabs=slabs,
                                       compliance={}, bank=False)
    lines = _lines(text)
    assert "-" not in lines
    for label in ("Bank", "Account No.", "BIR File No.", "NIBTT No.", "Bank/Branch Code"):
        assert label not in lines, label
    assert "Employee Name" in lines and "Salary Credit Date" in lines


def test_non_india_lines_with_zero_amounts_are_hidden_and_india_keeps_its_fixed_lines():
    from app.modules.payroll import service

    data = {"basicPay": 1000, "hra": 0, "specialAllowance": 0, "tds": 50.0, "totalDeductions": 50.0}
    tt_earn, _d = service.payslip_line_items_coded(dict(data), "TT")
    assert [(c, label) for c, label, _v in tt_earn] == [("basic", "Basic Salary")]
    in_earn, _d = service.payslip_line_items_coded(dict(data), "IN")
    assert [label for _c, label, _v in in_earn] == ["Basic Salary", "House Rent Allowance (HRA)", "Special Allowance"]
    data["hra"], data["specialAllowance"] = 400, 100
    tt_earn, _d = service.payslip_line_items_coded(dict(data), "TT")
    assert [label for _c, label, _v in tt_earn] == ["Basic Salary", "Housing Allowance", "Other Allowances"]


def test_net_in_words_uses_plural_currency_and_minor_units_for_non_india():
    from app.modules.payroll import payslip_profile as p

    assert p.net_in_words(16164, "TT", "TTD") == "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars Only"
    assert p.net_in_words("16164.50", "TT", "TTD") == (
        "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars and Fifty Cents Only")
    assert p.net_in_words(1, "US", "USD") == "One US Dollar Only"
    assert p.net_in_words("1.01", "US", "USD") == "One US Dollar and One Cent Only"
    assert p.net_in_words(0.5, "UK", "GBP") == "Zero Pounds Sterling and Fifty Pence Only"
    assert p.net_in_words(-12.25, "SE", "SEK") == "Minus Twelve Swedish Kronor and Twenty-Five Ore Only"
    assert p.net_in_words(1234567.89, "JP", "JPY").endswith("Sixty-Eight Japanese Yen Only")       # no minor unit
    assert "Lakh" not in p.net_in_words(12345678, "US", "USD")


def test_frontend_and_backend_currency_word_tables_agree():
    import json
    import re
    from pathlib import Path

    from app.modules.payroll import payslip_profile as p

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "payslipProfile.js").read_text(encoding="utf-8")
    block = js.split("export const CURRENCY_WORDS = {", 1)[1].split("};", 1)[0]
    parsed = {code: tuple(json.loads("[" + body + "]")) for code, body in re.findall(r"^\s+([A-Z]{3}): \[(.*)\],?$", block, re.M)}
    assert parsed == {code: tuple(spec) for code, spec in p.CURRENCIES.items()}


def test_payment_mode_comes_from_bank_routing_else_plain_bank_transfer():
    from app.modules.payroll import payslip_profile as p

    assert p.payment_mode("TT") == "Bank Transfer (EFT)" and p.payment_mode("DE") == "Bank Transfer (SEPA)"
    # Since 2026-12-03 (venu, owner-approved) these six name their real payment system
    # too; a country bank_routing has no rail for still gets a plain "Bank Transfer".
    assert {c: p.payment_mode(c) for c in ("HK", "SG", "SE", "IT", "JP", "NZ")} == {
        "HK": "Bank Transfer (FPS / Autopay)", "SG": "Bank Transfer (GIRO / FAST)", "SE": "Bank Transfer (Bankgiro)",
        "IT": "Bank Transfer (SEPA)", "JP": "Bank Transfer (Zengin)", "NZ": "Bank Transfer (Direct Credit)"}
    assert p.payment_mode("XX") == "Bank Transfer"
    assert "NEFT" not in {p.payment_mode(c) for c in ("TT", "DE", "HK", "SG")}


def test_employee_cells_never_contain_empty_values_or_the_payment_mode_filler():
    from app.modules.payroll import payslip_profile as p

    ident = [("TRN", None), ("Payment Mode", "EFT"), ("Bank/Branch Code", "12-3")]
    cells = p.employee_detail_cells("JM", {"employee": "A", "employeeCode": "E1", "department": "", "designation": None,
                                           "dateOfJoining": "-", "bankName": None, "bankAccount": None,
                                           "routing": [{"label": "Bank/Branch Code", "value": "12-3"}]},
                                    ident, lambda a: "-")
    assert cells == [("Employee Name", "A"), ("Employee ID", "E1"), ("Bank/Branch Code", "12-3")]


@pytest.mark.parametrize("module_name", ["belgium_payslip_pdf", "mexico_payslip_pdf"])
def test_dedicated_payslips_do_not_use_the_generic_profile(module_name):
    import importlib

    source = inspect.getsource(importlib.import_module(f"app.modules.payroll.{module_name}"))
    assert "payslip_profile" not in source


def test_dedicated_uk_payslip_does_not_use_the_generic_profile():
    from app.modules.payroll import service

    uk_src = inspect.getsource(service._render_uk_payslip_pdf_bytes)
    assert "employee_detail_cells" not in uk_src
    assert "earning_labels" not in uk_src


# ── QA BUG-004: every registration country's payslip uses its OWN currency ─────────────────────────────────────

@pytest.mark.parametrize("country", ["TT", "DE", "SE", "HK", "SG", "JP", "NZ", "PL", "MY", "AE", "ES", "IT", "ZA", "CH", "SA", "BR",
                                     "FR", "IE", "NL", "CA", "AU", "US", "PR", "BB", "KY", "DO", "GY", "JM", "BS"])
def test_generic_payslip_pdf_uses_the_countrys_own_currency(db, organization, country):
    """The shared PDF (every country except UK / BE / MX, which have their own documents) prints the country's own
    currency symbol on its amounts and its own currency name in the amount in words."""
    from datetime import date
    from decimal import Decimal

    from app.modules.payroll import payslip_profile, service
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem
    from tests.payslip_pdf_harness import _pdf_text

    emp = PayrollEmployee(organization_id=organization.id, employee_code=f"C-{country}", name="Pay Example", country_code=country,
                          ctc=Decimal("240000"), date_of_joining=date(2024, 4, 1))
    db.add(emp)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="2026-11", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30), pay_date=date(2026, 11, 30))
    db.add(run)
    db.commit()
    item = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id, employee_name="Pay Example",
                       country_code=country, basic_salary=Decimal("1500.00"), gross_pay=Decimal("1500.00"), net_pay=Decimal("1500.00"),
                       total_deductions=Decimal("0"))
    db.add(item)
    db.commit()
    text = _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, organization.id))
    code = service._get_currency_code(country)
    symbol = service._get_currency_symbol(country)
    assert f"Amount ({symbol})" in text, f"{country}: amount header should use {symbol!r}"
    assert f"{symbol} 1,500.00" in text or "1,500.00" in text or (country == "DE" and "1.500,00" in text)
    spec = payslip_profile.CURRENCIES[code]
    assert f"One Thousand Five Hundred {spec[1]} Only" in text, f"{country}: amount in words should name {spec[1]!r}"
    assert "NEFT" not in text and "Rupee" not in text


# ── (b) batch 1: countries whose identifier the frontend defines but the PDF mapping lacked ─────────────────

@pytest.mark.parametrize("country,label,key", [
    ("IE", "PPSN", "ppsn"), ("SE", "Personnummer", "swedish_id_number"), ("IT", "Codice fiscale", "codice_fiscale"),
    ("CH", "AHV No.", "ahv_number"), ("NL", "BSN", "bsn"), ("BR", "CPF", "cpf"), ("ZA", "SARS Tax Number", "tax_number"),
])
def test_identifier_rows_match_the_frontend_payslip_definition(country, label, key):
    """The labels and compliance_fields keys are the ones frontend/src/utils/jurisdictionLabels.js IDENTITY_FIELD uses."""
    import re
    from pathlib import Path

    from app.modules.payroll import payslip_profile, service

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")
    assert re.search(rf'{country}: \{{ label: "{re.escape(label)}", get: \(p\) => p\.complianceFields\?\.{key} \}}', js), "frontend definition"
    rows = service._payslip_identity_rows(country, {"complianceFields": {key: "VALUE-1"}})
    assert rows[0] == (label, "VALUE-1") and len(rows) == 3
    cells = payslip_profile.employee_detail_cells(country, {"employee": "A", "employeeCode": "E1"}, rows, lambda a: "-")
    assert (label, "VALUE-1") in cells and not any(value in (None, "", "-") for _l, value in cells)
    empty = payslip_profile.employee_detail_cells(
        country, {"employee": "A", "employeeCode": "E1"}, service._payslip_identity_rows(country, {"complianceFields": {}}), lambda a: "-")
    assert [lbl for lbl, _v in empty] == ["Employee Name", "Employee ID"]            # no blank identifier row


@pytest.mark.parametrize("country", ["FR", "ES", "AE", "JP", "NZ", "PL", "MY", "SA"])
def test_countries_with_no_identifier_source_show_no_identifier_rows(country):
    """NO SOURCE in the repo for what these countries' payslips must list: nothing is invented, no blank row is printed."""
    from app.modules.payroll import payslip_profile, service

    cells = payslip_profile.employee_detail_cells(
        country, {"employee": "A", "employeeCode": "E1"}, service._payslip_identity_rows(country, {"complianceFields": {}}), lambda a: "-")
    assert [lbl for lbl, _v in cells] == ["Employee Name", "Employee ID"]
