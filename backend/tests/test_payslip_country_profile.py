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

    from app.modules.payroll import uk_payslip_pdf

    for uk_src in (inspect.getsource(service._render_uk_payslip_pdf_bytes), inspect.getsource(uk_payslip_pdf)):
        assert "employee_detail_cells" not in uk_src
        assert "earning_labels" not in uk_src


# ── UK payslip layout (ZP-UK-PSL-001 wireframe, 2027-01-01) ─────────────────────────────────────────────────────
def _uk_data(**over):
    data = {"id": 7, "employee": "Olivia Bennett", "employeeCode": "ZU-0004", "department": "Finance", "bankAccount": "12345678",
            "basicPay": 3000, "hra": 0, "specialAllowance": 500, "allowanceItems": [{"label": "Car allowance", "amount": 250}],
            "overtime": 120, "additionalCompensation": 0, "salary": 3870, "tds": 474.2, "niEmployee": 165.6, "employeePension": 96.75,
            "studyLoanDeduction": 42, "attendanceDeduction": 0, "totalDeductions": 778.55, "netPay": 3091.45,
            "employerPension": 116.1, "employerNi": 455.25, "payslipNumber": "PS-UK-7"}
    data.update(over)
    return data


def _uk_details(**over):
    uk = {"taxCode": "1257L", "taxBasis": "Cumulative", "niCategory": "A", "nino": "QQ123456C", "taxMonth": 9, "taxYear": "2026/27",
          "payeReference": "123/AB45678",
          "ytd": {"gross": 34830, "tax": 4267.8, "ni": 1490.4, "pension": 870.75, "net": 27823.05, "employerPension": 1044.9}}
    uk.update(over)
    return uk


def _uk_render(data=None, uk=None, **kw):
    import io
    from datetime import date

    from pypdf import PdfReader

    from app.modules.payroll import uk_payslip_pdf
    args = dict(period_start=date(2026, 12, 1), period_end=date(2026, 12, 31), pay_date=date(2026, 12, 31),
                company_name="Zoiko Industries Ltd", company_address="1 King Street, London EC2V 8AU", logo_ref=None, approved=True)
    args.update(kw)
    pdf = uk_payslip_pdf.render(data or _uk_data(), uk or _uk_details(), **args)
    reader = PdfReader(io.BytesIO(pdf))
    return reader, " ".join("\n".join(page.extract_text() for page in reader.pages).split())


def test_uk_pdf_has_every_wireframe_zone_in_order_with_masked_ids():
    reader, text = _uk_render()
    assert len(reader.pages) == 1
    zones = ["ZI", "Zoiko Industries Ltd", "MONTHLY PAYSLIP", "UK / TAX YEAR 2026-27", "LEGAL EMPLOYER", "PAYE ref: 123/AB45678",
             "EMPLOYEE", "Olivia Bennett", "Employee: ZU-0004 · NI: *** ** ** 56 *", "Department: Finance",
             "PAY PERIOD", "01–31 Dec 2026", "PAY DATE", "31 Dec 2026", "TAX PERIOD", "MONTH 09",
             "TAX CODE", "1257L", "NI CATEGORY", "REGIME", "ENGLAND", "PENSION",
             "01 EARNINGS", "02 DEDUCTIONS", "Fixed monthly salary", "£3,500.00", "PAYE income tax", "£474.20", "Car allowance",
             "Employee Class 1 NI", "Variable-time earnings", "Pension", "Student loan", "GROSS PAY", "£3,870.00",
             "TOTAL DEDUCTIONS", "£778.55", "NET PAY", "THIS PERIOD", "£3,091.45", "TAX YEAR TO DATE NET", "£27,823.05",
             "03 CUMULATIVE / TAX BASIS", "Gross pay YTD", "£34,830.00", "PAYE YTD", "Employee NI YTD", "Pension (employee) YTD",
             "Taxable pay YTD", "—", "Tax basis", "Cumulative", "04 EMPLOYER PAID / PAYMENT", "Employer pension", "£116.10",
             "Employer Class 1 NI", "£455.25", "Employer pension YTD", "£1,044.90", "BACS to account ****5678",
             "Employer contributions are not deducted from your pay.", "CONDITIONAL FIELDS", "Student loan repayment deducted",
             "Issued by Zoiko Industries Ltd · Powered by", "Payslip PS-UK-7 · Page 1 of 1"]
    at = 0
    for zone in zones:
        found = text.find(zone, at)
        assert found >= 0, (zone, text[at:at + 200])
        at = found + len(zone)
    for hidden in ("QQ123456C", "12345678 ", "Accounts Office", "DRAFT", "does not require a signature"):
        assert hidden not in text, hidden


def test_uk_pdf_draft_pill_regime_and_no_optional_lines():
    _reader, text = _uk_render(_uk_data(studyLoanDeduction=0, overtime=0, salary=3750, totalDeductions=736.55, netPay=3013.45),
                               _uk_details(taxCode="S1257L", taxBasis="Week 1/Month 1", nino=None), approved=False)
    assert "DRAFT" in text and "SCOTLAND" in text and "NI: Not provided" in text
    assert "Student loan" not in text and "Variable-time earnings" not in text
    assert "Tax basis: Week 1/Month 1 (non-cumulative)" in text
    _reader, text = _uk_render(_uk_data(studyLoanDeduction=0, overtime=0, salary=3750, totalDeductions=736.55, netPay=3013.45),
                               _uk_details(taxCode="C1257L"))
    assert "WALES" in text and "None this period" in text


def test_uk_pdf_names_a_shortfall_and_refuses_lines_above_the_totals():
    import pytest

    from app.modules.payroll.uk_payslip_pdf import UKPayslipMismatch
    _reader, text = _uk_render(_uk_data(salary=3900, totalDeductions=800, netPay=3100))
    assert "Other pay £30.00" in text and "Other deductions £21.45" in text
    with pytest.raises(UKPayslipMismatch, match="but the net pay is £3,000.00") as exc:
        _uk_render(_uk_data(netPay=3000))
    assert "Recalculate the payroll run" in str(exc.value)
    with pytest.raises(UKPayslipMismatch, match="earnings on this payslip add up to £3,870.00, but the gross pay is £3,800.00"):
        _uk_render(_uk_data(salary=3800, netPay=3021.45))


