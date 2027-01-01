"""Byte-for-byte pins of the payslip PDF for the countries that are NOT Mexico
(Recibo de nómina v2.0, docs/mexico/MEXICO_RECIBO_REPORT.md): adding the
dedicated Mexican renderer must not change a single byte of the UK, US, DE,
HK, SG, IN or NL documents.

reportlab is put in invariant mode (fixed creation date and document id) so a
PDF is a pure function of its inputs; the payslip rows are SYNTHETIC and
inserted directly (no engine run), so the pins only cover the renderers. The
hashes were recorded from the code BEFORE the Mexican renderer was added."""

import hashlib
from datetime import date
from decimal import Decimal as D

import pytest

# Re-recorded 2026-11-13 when origin/main was merged into rugvedh: main's
# payslip_line_items refactor changed every country's PDF. The merged code renders
# exactly the bytes origin/main renders for these countries (checked side by side), so
# the Mexican Recibo dispatch still changes none of them. (First recorded at 6d081c9.)
# Re-recorded again with page compression off and reportlab's bundled Vera font, so
# the pin depends on neither the zlib build nor the host's installed fonts.
# Re-recorded 2026-12-03 when Payment Mode was switched from the hard-coded
# "Bank Transfer (NEFT)" (or "Bank Transfer" for HK) to each country's own rail
# (DE/NL -> SEPA, US -> ACH, HK -> FPS / Autopay, SG -> GIRO / FAST; IN and UK
# are unchanged).
# Re-recorded 2026-12-07 (Issue 3): the Employee ID cell prints the employee CODE (PIN-xx), not the database id.
# DE re-recorded 2026-12-11: German number format (6.000,00 €) and no invented HRA/Special split.
# IN, US, HK, SG re-recorded 2026-12-23: one money format per country (money_format.py): no space after a sign symbol ("₹20,000.00").
# NL re-recorded 2026-12-09: the wage-tax line reads "Loonheffing (wage tax)" instead of India's "TDS".
# Re-recorded 2026-12-10: the header company name falls back to the organization's registered name (was the literal "Company Name").
# DE / HK / NL / SG re-recorded 2027-01-01: the shared layout shows the organisation's logo (or initials badge) in the
# banner and "Issued by ... Powered by [Zoiko Payroll logo]" in the footer (payslip_branding).
PINNED = {
    # UK re-recorded 2027-01-01: its own layout (ZP-UK-PSL-001 wireframe, uk_payslip_pdf.py) with the organisation's logo.
    "UK": "d8836fd52502c09aec0ed787c45ed02fb6bce888a53c94821534b672296d2131",
    # US / DE / HK / SG / NL re-recorded for QA BUG-004 (5e06cb42, 385e5f30): country payslip profiles, earnings labels,
    # amount in words with the currency, "Bank Transfer". The pins passed at 1d7ff782 (just before BUG-004). UK and IN are
    # the golden-text countries and did not change.
    # US re-recorded 2027-01-01: its own layout (ZP-US-PSL-001 wireframe, us_payslip_pdf.py, US Letter) with the organisation's logo.
    "US": "d6f9f16fd70845e8b55fb9f4632858ffe2be83f259d31bb1a179275735a068af",
    "DE": "d961a9f1e58e13dbb29ca999ef4e4b15ce0419f7ff8ef94732c0ba0d6d0f4949",
    # HK / SG re-recorded 2026-12-03 (venu merge): Payment Mode names their rail
    # (FPS / Autopay, GIRO / FAST) instead of a plain "Bank Transfer".
    "HK": "25371908bb15c2a002925380bf3cf48669b5953e0b2672dd67e62430cb4587f1",
    "SG": "ff389aca12bc8dca8ce8a88ef550403e86a744fde475f93f6411e11d3c87157f",
    # IN re-recorded 2026-12-31: India has its own payslip layout (ZP-IN-PSL-001, india_payslip_pdf.py), in the Vera font like the others;
    # re-recorded again 2026-12-31 for the exact reference layout (initials badge, icons, rounded boxes, Powered-by logo); the footer logo
    # is a JPEG (embedded as it is), not a PNG re-compressed with the host zlib, so the bytes match on Windows and the Linux CI.
    "IN": "16fda2eeea9e1373bf55d5a2cb801aee4db78cc871271f9d3f3b492849560ad6",
    # NL re-recorded 2026-12-13 (QA bug 11): Dutch money style (€ 3.500,00, 3.000,00), same as the screen and run preview.
    "NL": "1907afd57d935a767969f484ae25d51e600089eea059102f24bd3fcec8b79e09",
}


