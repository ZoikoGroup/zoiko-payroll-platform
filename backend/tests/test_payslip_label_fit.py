"""A long deduction label (Germany's combined social-insurance line on payslips without a stored breakdown) shrinks to fit beside its
amount instead of running into the figure; short labels keep the normal size."""


def test_long_labels_shrink_to_fit_and_short_ones_do_not():
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from app.modules.payroll.service import _fit_label_font_size

    half_w = 88 * mm                                    # the payslip tables' column width on A4
    long_label = "Social Insurance (Health / Unemployment / Care)"
    size = _fit_label_font_size("Helvetica", long_label, "592.50", half_w)
    assert 6.5 <= size < 10
    assert stringWidth(long_label, "Helvetica", size) + stringWidth("592.50", "Helvetica", size) <= half_w - 6 * mm - 2 * mm
    assert _fit_label_font_size("Helvetica", "Lohnsteuer", "765.50", half_w) == 10.0
    assert stringWidth(long_label, "Helvetica", 10) + stringWidth("592.50", "Helvetica", 10) > half_w - 6 * mm   # it did not fit at 10pt