def test_uk_pdf_draws_the_organisations_own_logo_or_its_initials(tmp_path):
    from PIL import Image as PILImage

    logo = tmp_path / "logo.jpg"
    PILImage.new("RGB", (400, 120), (30, 60, 140)).save(logo, format="JPEG")
    reader, text = _uk_render(logo_ref=str(logo))
    assert len(reader.pages[0]["/Resources"].get("/XObject") or {}) == 2     # the organisation's logo + Powered-by logo
    assert not text.startswith("ZI ")
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    reader, text = _uk_render(logo_ref=str(broken))
    assert len(reader.pages[0]["/Resources"].get("/XObject") or {}) == 1     # initials badge instead, never fails
    assert text.startswith("ZI Zoiko Industries Ltd")


def test_uk_pdf_long_payslip_continues_with_page_n_of_m():
    items = [{"label": f"Project allowance {i} with a long descriptive name", "amount": 10} for i in range(120)]
    reader, text = _uk_render(_uk_data(allowanceItems=items, salary=4820, totalDeductions=778.55, netPay=4041.45))
    assert len(reader.pages) > 1
    assert "Project allowance 119" in text and f"Page 1 of {len(reader.pages)}" in text
    assert all("01 EARNINGS" in page.extract_text() for page in reader.pages if "Project allowance" in page.extract_text())


# ── US payslip layout (ZP-US-PSL-001 wireframe, 2027-01-01) ─────────────────────────────────────────────────────
def _us_data(**over):
    data = {"id": 9, "employee": "Jordan Rivera", "employeeCode": "ZUS-0012", "bankAccount": "000123456789",
            "basicPay": 6000, "hra": 0, "specialAllowance": 250, "allowanceItems": [{"label": "Remote work stipend", "amount": 100}],
            "overtime": 337.5, "overtimeCalculation": {"hourlyRate": "37.50",
                                                       "lines": [{"band": "OT", "hours": "6.00", "multiplier": "1.5", "amount": "337.50"}]},
            "additionalCompensation": 0, "salary": 6687.5, "federalIncomeTax": 812.4, "socialSecurity": 414.63, "medicare": 96.97,
            "stateIncomeTax": 401.25, "localTax": 0, "stateDisabilityInsurance": 80.25, "stateProgramDeductions": 0,
            "employeePension": 200, "attendanceDeduction": 0, "totalDeductions": 2005.5, "netPay": 4682, "payslipNumber": "PS-US-9",
            "ssn": "123-45-6789"}
    data.update(over)
    return data


def _us_details(**over):
    us = {"workState": "CA", "payFrequency": "Monthly", "employerPhone": "+1 (415) 555-0142", "calendarYear": 2026,
          "ytd": {"gross": 78250, "taxes": 21042.6, "deductions": 2400, "net": 54807.4}}
    us.update(over)
    return us


def _us_render(data=None, us=None, **kw):
    import io
    from datetime import date

    from pypdf import PdfReader

    from app.modules.payroll import us_payslip_pdf
    args = dict(period_start=date(2026, 12, 1), period_end=date(2026, 12, 31), pay_date=date(2026, 12, 31),
                company_name="Zoiko Industries Inc", company_address="500 Market Street, San Francisco, CA 94105", logo_ref=None,
                approved=True)
    args.update(kw)
    pdf = us_payslip_pdf.render(data or _us_data(), us or _us_details(), **args)
    reader = PdfReader(io.BytesIO(pdf))
    return reader, pdf, " ".join("\n".join(page.extract_text() for page in reader.pages).split())


def test_us_pdf_is_letter_size_with_every_wireframe_zone_and_no_ssn():
    reader, _pdf, text = _us_render()
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert (round(float(box.width)), round(float(box.height))) == (612, 792)      # US Letter
    for zone in ["ZI", "Zoiko Industries Inc", "EARNINGS STATEMENT", "UNITED STATES / STATE-AWARE PAYSLIP", "EMPLOYER OF RECORD",
                 "Employer support: +1 (415) 555-0142", "EMPLOYEE", "Jordan Rivera", "Employee ID: ZUS-0012", "Work state: CA",
                 "PAY PERIOD", "Dec 01 – Dec 31, 2026", "PAY DATE", "Dec 31, 2026", "PAY FREQUENCY", "Monthly",
                 "01 EARNINGS", "Hours", "Rate", "Regular salary", "$6,250.00", "Remote work stipend", "Overtime (1.5×)", "6.00",
                 "$56.25", "$337.50", "GROSS PAY", "$6,687.50", "04 NET PAY", "Employee taxes", "($1,805.50)", "($200.00)",
                 "NET PAY", "$4,682.00 USD", "02 EMPLOYEE TAXES", "Federal income tax", "$812.40", "Social Security", "Medicare",
                 "05 PAYMENT / YTD", "Direct deposit ****6789", "YTD gross (2026)", "$78,250.00", "YTD employee taxes",
                 "YTD net pay", "$54,807.40", "State income tax — CA", "State disability insurance — CA",
                 "TOTAL EMPLOYEE TAXES", "06 DYNAMIC LEGAL DISCLOSURES", "State disability insurance is withheld for CA",
                 "03 DEDUCTIONS", "Retirement plan (employee)", "TOTAL DEDUCTIONS", "Issued by Zoiko Industries Inc · Powered by",
                 "Payslip PS-US-9 · Page 1 of 1"]:
        assert zone in text, zone
    for hidden in ("123-45-6789", "000123456789", "DRAFT", "SSN", "NEFT", "Rupee"):
        assert hidden not in text, hidden


