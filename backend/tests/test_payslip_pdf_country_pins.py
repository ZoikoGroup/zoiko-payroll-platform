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
# NL re-recorded 2026-12-09: the wage-tax line reads "Loonheffing (wage tax)" instead of India's "TDS".
PINNED = {
    "UK": "af393c5fe73c0e2834f81f0215de2fbd37dfa231c4f3f7dff66776f8b64afd10",
    # US / DE / HK / SG / NL re-recorded for QA BUG-004 (5e06cb42, 385e5f30): country payslip profiles, earnings labels,
    # amount in words with the currency, "Bank Transfer". The pins passed at 1d7ff782 (just before BUG-004). UK and IN are
    # the golden-text countries and did not change.
    "US": "ec0e27e1011d7d0c81a6af23a0b788cea23433516afe1fc1da85945ba4751d9f",
    "DE": "6c6fa93f72a6f762a894b8b5042c7f4b3ecfb6e2cb3bab6f82a99425bddf9b9e",
    # HK / SG re-recorded 2026-12-03 (venu merge): Payment Mode names their rail
    # (FPS / Autopay, GIRO / FAST) instead of a plain "Bank Transfer".
    "HK": "5b090369f7ec5cd656f865f9dc996d5e5bdd3a573052bf17805b1f19a0350012",
    "SG": "aa1808f1ada029f0830dd303c1f556541d364993819999090ac644cba35983b0",
    "IN": "35210f54fdb49e139871b3b71ba3b9dd9e83d4cdd67c474f86f5828b757a7bf1",
    "NL": "b03d45988b27299f242325f151be8d66bde07932b29eccfcb3f79227f65ddfb5",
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

    for name in ("RupeeFont", "RupeeFont-Bold"):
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
    return service.generate_payslip_pdf_bytes(db, item.id, organization.id)


@pytest.mark.parametrize("country", sorted(PINNED))
def test_payslip_pdf_bytes_are_pinned(db, organization, country, monkeypatch):
    pdf = _render(db, organization, country, monkeypatch)
    assert pdf.startswith(b"%PDF")
    assert hashlib.sha256(pdf).hexdigest() == PINNED[country], f"{country} payslip PDF bytes changed"
