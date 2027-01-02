"""India's payslip PDF must not change unnoticed (QA BUG-004 guard; India layout ZP-IN-PSL-001 since 2026-12-31).

The golden text is the extracted text of the PDF the shared renderer produced for a one-employee
India run BEFORE the per-country payslip profiles were introduced. Any change to the India payslip
(labels, rows, amount in words, payment mode, layout order) fails here."""
from pathlib import Path

GOLDEN = Path(__file__).parent / "fixtures" / "payslip_golden" / "in_generic_pdf.txt"


def test_india_generic_payslip_pdf_text_is_unchanged(db, organization, monkeypatch):
    from tests.payslip_pdf_harness import render_payslip

    _item, _pdf, text = render_payslip(db, organization, monkeypatch, "IN")
    # The generated time and the issue date (the payslip's own date) change with the day the test runs.
    import re
    text = re.sub(r"Generated .+? UTC", "Generated <time>", text)
    text = re.sub(r"(ISSUED\n)[^\n]+", r"\1<issue date>", text)
    import os
    if os.environ.get("WRITE_PAYSLIP_GOLDEN") == "1":       # re-pin deliberately, after reviewing the diff
        GOLDEN.write_bytes(text.encode("utf-8"))
    # Compared without line breaks: where a cell wraps depends on the host's font (Arial on Windows, the wider DejaVu on
    # the Linux CI and production image).
    assert text.split() == GOLDEN.read_text(encoding="utf-8").split()


# ── India payslip layout (ZP-IN-PSL-001, 2026-12-31) ──────────────────────────────────────────────────────────────────
def _spec_data(**over):
    data = {"id": 1, "employee": "Aarav Mehta", "employeeCode": "ZI-0002", "designation": "AI Engineer", "department": "Engineering",
            "dateOfJoining": "2026-02-23", "uan": "100123456789", "pan": "ABCDE1234F", "bankName": "HDFC", "bankAccount": "50100012346158",
            "complianceFields": {"guardian_name": "Rajesh Mehta", "guardian_relationship": "Father"},
            "basicPay": 25000, "hra": 5000, "specialAllowance": 0, "allowanceItems": [], "overtime": 0, "additionalCompensation": 0,
            "salary": 30000, "pf": 3000, "professionalTax": 200, "tds": 0, "esi": 0, "totalDeductions": 3200, "netPay": 26800,
            "employerPf": 3000, "employerEps": 2083, "employerPfResidual": 917,
            "totalWorkingDays": 30, "payableDays": 30, "unpaidLeaveDays": 0, "payDate": "2026-11-30", "payslipNumber": "PS-1"}
    data.update(over)
    return data


def _render(data, **kw):
    from datetime import date

    from app.modules.payroll import india_payslip_pdf as m
    from app.modules.payroll.service import payslip_line_items_coded
    args = dict(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), company_name="Zoiko Industries Ltd",
                company_address="Bengaluru, Karnataka", state="Karnataka", logo_ref=None, paid=True, joining=None,
                line_items_coded=payslip_line_items_coded)
    args.update(kw)
    pdf = m.render(data, **args)
    import io

    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    return reader, "\n".join(page.extract_text() for page in reader.pages)