def test_us_pdf_draft_no_state_tax_disclosure_and_old_combined_withholding():
    # Texas: no state income tax on wages; a payslip from before the federal / state / local split shows tds as federal.
    _r, _pdf, text = _us_render(_us_data(federalIncomeTax=0, stateIncomeTax=0, stateDisabilityInsurance=0, tds=1213.65,
                                         employeePension=0, overtime=0, overtimeCalculation=None, salary=6350,
                                         totalDeductions=1725.25, netPay=4624.75),
                                _us_details(workState="TX", employerPhone=None), approved=False)
    assert "DRAFT" in text and "Texas has no state income tax on wages." in text and "Federal income tax $1,213.65" in text
    assert "State income tax" not in text and "Overtime" not in text and "Employer support: —" in text
    assert "03 DEDUCTIONS None this period" in text


def test_us_pdf_names_a_shortfall_and_refuses_lines_above_the_totals():
    import pytest

    from app.modules.payroll.us_payslip_pdf import USPayslipMismatch
    _r, _pdf, text = _us_render(_us_data(salary=6700, totalDeductions=2010, netPay=4690))
    assert "Other pay — — $12.50" in text and "Other deductions $4.50" in text
    with pytest.raises(USPayslipMismatch, match=r"but the net pay is \$4,000.00") as exc:
        _us_render(_us_data(netPay=4000))
    assert "Recalculate the payroll run" in str(exc.value)
    with pytest.raises(USPayslipMismatch, match=r"taxes and deductions on this payslip add up to \$2,005.50, but its total "
                                                r"deductions are \$1,900.00"):
        _us_render(_us_data(totalDeductions=1900, netPay=4787.5))


def test_us_pdf_draws_the_organisations_own_logo_and_a_long_payslip_runs_on(tmp_path):
    from PIL import Image as PILImage

    logo = tmp_path / "logo.jpg"
    PILImage.new("RGB", (400, 120), (30, 60, 140)).save(logo, format="JPEG")
    reader, _pdf, text = _us_render(logo_ref=str(logo))
    assert len(reader.pages[0]["/Resources"].get("/XObject") or {}) == 2     # the organisation's logo + Powered-by logo
    items = [{"label": f"Project stipend {i} with a long descriptive name", "amount": 10} for i in range(80)]
    reader, _pdf, text = _us_render(_us_data(allowanceItems=items, salary=7387.5, netPay=5382))
    assert len(reader.pages) > 1 and "Project stipend 79" in text and f"Page 1 of {len(reader.pages)}" in text
    assert "$5,382.00 USD" in text


def test_us_payslip_details_year_to_date_resets_in_january(db, organization):
    """Calendar-year-to-date from approved US runs paid earlier the same year plus this payslip; January starts again."""
    from datetime import date
    from decimal import Decimal as D

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    emp = PayrollEmployee(organization_id=organization.id, name="Year Employee", employee_code="YTD-US", country_code="US",
                          work_state="NY", pay_frequency="Bi-Weekly")
    db.add(emp)
    db.flush()
    items = {}
    for key, pay_date, status in (("nov", date(2026, 11, 30), "Approved"), ("dec", date(2026, 12, 31), "Draft"),
                                  ("jan", date(2027, 1, 31), "Draft"), ("draft_oct", date(2026, 10, 31), "Draft")):
        run = PayrollRun(organization_id=organization.id, period_label=key, period_start=pay_date.replace(day=1),
                         period_end=pay_date, pay_date=pay_date, status=status)
        db.add(run)
        db.flush()
        item = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id, employee_name=emp.name,
                           country_code="US", gross_pay=D("1000"), tds=D("100"), social_security=D("62"), medicare=D("14.5"),
                           total_deductions=D("226.5"), net_pay=D("773.5"))
        db.add(item)
        db.flush()
        items[key] = (item, run)
    db.commit()
    dec = service.us_payslip_details(db, *items["dec"])
    assert dec["ytd"] == {"gross": 2000.0, "taxes": 353.0, "deductions": 100.0, "net": 1547.0}   # Nov (approved) + this Dec
    assert dec["workState"] == "NY" and dec["payFrequency"] == "Bi-Weekly" and dec["calendarYear"] == 2026
    assert "ssn" not in str(dec).lower()
    jan = service.us_payslip_details(db, *items["jan"])
    assert jan["ytd"]["gross"] == 1000.0 and jan["calendarYear"] == 2027


def test_shared_layout_shows_the_organisations_own_logo_or_initials_and_powered_by(db, organization, monkeypatch, tmp_path):
    """payslip_branding (2027-01-01): the shared layout (most countries, Belgium and France page 1) shows the payslip's own
    organisation's logo in the banner, or its initials badge; Zoiko Payroll only as "Powered by" in the footer."""
    import io

    from PIL import Image as PILImage
    from pypdf import PdfReader

    from app.modules.organizations.models import Organization
    from app.modules.payroll import service
    from tests.payslip_pdf_harness import render_payslip

    item, pdf, text = render_payslip(db, organization, monkeypatch, "DE")
    flat = " ".join(text.split())
    assert "Issued by Golden Co · Powered by" in flat and "does not require a signature" in flat
    assert len(PdfReader(io.BytesIO(pdf)).pages[0]["/Resources"].get("/XObject") or {}) == 1      # the footer logo only
    # Another organisation's logo is never used; this organisation's own upload is.
    other = Organization(organization_name="Other Org", organization_code="OTHERLOGO", logo_path=str(tmp_path / "other.png"))
    db.add(other)
    PILImage.new("RGB", (300, 90), (10, 10, 10)).save(tmp_path / "other.png")
    db.commit()
    assert len(PdfReader(io.BytesIO(service.generate_payslip_pdf_bytes(db, item.id, organization.id))).pages[0]["/Resources"]
               .get("/XObject") or {}) == 1
    logo = tmp_path / "mine.jpg"
    PILImage.new("RGB", (400, 120), (200, 60, 30)).save(logo, format="JPEG")
    organization.logo_path = str(logo)
    db.commit()
    reader = PdfReader(io.BytesIO(service.generate_payslip_pdf_bytes(db, item.id, organization.id)))
    assert len(reader.pages[0]["/Resources"].get("/XObject") or {}) == 2                           # + the organisation's logo
    organization.logo_path = str(tmp_path / "missing.png")                                          # a broken upload never blocks
    db.commit()
    assert service.generate_payslip_pdf_bytes(db, item.id, organization.id)[:5] == b"%PDF-"


