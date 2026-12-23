"""India's generic payslip PDF must not change (QA BUG-004 guard).

The golden text is the extracted text of the PDF the shared renderer produced for a one-employee
India run BEFORE the per-country payslip profiles were introduced. Any change to the India payslip
(labels, rows, amount in words, payment mode, layout order) fails here."""
from pathlib import Path

GOLDEN = Path(__file__).parent / "fixtures" / "payslip_golden" / "in_generic_pdf.txt"


def test_india_generic_payslip_pdf_text_is_unchanged(db, organization, monkeypatch):
    from tests.payslip_pdf_harness import render_payslip

    _item, _pdf, text = render_payslip(db, organization, monkeypatch, "IN")
    import os
    if os.environ.get("WRITE_PAYSLIP_GOLDEN") == "1":       # re-pin deliberately, after reviewing the diff
        GOLDEN.write_bytes(text.encode("utf-8"))
    assert text == GOLDEN.read_text(encoding="utf-8")