def test_india_pdf_spec_example_zones_and_net():
    """Section 7.2: Basic 25,000 + HRA 5,000; PF 3,000 + Karnataka PT 200 -> net 26,800, with every zone A-I."""
    reader, text = _render(_spec_data())
    assert len(reader.pages) == 1
    # Compared without line breaks: where a cell wraps depends on the font (Arial on Windows, the wider DejaVu on the CI and server).
    text = " ".join(text.split())
    for expected in ("MONTHLY PAYSLIP", "INDIA · NOVEMBER 2026", "PAY PERIOD", "01–30 Nov 2026", "ISSUED", "PAID", "30 Nov 2026",
                     "EMPLOYEE DETAILS", "Father's name", "Rajesh Mehta", "Joined", "23 Feb 2026", "UAN", "100123456789",
                     "Work location", "Karnataka", "Payment method", "CALENDAR DAYS", "PAID DAYS", "LOP DAYS", "OVERTIME",
                     "₹30,000.00", "₹3,200.00", "₹26,800.00", "In words: Rupees Twenty-Six Thousand Eight Hundred Only",
                     "Basic pay", "House rent allowance", "Special allowance", "Dearness allowance", "Overtime pay",
                     "GROSS EARNINGS", "Provident fund (EPF)", "Professional tax — Karnataka", "Income tax (TDS)",
                     "Employee State Insurance", "Other deductions", "TOTAL DEDUCTIONS",
                     "EMPLOYER CONTRIBUTIONS — NOT DEDUCTED FROM NET PAY", "Employer Pension (EPS)", "₹2,083.00",
                     "Employer costs are not employee earnings.",
                     "Issued by Zoiko Industries Ltd · Detailed statutory wage-slip data available in secure employee record "
                     "· Powered by", "Payslip PS-1 · Page 1", "Ending 6158"):
        assert expected in text, expected
    assert "does not require a signature" not in text
    assert "50100012346158" not in text                                # the account number is masked
    for removed in ("PAN", "ABCDE1234F", "HDFC", "pay is for the days worked", "SAMPLE"):   # not in the reference layout
        assert removed not in text, removed


def test_india_pdf_statutory_lines_show_at_zero_and_no_guardian_row_when_blank():
    _reader, text = _render(_spec_data(complianceFields={}, uan=""))
    text = " ".join(text.split())
    for line in ("Overtime pay", "Dearness allowance", "Income tax (TDS)", "Employee State Insurance", "Other deductions"):
        assert line in text
    assert text.count("₹0.00") >= 6
    assert "'s name" not in text and "Parent / spouse" in text and text.count("Not provided") == 2   # guardian + UAN


def test_india_pdf_refuses_when_lines_do_not_add_up():
    import pytest

    from app.modules.payroll.india_payslip_pdf import IndiaPayslipMismatch
    with pytest.raises(IndiaPayslipMismatch, match="but the net pay is ₹27,000.00") as exc:
        _render(_spec_data(netPay=27000))
    assert "Recalculate the payroll run" in str(exc.value) and "Salary Structure" not in str(exc.value)
    with pytest.raises(IndiaPayslipMismatch, match="deductions on this payslip add up to ₹3,200.00, but its total "
                                                   "deductions are ₹3,000.00"):      # lines above the stored total
        _render(_spec_data(totalDeductions=3000, netPay=27000))
    # Below the stored total: the agreed rule (QA F4) names the difference "Other deductions", never leaves it out.
    _reader, text = _render(_spec_data(totalDeductions=3500, netPay=26500))
    assert "Other deductions" in text and "₹300.00" in text


def test_india_pdf_joiner_long_payslip_continues_on_more_pages():
    items = [{"key": f"a{i}", "label": f"Project allowance {i} with a long descriptive name", "amount": 10} for i in range(200)]
    reader, text = _render(_spec_data(allowanceItems=items, basicPay=10000, hra=2000, salary=14000, pf=1200, professionalTax=0,
                                      totalDeductions=1200, netPay=12800, dateOfJoining="2026-11-17", totalWorkingDays=14, payableDays=14),
                           joining={"joiningDate": "2026-11-17"}, paid=False)
    assert len(reader.pages) > 1
    assert "Project allowance 199" in text and "₹12,800.00" in text
    assert "WORKING DAYS" in text and "CALENDAR DAYS" not in text and "Pending" in text
    assert "pay is for the days worked" not in text                       # the joiner note line is gone
    table_pages = [page.extract_text() for page in reader.pages if "Project allowance" in page.extract_text()]
    assert len(table_pages) > 1 and all("EMPLOYEE DEDUCTIONS" in page for page in table_pages)   # header on every page