# ── QA BUG-004: every registration country's payslip uses its OWN currency ─────────────────────────────────────

@pytest.mark.parametrize("country", ["TT", "DE", "SE", "HK", "SG", "JP", "NZ", "PL", "MY", "AE", "ES", "IT", "ZA", "CH", "SA", "BR",
                                     "FR", "IE", "NL", "CA", "AU", "PR", "BB", "KY", "DO", "GY", "JM", "BS"])
def test_generic_payslip_pdf_uses_the_countrys_own_currency(db, organization, country):
    """The shared PDF (every country except UK / US / BE / MX, which have their own documents) prints the country's own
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
    from app.modules.payroll.money_format import money_symbol
    assert f"Amount ({money_symbol(country, symbol)})" in text, f"{country}: amount header should use the money symbol"
    from app.modules.payroll.money_format import format_money
    assert format_money(1500, country) in text, f"{country}: amounts the country's way ({format_money(1500, country)!r})"
    if code in service._WHOLE_UNIT_CURRENCIES:       # Bug 13: yen has no minor unit
        assert "1,500.00" not in text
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


# ── QA bugs 6 / 7 / 8 (2026-12-12): payslip lines add up to Total Deductions; long masked numbers fit ─────────

def _payslip_item(db, organization, country, **fields):
    """A synthetic run + payslip item (no calculation is run; the frozen figures are given)."""
    from datetime import date

    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    emp = PayrollEmployee(organization_id=organization.id, employee_code=f"Q-{country}", name="Pay Example", country_code=country,
                          ctc=Decimal("48000"), date_of_joining=date(2025, 1, 13))
    db.add(emp)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="2026-10", period_start=date(2026, 10, 1),
                     period_end=date(2026, 10, 31), pay_date=date(2026, 11, 1))
    db.add(run)
    db.commit()
    item = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id, employee_name="Pay Example",
                       country_code=country, basic_salary=Decimal("4000.00"), gross_pay=Decimal("4000.00"), **fields)
    db.add(item)
    db.commit()
    return item, run


def test_puerto_rico_payslip_lists_state_disability_insurance():
    """Bug 6: Puerto Rico's SINOT travels in stateDisabilityInsurance; the PDF printed it for US only."""
    from app.modules.payroll import service

    data = {"basicPay": 4000, "hra": 0, "specialAllowance": 0, "tds": 348.33, "socialSecurity": 248.0, "medicare": 58.0,
            "stateDisabilityInsurance": 12.0, "totalDeductions": 666.33}
    _earn, ded = service.payslip_line_items(dict(data), "PR")
    assert ("State Disability Insurance", 12.0) in ded
    assert round(sum(a for _l, a in ded), 2) == 666.33


def test_ireland_payslip_itemises_usc_prsi_from_the_snapshot():
    """Bug 7: PAYE is `tds`; USC / PRSI / MyFutureFund / LPT live only in the frozen calculation. Zero lines are hidden."""
    from app.modules.payroll import service

    data = {"basicPay": 3291.67, "hra": 0, "specialAllowance": 0, "tds": 493.07, "totalDeductions": 647.78,
            "ieDeductions": {"usc": 49.01, "prsiEmployee": 105.70, "myFutureFundEmployee": 0, "lpt": 0}}
    _earn, ded = service.payslip_line_items(dict(data), "IE")
    assert ded == [("PAYE", 493.07), ("USC (Universal Social Charge)", 49.01), ("PRSI (Employee)", 105.70)]
    assert round(sum(a for _l, a in ded), 2) == 647.78


def test_snapshot_deduction_lines_feed_the_on_screen_payslip(db, organization):
    """Bugs 7 / 8: the API sends the same snapshot lines the PDF prints, so the on-screen payslip cannot drift from it."""
    from app.modules.payroll import service

    pl, run = _payslip_item(db, organization, "PL", pl_calculation_snapshot={
        "pl_zus_employee": {"EMERYTALNE": "390.40", "RENTOWE": "60.00", "CHOROBOWE": "98.00"}, "pl_health": "310.64"})
    lines = service._serialize_payslip(pl, run, country="PL")["snapshotDeductionLines"]
    assert sorted((ln["label"], ln["amount"]) for ln in lines) == sorted([
        ("ZUS Pension (emerytalne)", 390.40), ("ZUS Disability (rentowe)", 60.0), ("ZUS Sickness (chorobowe)", 98.0),
        ("Health contribution (zdrowotna)", 310.64)])

    ie, run = _payslip_item(db, organization, "IE", ie_calculation_snapshot={
        "usc": {"amount": "49.01"}, "prsi": {"employee": "105.70"}, "myfuturefund": {"employee": "0"}, "lpt": {"amount": "0"}})
    out = service._serialize_payslip(ie, run, country="IE")
    assert out["ieDeductions"] == {"usc": 49.01, "prsiEmployee": 105.70, "myFutureFundEmployee": 0.0, "lpt": 0.0}
    assert [ln["code"] for ln in out["snapshotDeductionLines"]] == ["snapshot_ie_usc", "snapshot_ie_prsi_employee"]

    tt, run = _payslip_item(db, organization, "TT")
    assert service._serialize_payslip(tt, run, country="TT")["snapshotDeductionLines"] == []