def _render(db, organization, country, monkeypatch):
    from reportlab import rl_config

    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    monkeypatch.setattr(rl_config, "invariant", 1)
    # Uncompressed page streams: compressed bytes depend on the zlib build
    # (stock zlib on the Linux CI/production image, zlib-ng in Windows CPython
    # 3.14), so a compressed pin can only ever match one platform.
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    # The renderer embeds the first Unicode TTF installed on the host (Arial on
    # Windows, DejaVu/Liberation on Linux), so pin the font to the Vera TTFs that
    # ship inside reportlab itself: the bytes are then the same on every machine.
    import os

    import reportlab

    fonts = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    monkeypatch.setattr(service, "unicode_font_candidates",
                        lambda: [(os.path.join(fonts, "Vera.ttf"), os.path.join(fonts, "VeraBd.ttf"))])
    # reportlab binds a TTF font name only once per process (first registration
    # wins), so a payslip rendered earlier by another test would keep the host
    # font under these names. Unbind them for this test; monkeypatch restores them.
    from reportlab.pdfbase import pdfmetrics

    # The India layout takes its font from pdf_fonts (own names, found once per process): the same Vera font there.
    from app.modules.payroll import pdf_fonts

    monkeypatch.setattr(pdf_fonts, "_candidates",
                        lambda: [(os.path.join(fonts, "Vera.ttf"), os.path.join(fonts, "VeraBd.ttf"))])
    monkeypatch.setattr(pdf_fonts, "_searched", False)
    monkeypatch.setattr(pdf_fonts, "_registered", None)
    names = ("RupeeFont", "RupeeFont-Bold", pdf_fonts.REGULAR, pdf_fonts.BOLD)
    had = {name for name in names if name in pdfmetrics._fonts}
    for name in names:
        monkeypatch.delitem(pdfmetrics._fonts, name, raising=False)
    emp = PayrollEmployee(organization_id=organization.id, name="Pin Employee", employee_code=f"PIN-{country}",
                          email=f"pin-{country.lower()}@example.com", country_code=country)
    db.add(emp)
    db.flush()
    run = PayrollRun(organization_id=organization.id, period_label="Oct 1-31, 2026", period_start=date(2026, 10, 1),
                     period_end=date(2026, 10, 31), pay_date=date(2026, 10, 31), status="Approved")
    db.add(run)
    db.flush()
    item = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id,
                       employee_name="Pin Employee", country_code=country, status="Pending",
                       basic_salary=D("3000.00"), hra=D("0"), special_allowance=D("500.00"), overtime=D("0"),
                       gross_pay=D("3500.00"), tds=D("400.00"), total_deductions=D("400.00"), net_pay=D("3100.00"))
    db.add(item)
    db.commit()
    try:
        return service.generate_payslip_pdf_bytes(db, item.id, organization.id)
    finally:
        # A name that did not exist before must not keep the Vera binding after
        # this test: Vera has no rupee sign, so a later payslip in the same
        # worker would print "( )" for "(₹)". monkeypatch restores only the
        # names it removed above.
        for name in names:
            if name not in had:
                pdfmetrics._fonts.pop(name, None)


@pytest.mark.parametrize("country", sorted(PINNED))
def test_payslip_pdf_bytes_are_pinned(db, organization, country, monkeypatch):
    pdf = _render(db, organization, country, monkeypatch)
    assert pdf.startswith(b"%PDF")
    digest = hashlib.sha256(pdf).hexdigest()
    assert digest == PINNED[country], f"{country} payslip PDF bytes changed (now {digest}): re-pin only after checking the change"