def test_india_amount_in_words_and_guardian_label():
    from app.modules.payroll.india_payslip_pdf import amount_in_words, guardian_row
    assert amount_in_words(0) == "Rupees Zero Only"
    assert amount_in_words("1.01") == "Rupees One and Paise One Only"
    assert amount_in_words("123456.78") == "Rupees One Lakh Twenty-Three Thousand Four Hundred Fifty-Six and Paise Seventy-Eight Only"
    assert amount_in_words(-5) == "Minus Rupees Five Only"
    assert guardian_row({"guardian_name": "Priya", "guardian_relationship": "Spouse"}) == ("Spouse's name", "Priya")
    assert guardian_row({"guardian_name": "Priya"}) is None


def test_india_work_location_falls_back_to_the_organisation_registered_state(db, organization, monkeypatch):
    """No work state on the employee: the PDF names the organisation's registered state (the Professional Tax rule)."""
    from app.modules.payroll.models import CompanyComplianceDetails
    from tests.payslip_pdf_harness import render_payslip

    from app.modules.payroll import service
    from tests.payslip_pdf_harness import _pdf_text

    item, _pdf, _text = render_payslip(db, organization, monkeypatch, "IN")
    company = db.query(CompanyComplianceDetails).filter(CompanyComplianceDetails.organization_id == organization.id).one()
    company.jurisdiction_state = "Karnataka"
    db.commit()
    text = _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, organization.id))
    assert "Work location" in text and "Professional tax — Karnataka" in text


def test_india_pdf_refusal_says_basic_hra_special_are_not_set_and_to_fix_them_on_the_employee():
    """Option A: a payslip with a gross but no Basic / HRA / Special Allowance is refused with a message that names the
    employee, the missing lines and the amounts, and says to set Basic / HRA on the employee (Employees module), never
    Payroll Policy; `short` is the one line for a ZIP's NOT_INCLUDED.txt."""
    import pytest

    from app.modules.payroll.india_payslip_pdf import IndiaPayslipMismatch
    with pytest.raises(IndiaPayslipMismatch) as exc:
        _render(_spec_data(basicPay=0, hra=0, specialAllowance=0, salary=80000, pf=0, professionalTax=200,
                           totalDeductions=200, netPay=79800))
    message = str(exc.value)
    assert message.startswith("Basic, HRA and Special Allowance are not set for Aarav Mehta: they are all ₹0.00, "
                              "but the gross salary is ₹80,000.00.")
    assert ("Open Employees → Aarav Mehta → Edit → Salary structure. Enter the annual Basic and HRA (Special Allowance is "
            "the rest of the CTC) and save. Then recalculate the payroll run.") in message
    assert "correct the payslip instead" in message and "Payroll Policy" not in message
    assert exc.value.short == "Basic, HRA and Special Allowance not set (all ₹0.00); gross is ₹80,000.00"
    with pytest.raises(IndiaPayslipMismatch, match=r"add up to ₹30,000.00, but the gross salary is ₹31,000.00\. Open Employees → Aarav Mehta → Edit"):
        _render(_spec_data(salary=31000, netPay=27800))


def test_india_pdf_draws_an_uploaded_logo_in_any_format_and_never_fails_on_a_bad_one(tmp_path):
    """Production 2026-12-31: every payslip of an organisation WITH a logo failed (an ImageReader was handed to platypus
    Image). PNG / JPEG / WEBP logos are drawn; a missing or damaged upload falls back to the company name."""
    from PIL import Image as PILImage

    img = PILImage.new("RGBA", (400, 120), (30, 60, 140, 255))
    paths = {}
    for fmt, ext in (("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")):
        paths[ext] = tmp_path / f"logo.{ext}"
        (img.convert("RGB") if fmt == "JPEG" else img).save(paths[ext], format=fmt)
    for ext, path in paths.items():
        reader, text = _render(_spec_data(), logo_ref=str(path))
        images = reader.pages[0]["/Resources"].get("/XObject") or {}
        assert len(images) == 2, ext                      # the organisation's logo + the Powered-by logo in the footer
        assert "Zoiko Industries Ltd" in text and "₹26,800.00" in text and "\nZI\n" not in f"\n{text}\n"
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    for ref in (str(broken), str(tmp_path / "missing.png"), str(tmp_path / "logo.svg"), None):
        reader, text = _render(_spec_data(), logo_ref=ref)
        images = reader.pages[0]["/Resources"].get("/XObject") or {}
        assert len(images) == 1, ref                      # only the footer logo: the initials badge is drawn instead
        assert text.splitlines()[0:2] == ["ZI", "Zoiko Industries Ltd"] or "ZI" in text.split(), ref
        assert "₹26,800.00" in text