def test_long_masked_account_and_iban_fit_their_cells(db, organization):
    """Bug 8: a 26-digit Polish account and its IBAN printed one X per hidden digit and ran into the next cell."""
    from app.modules.payroll import service
    from tests.payslip_pdf_harness import _pdf_text

    item, _run = _payslip_item(db, organization, "PL", bank_name="Example Bank", bank_account="0" * 22 + "3681",
                               compliance_fields={"iban": "PL" + "0" * 22 + "3681"}, net_pay=Decimal("4000.00"),
                               total_deductions=Decimal("0"))
    text = _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, organization.id))
    assert "XXXX3681" in text and "PLXXXX3681" in text
    assert "XXXXX" not in text                                 # no long run of mask characters left
    assert "0" * 22 not in text                                # nothing hidden is revealed


def test_run_grid_rate_badge_never_shows_a_rule_sentence():
    """Bug 9: Malaysia's first table row is a treatment rule, and its text was printed in the rate badge."""
    from app.modules.payroll import service

    assert service._rate_badge("PCB_NORMAL: Basic salary — base pay under the contract of service", 0, 8000) == "0%"
    assert service._rate_badge("PCB_NORMAL: Basic salary", 488, 5000) == "10%"
    assert service._rate_badge("12%", 488, 5000) == "12%"                   # a real rate label is kept
    assert service._rate_badge("Nil (87A rebate)", 0, 5000) == "Nil (87A rebate)"
    assert service._rate_badge("—", 0, 5000) == "—"
    assert service._rate_badge("Some rule", 10, 0) == "—"


def test_account_number_is_not_printed_twice_from_the_routing_rows():
    """Bug 9: Malaysia (also Brazil / South Africa) lists the account among its routing rows; it is the Account No. cell."""
    from app.modules.payroll import payslip_profile as p

    mask = lambda a: "X" * (len(a) - 4) + a[-4:]                            # noqa: E731
    data = {"employee": "A", "employeeCode": "E1", "bankName": "Example Bank", "bankAccount": "1000006443",
            "routing": [{"key": "swift_bic", "label": "SWIFT / BIC", "value": "EXAMMYKL"},
                        {"key": "bank_account", "label": "Account Number", "value": "1*****6443"}]}
    cells = p.employee_detail_cells("MY", data, [], mask)
    assert ("Account No.", "XXXXXX6443") in cells and ("SWIFT / BIC", "EXAMMYKL") in cells
    assert "Account Number" not in [label for label, _v in cells]
    # With no account on file, the routing row is still the only place the account is shown.
    no_account = p.employee_detail_cells("MY", {**data, "bankAccount": None}, [], mask)
    assert ("Account Number", "1*****6443") in no_account


# ── QA bug 10 (2026-12-13): the PDF and the on-screen payslip / run preview use the same deduction names ─────

def test_saudi_payslip_pdf_lines_use_the_gosi_names():
    """Bug 10: the PDF read "Social Security" / "Workplace Pension" while the screen read the GOSI names."""
    from app.modules.payroll import service

    data = {"basicPay": 3800, "hra": 1900, "specialAllowance": 3800, "tds": 0, "socialSecurity": 42.75,
            "employeePension": 513.0, "totalDeductions": 555.75}
    _earn, ded = service.payslip_line_items(dict(data), "SA")
    assert ded == [("GOSI SANED / Unemployment (Employee)", 42.75), ("GOSI Pension (Employee)", 513.0)]


def test_pdf_and_screen_deduction_names_are_identical_for_every_country():
    """One test over every country both sides name: a name added on one side only fails here (Saudi, Brazil, Singapore,
    South Africa and Australia had drifted apart)."""
    import re
    from pathlib import Path

    from app.modules.payroll import service

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")
    screen = {}
    for const, key in (("SOCIAL_SECURITY_LABELS", "socialSecurity"), ("MEDICARE_LABELS", "medicare"),
                       ("EMPLOYEE_PENSION_LABELS", "employeePension"), ("NI_EMPLOYEE_LABELS", "niEmployee"),
                       ("STUDY_LOAN_LABELS", "studyLoanDeduction")):
        block = js.split(f"const {const} = {{", 1)[1].split("};", 1)[0]
        block = "\n".join(line.split("//", 1)[0] for line in block.splitlines())        # drop comments
        for country, label in re.findall(r'\b([A-Z]{2}):\s*"([^"]+)"', block):
            screen.setdefault(country, {})[key] = label
    assert screen == service._PAYSLIP_OTHER_LABELS



# ── QA bug 11 (2026-12-13): one money style per country on the PDF, the payslip screen and the run preview; BSN masked ─

def test_pdf_money_style_follows_the_country():
    from app.modules.payroll import service

    styles = service._COUNTRY_MONEY_STYLE
    assert service._styled_money(3166.67, "€", styles["NL"]) == "€ 3.166,67"
    assert service._styled_money(3166.67, "€", styles["DE"]) == "3.166,67 €"
    assert service._styled_money(3166.67, "€", styles["IE"]) == "€3,166.67"
    assert service._styled_money(1234567.5, "€", styles["FR"]) == "1 234 567,50 €"
    assert service._styled_money(-12.5, "€", styles["NL"]) == "-€ 12,50"           # 2026-12-23: the sign in front of everything


def test_frontend_and_backend_money_styles_agree():
    import re
    from pathlib import Path

    from app.modules.payroll import service

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "currency.js").read_text(encoding="utf-8")
    block = js.split("export const COUNTRY_MONEY_STYLE = {", 1)[1].split("};", 1)[0]
    parsed = {}
    for c, g, d, f, sp, extra in re.findall(r'([A-Z]{2}): \{ group: "(.*?)", decimal: "(.*?)", symbolFirst: (true|false), '
                                            r'space: (true|false)(.*?) \}', block):
        row = {"group": g.encode().decode("unicode_escape"), "decimal": d, "symbolFirst": f == "true", "space": sp == "true"}
        if "indian: true" in extra:
            row["indian"] = True
        sym = re.search(r'symbol: "(.*?)"', extra)
        if sym:
            row["symbol"] = sym.group(1).encode().decode("unicode_escape")
        parsed[c] = row
    assert parsed == service._COUNTRY_MONEY_STYLE


