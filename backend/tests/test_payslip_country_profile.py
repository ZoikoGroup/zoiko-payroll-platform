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
    assert any(ln.startswith("Trinidad and Tobago Dollar Sixteen Thousand One Hundred Sixty Four Only") for ln in lines)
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


def test_net_in_words_is_international_with_the_currency_name_for_non_india():
    from app.modules.payroll import payslip_profile as p

    assert p.net_in_words(12345678, "TT", "TTD") == (
        "Trinidad and Tobago Dollar Twelve Million Three Hundred Forty Five Thousand Six Hundred Seventy Eight Only")
    assert "Lakh" not in p.net_in_words(1234567, "US", "USD") and "Crore" not in p.net_in_words(12345678, "US", "USD")


def test_payment_mode_comes_from_bank_routing_and_is_dropped_without_one():
    from app.modules.payroll import payslip_profile as p

    assert p.payment_mode("TT") == "Bank Transfer (EFT)" and p.payment_mode("DE") == "Bank Transfer (SEPA)"
    assert p.payment_mode("SE") is None and p.payment_mode("JP") is None           # no rail on record -> no row


def test_employee_cells_never_contain_empty_values_or_the_payment_mode_filler():
    from app.modules.payroll import payslip_profile as p

    ident = [("TRN", None), ("Payment Mode", "EFT"), ("Bank/Branch Code", "12-3")]
    cells = p.employee_detail_cells("JM", {"employee": "A", "employeeId": 1, "department": "", "designation": None,
                                           "dateOfJoining": "-", "bankName": None, "bankAccount": None,
                                           "routing": [{"label": "Bank/Branch Code", "value": "12-3"}]},
                                    ident, lambda a: "-")
    assert cells == [("Employee Name", "A"), ("Employee ID", "1"), ("Bank/Branch Code", "12-3")]


@pytest.mark.parametrize("module_name", ["belgium_payslip_pdf", "mexico_payslip_pdf"])
def test_dedicated_payslips_do_not_use_the_generic_profile(module_name):
    import importlib

    source = inspect.getsource(importlib.import_module(f"app.modules.payroll.{module_name}"))
    assert "payslip_profile" not in source


def test_dedicated_uk_payslip_does_not_use_the_generic_profile():
    from app.modules.payroll import service

    assert "payslip_profile" not in inspect.getsource(service._render_uk_payslip_pdf_bytes)