def test_india_pdf_without_a_logo_shows_initials_and_the_name_on_one_line():
    """No logo uploaded: a navy badge with the company's initials and the name on one line (shrunk, then cut with "…")."""
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from app.modules.payroll import pdf_fonts
    from app.modules.payroll.india_payslip_pdf import fit_line, initials
    assert initials("Tester-India 2") == "TI" and initials("Zoiko Industries Ltd") == "ZI"
    assert initials("2 Brothers Traders") == "BT" and initials("123") == "1" and initials("") == "?"
    fonts = pdf_fonts.unicode_font()
    bold = fonts[1] if fonts else "Helvetica-Bold"
    long_name = "Southern Horizon Technologies and Infrastructure Services Private Limited"
    text, size = fit_line(long_name, bold, 60 * mm, 14, 8.5)
    assert size == 8.5 and text.endswith("…") and stringWidth(text, bold, size) <= 60 * mm
    assert fit_line("Tester-India 2", bold, 60 * mm, 14, 8.5) == ("Tester-India 2", 14)
    _reader, text = _render(_spec_data(), company_name=long_name, company_address="")
    flat = " ".join(text.split())
    assert "Registered address to be confirmed" in flat and long_name in flat      # full name in the employer block


def test_india_payslip_download_works_for_an_organisation_with_a_logo(db, organization, monkeypatch, tmp_path):
    """The real download path (generate_payslip_pdf_bytes) with Organization.logo_path set, as in production."""
    from PIL import Image as PILImage

    from app.modules.payroll import service
    from tests.payslip_pdf_harness import _pdf_text, render_payslip

    item, _pdf, _text = render_payslip(db, organization, monkeypatch, "IN")
    logo = tmp_path / "org_logo.png"
    PILImage.new("RGB", (300, 90), (200, 80, 20)).save(logo)
    organization.logo_path = str(logo)
    db.commit()
    pdf = service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    assert pdf[:5] == b"%PDF-" and "MONTHLY PAYSLIP" in _pdf_text(pdf)


def test_every_payslip_reads_only_its_own_organisations_logo(db, organization):
    """Shared identity (payslip_branding, 2027-01-01): the logo comes from the payslip's own organisation, so one customer's
    logo can never be drawn on another customer's payslip; no organisation / no logo -> None (the initials badge)."""
    from app.modules.organizations.models import Organization
    from app.modules.payroll import india_payslip_pdf, payslip_branding

    other = Organization(organization_name="Other Org", organization_code="OTHERORG", logo_path="logos/other.png")
    db.add(other)
    organization.logo_path = "logos/mine.png"
    db.commit()
    assert payslip_branding.organisation_logo_ref(db, organization.id) == "logos/mine.png"
    assert payslip_branding.organisation_logo_ref(db, other.id) == "logos/other.png"
    organization.logo_path = None
    db.commit()
    assert payslip_branding.organisation_logo_ref(db, organization.id) is None, "never falls back to another organisation's logo"
    assert payslip_branding.organisation_logo_ref(db, None) is None
    # India uses the shared helpers (one rule for every country).
    assert india_payslip_pdf.initials is payslip_branding.initials and india_payslip_pdf.fit_line is payslip_branding.fit_line
    assert india_payslip_pdf._logo_image is payslip_branding.logo_image