def test_money_is_written_the_same_way_on_the_pdf_the_payslip_screen_and_the_run():
    """2026-12-23: the run, the on-screen payslip and the PDF wrote one amount three ways (India "₹ 123,456.78" on the PDF,
    "₹1,23,456.78" on screen; a template PDF "€ 1,583.33" for the Netherlands). The frontend validation script holds one table of
    samples (MONEY_SAMPLES) checked against formatMoneyForCountry and the run formatter; the PDF's format_money must give the same."""
    import json
    import re
    from pathlib import Path

    from app.modules.payroll.money_format import format_money

    js = (Path(__file__).resolve().parents[2] / "frontend" / "scripts" / "payslip-deduction-lines-validation.mjs").read_text(encoding="utf-8")
    block = js.split("const MONEY_SAMPLES = [", 1)[1].split("];", 1)[0]
    samples = [json.loads(row) for row in re.findall(r'(\[".*?\])', block)]
    assert len(samples) >= 20
    for country, _code, amount, expected in samples:
        assert format_money(amount, country) == expected, (country, amount)


def test_belgium_france_pdfs_use_the_country_way():
    from decimal import Decimal

    from app.modules.payroll import belgium_payslip_pdf, france_payslip_pdf

    assert belgium_payslip_pdf._eur(Decimal("110.54")) == "€ 110,54"             # was "EUR 110.54"
    assert france_payslip_pdf.fmt_eur(Decimal("4333.33")) == "4 333,33 €"        # ordinary space, as on screen
    assert service_code("AT") == "EUR" and service_code("PT") == "EUR"           # their PDF printed "$"


def service_code(country):
    from app.modules.payroll.service import _get_currency_code
    return _get_currency_code(country)


def test_netherlands_payslip_masks_the_bsn_like_the_screen():
    """The PDF printed the BSN in full (250752917) while the on-screen payslip showed 2****2917. Synthetic number."""
    from app.modules.payroll import payslip_profile

    out = payslip_profile.safe_compliance_fields({"bsn": "123456789", "iban": "NL00TEST0000000000"}, "NL")
    assert out["bsn"] == "1****6789"
    assert payslip_profile.safe_compliance_fields({"bsn": "123456789"}, "BE")["bsn"] == "123456789"   # NL only


def test_south_africa_pdf_matches_the_screen_and_nothing_overlaps(db, organization):
    """Bug 20 (2026-12-16), Zanele Ndlovu Jul 2026: the PDF wrote 32,500.00 (screen and run review: R 32 500,00), printed the
    SARS tax number in full (screen: 9*****7402), "SARS Tax Number" touched its value and the amount in words ran off the page."""
    import io

    import pdfplumber

    from app.modules.payroll import payslip_profile, service

    assert payslip_profile.safe_compliance_fields({"tax_number": "9007407402"}, "ZA")["tax_number"] == "9*****7402"
    assert payslip_profile.safe_compliance_fields({"tax_number": "9007407402"}, "NG")["tax_number"] == "9007407402"   # ZA only
    item, _run = _payslip_item(db, organization, "ZA", tds=Decimal("5359.75"), esi=Decimal("177.12"),
                               total_deductions=Decimal("5536.87"), net_pay=Decimal("26963.13"),
                               compliance_fields={"tax_number": "9007407402"})
    item.basic_salary = item.gross_pay = Decimal("32500.00")
    db.commit()
    pdf = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        page = doc.pages[0]
        text = page.extract_text() or ""
        words = page.extract_words()
        right_edge = page.width - 14 * 72 / 25.4 + 1
    assert "R 32 500,00" in text and "R 26 963,13" in text and "5 359,75" in text and "32,500.00" not in text
    assert "9*****7402" in text and "9007407402" not in text
    label_end = [w for w in words if w["text"] == "Number"][0]
    value = [w for w in words if w["text"] == "9*****7402"][0]
    assert value["x0"] - label_end["x1"] >= 2 * 72 / 25.4                 # a visible gap between label and value
    in_words = [w for w in words if w["text"] in ("Rand", "Cents", "Only", "Only.")]
    assert in_words and all(w["x1"] <= right_edge for w in in_words), in_words


# Florian Schmidt, Oct 2026 (QA Bug 21): Lohnsteuer 890,08; RV 511,50; KV 481,25; AV 71,50; PV 132,00; total 2 086,33.
_DE_SNAPSHOT = {"resolved": {"rv": {"employee": "511.50"}, "gkv": {"employee": "481.25"}, "alv": {"employee": "71.50"},
                             "pv": {"employee": "132.00"}}}
_DE_BRANCHES = ["Pension insurance (RV)", "Health insurance (KV)", "Unemployment insurance (AV)", "Long-term care insurance (PV)"]


def test_germany_deduction_names_are_the_same_on_pdf_screen_and_run_review(db, organization):
    """Bug 21 (2026-12-16): the PDF listed RV / KV / AV / PV, the screen "Pension Insurance" + "Social Insurance (Health /
    Unemployment / Care)" and the run review "Pension" + "Social Insurance". One set of lines now, and the Steuer-ID is masked."""
    import io

    import pdfplumber

    from app.modules.payroll import service

    # run review: the preview row's lines come from the same helper and cover the combined fields
    lines = service._de_social_insurance_lines(service._de_split_from_snapshot(_DE_SNAPSHOT, 511.50, 684.75))
    assert [label for _c, label, _a in lines] == _DE_BRANCHES and round(sum(a for _c, _l, a in lines), 2) == 1196.25
    assert service._de_split_from_snapshot(_DE_SNAPSHOT, 511.50, 600.00) is None          # does not add up: combined lines kept

    item, run = _payslip_item(db, organization, "DE", tds=Decimal("890.08"), pf=Decimal("511.50"), esi=Decimal("684.75"),
                              total_deductions=Decimal("2086.33"), net_pay=Decimal("3413.67"),
                              germany_calculation_snapshot=_DE_SNAPSHOT, compliance_fields={"steuer_id": "79653287101"})
    item.basic_salary = item.gross_pay = Decimal("5500.00")
    db.commit()
    data = service._serialize_payslip(item, run, country="DE")
    assert [l["label"] for l in data["snapshotDeductionLines"]] == _DE_BRANCHES                  # the on-screen payslip
    assert data["complianceFields"]["steuer_id"] == "7******7101"
    pdf = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        text = doc.pages[0].extract_text() or ""
    for label in ["Lohnsteuer"] + _DE_BRANCHES:
        assert label in text, label
    assert "Social Insurance (Health" not in text and "79653287101" not in text and "7******7101" in text

    # without the breakdown the combined lines have the same names on the PDF and the screen
    _earn, ded = service.payslip_line_items({"basicPay": 5500, "hra": 0, "specialAllowance": 0, "tds": 890.08, "pf": 511.50, "esi": 684.75}, "DE")
    assert ("Pension insurance (RV)", 511.50) in ded and ("Social Insurance (Health / Unemployment / Care)", 684.75) in ded
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "frontend" / "src"
    assert 'PF_LABELS = { DE: "Pension insurance (RV)" }' in (root / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")
    assert 'DE: "Social Insurance (Health / Unemployment / Care)"' in (root / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")


def test_japanese_pay_is_whole_yen_and_the_split_adds_up():
    """Bug 13 (2026-12-16): ¥9,040,000 CTC paid ¥753,333.33 (Basic 301,333.33 / Housing 150,666.67), which the screen showed
    as ¥753,333 and the PDF as ¥753,333.33. Japanese pay is whole yen; other countries keep two decimals."""
    from decimal import Decimal
    from types import SimpleNamespace

    from app.modules.payroll import service

    emp = SimpleNamespace(basic=3616000, hra=1808000, ctc=9040000)
    assert service._monthly_gross_for(None, None, emp, "JP", {}, []) == Decimal("753333")
    basic, hra, special, _items, allowances = service._split_period_salary(
        None, None, emp, "JP", Decimal("753333.33"), Decimal("12"), [])
    assert (basic, hra, special) == (Decimal("301333"), Decimal("150667"), Decimal("301333"))
    assert basic + hra + special + allowances == Decimal("753333")
    _b, _h, _s, items, total = service._split_period_salary(
        None, None, SimpleNamespace(basic=None, hra=None, ctc=9040000), "JP", Decimal("753333.33"), Decimal("12"),
        [{"key": "commute", "label": "Commuting Allowance", "pct": "3.33"}])
    assert items[0]["amount"] == Decimal("25086") and _b + total == Decimal("753333")
    assert service._monthly_gross_for(None, None, SimpleNamespace(ctc=40000), "UK", {}, []) == Decimal("3333.33")


def test_japanese_preview_rows_carry_the_named_deduction_lines():
    """Bug 13: the run review showed Withholding plus one "Other deductions" figure for Japan; the preview row now carries the same
    named lines as the payslip, and the response schema keeps them."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import PayrollRunPreviewEmployee

    jp_result = {"jp_health_employee": "36375", "jp_care_employee": "0", "jp_epi_employee": "59475",
                 "jp_child_support_employee": "862", "jp_ei_employee": "3767", "jp_resident_tax": "0"}
    lines = service._jp_deduction_lines({"jpCalculationSnapshot": jp_result})
    assert [(label, amount) for _c, label, amount in lines] == [
        ("Health Insurance", 36375.0), ("Employees' Pension Insurance", 59475.0), ("Child-Support Contribution", 862.0),
        ("Employment Insurance", 3767.0)]
    assert "deductionLines" in PayrollRunPreviewEmployee.model_fields
    row = PayrollRunPreviewEmployee(employeeId=1, employeeName="Daiki Mori", deductionLines=[{"code": c, "label": l, "amount": a} for c, l, a in lines])
    assert [ln["label"] for ln in row.model_dump()["deductionLines"]][0] == "Health Insurance"     # not stripped
    import inspect

    assert '"deductionLines": ([{"code": code, "label": label, "amount": amount}' in inspect.getsource(service)


def test_preview_names_the_deductions_kept_outside_the_generic_fields():
    """2026-12-28: Ireland / Switzerland / Italy / Mexico / Poland / Malaysia / Canada / Puerto Rico deductions showed as one
    "Other deductions" column in the run review; the preview now sends each as a named line, with the payslip's labels, and the
    lines add up to the country's employee total."""
    from app.modules.payroll import service
    import dataclasses

    from app.modules.payroll.engine.base import PayrollResult

    def calc(**fields):
        """A PayrollResult with every field at its default (None where it has none), then `fields`."""
        result = PayrollResult.__new__(PayrollResult)
        for f in dataclasses.fields(PayrollResult):
            if f.default is not dataclasses.MISSING:
                setattr(result, f.name, f.default)
            elif f.default_factory is not dataclasses.MISSING:
                setattr(result, f.name, f.default_factory())
            else:
                setattr(result, f.name, None)
        for k, v in fields.items():
            setattr(result, k, v)
        return result

    def named(c, country):
        return {label: amount for _code, label, amount in service._preview_named_deduction_lines(c, country)}

    ie = named(calc(ie_usc=Decimal("34.17"), ie_employee_prsi=Decimal("283.33"), ie_mff_employee=Decimal("0"), ie_lpt=Decimal("0")), "IE")
    assert ie == {"USC (Universal Social Charge)": 34.17, "PRSI (Employee)": 283.33}

    ch_result = {"ch_ahv_employee": "300.40", "ch_iv_employee": "79.80", "ch_eo_employee": "28.70", "ch_alv_employee": "94.50",
                 "ch_bvg_employee": "350.00", "ch_uvg_employee": "120.00", "ch_ktg_employee": "45.00", "ch_qst_total": "525.35",
                 "ch_fak_employee": "0", "ch_employee_total": "1543.75"}
    ch = named(calc(ch_result=ch_result), "CH")
    assert "AHV (Old-age insurance)" in ch and "QST (Withholding tax)" in ch and "FAK (Family compensation, employee)" not in ch
    assert round(sum(ch.values()), 2) == 1543.75

    it = named(calc(it_employee_contributions=Decimal("459.90"), it_irpef=Decimal("1100.00"), it_irpef_refund=Decimal("100.00"),
                    it_local_tax_withheld_amount=Decimal("40.10"), it_termination_surtax_withheld=Decimal("0"),
                    it_wedge_recovery_now=Decimal("0")), "IT")
    assert it == {"INPS (Employee)": 459.9, "IRPEF (Income tax)": 1000.0, "Regional / Municipal surtax": 40.1}

    mx = named(calc(mx_result={"imss_employee": "254.05", "infonavit_credit": "0"}), "MX")
    assert mx == {"IMSS (Employee)": 254.05}

    pl = named(calc(pl_result={"pl_zus_employee": {"EMERYTALNE": "780.80", "RENTOWE": "120.00"}, "pl_health": "620.00",
                               "pl_ppk_employee": {"BASIC": "160.00"}}), "PL")
    assert pl["ZUS Pension (emerytalne)"] == 780.8 and pl["Health contribution (zdrowotna)"] == 620.0 and pl["PPK (Employee)"] == 160.0

    my = named(calc(my_result={"my_epf": {"employee": "550.00"}, "my_socso": {"employee": "24.75"}, "my_eis": {"employee": "9.90"}}), "MY")
    assert my == {"EPF (Employee)": 550.0, "SOCSO (Employee)": 24.75, "EIS (Employee)": 9.9}

    assert named(calc(cpp2=Decimal("416.00")), "CA") == {"CPP2 (Second additional CPP)": 416.0}
    assert named(calc(state_disability_insurance=Decimal("27.00")), "PR") == {"SINOT (Disability insurance)": 27.0}
    assert named(calc(), "UK") == {}                      # nothing outside the generic fields: no extra lines
    import inspect

    assert "_preview_named_deduction_lines(calc, emp_country)" in inspect.getsource(service.preview_payroll_run)


def test_effective_rate_badge():
    from app.modules.payroll import service

    assert service._effective_rate_badge(Decimal("13880"), Decimal("68333.33")) == "20%"
    assert service._effective_rate_badge(Decimal("0"), Decimal("0")) == "—"
    assert service._effective_rate_badge(None, Decimal("1000")) == "0%"


def test_japanese_pdf_amounts_have_no_decimals():
    from app.modules.payroll import service

    assert service._get_currency_code("JP") in service._WHOLE_UNIT_CURRENCIES
    assert service._get_currency_code("UK") not in service._WHOLE_UNIT_CURRENCIES


def test_professional_tax_field_names_are_identical_on_pdf_and_screen():
    """Bug 14A (2026-12-16): Singapore's SHG fund rides the professional_tax field; the PDF said "SHG Contribution" while the
    on-screen payslip and the run review said India's "Professional Tax". One name list on each side, kept identical here."""
    import re
    from pathlib import Path

    from app.modules.payroll import service

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "jurisdictionLabels.js").read_text(encoding="utf-8")
    block = js.split("const PROFESSIONAL_TAX_LABELS = {", 1)[1].split("};", 1)[0]
    assert dict(re.findall(r'\b([A-Z]{2}):\s*"([^"]+)"', block)) == service._PROFESSIONAL_TAX_LABELS
    assert service._PROFESSIONAL_TAX_LABELS["SG"] == "SHG Contribution"
    _earnings, deductions = service.payslip_line_items(
        {"basicPay": 2200, "hra": 1100, "specialAllowance": 2200, "professionalTax": 19.5, "salary": 5500}, "SG")
    assert ("SHG Contribution", 19.5) in [(label, float(amount)) for label, amount in deductions]


def test_singapore_shg_is_named_by_fund_on_the_pdf_and_the_screen():
    """Bug 14B (2026-12-16): the payslip printed "SHG Contribution" without the fund; the frozen trace names it. Lines that do
    not add up to the stored SHG amount are never shown (the single line stays)."""
    from decimal import Decimal

    from app.modules.payroll import service
    from app.modules.payroll.schemas import PayslipItemResponse

    trace = {"shg": {"funds": {"MBMF": {"amount": "19.50", "basis": "BAND"}}, "total": "19.50"}}
    assert service.sg_shg_fund_lines(trace, Decimal("19.50")) == [("MBMF", Decimal("19.50"))]
    assert service.sg_shg_fund_lines(trace, Decimal("20.00")) == []                       # does not add up -> single line
    assert service.sg_shg_fund_lines({}, Decimal("19.50")) == [] and service.sg_shg_fund_lines(None, 0) == []
    two = {"shg": {"funds": {"SINDA": {"amount": "3.00"}, "MBMF": {"amount": "10.00"}}}}
    assert service.sg_shg_fund_lines(two, "13.00") == [("MBMF", Decimal("10.00")), ("SINDA", Decimal("3.00"))]

    data = {"basicPay": 2200, "hra": 1100, "specialAllowance": 2200, "professionalTax": 19.5, "salary": 5500,
            "sgpCalculationTrace": trace}
    _earnings, deductions = service.payslip_line_items(dict(data), "SG")
    assert ("SHG Contribution (MBMF)", 19.5) in [(label, float(amount)) for label, amount in deductions]
    assert "SHG Contribution" not in [label for label, _a in deductions]
    _e, coded = service.payslip_line_items_coded({**data, "sgpCalculationTrace": two, "professionalTax": 13.0}, "SG")
    assert [c for c, label, _a in coded if label.startswith("SHG")] == ["professional_tax_mbmf", "professional_tax_sinda"]
    _e, plain = service.payslip_line_items({**data, "sgpCalculationTrace": None}, "SG")
    assert ("SHG Contribution", 19.5) in [(label, float(amount)) for label, amount in plain]       # no trace -> unchanged
    assert "sgShgLines" in PayslipItemResponse.model_fields
