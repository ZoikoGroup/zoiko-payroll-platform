"""UAE payslip PDF. The generic layout printed only "Total Deductions" for an employee with no deduction lines and gave no base / rate
for the pension line an Emirati or GCC national does have. This renderer lists exactly the employee deduction lines the AE engine
calculated (the pension employee share with its base and rate, any unpaid-leave line), keeps the EMPLOYER contributions in their own
section (never mixed into the employee deductions), and prints "No deductions" when there are none.

Nothing is computed here: every figure comes from the payslip's frozen `ae_calculation_snapshot` (written by engine/countries/uae.py)
and the serialized payslip. The rate printed on the pension line is the engine's own rate (snapshot pension.rates.employee). Lines that
do not add up to the stored total deductions to the cent -> `ae_payslip_view` returns None and the caller keeps the generic layout.
"""
from __future__ import annotations

import io
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

_TWO = Decimal("0.01")


def _d(value) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal("0")
    except Exception:
        return Decimal("0")


def _q(value) -> Decimal:
    return _d(value).quantize(_TWO, rounding=ROUND_HALF_UP)


def fmt_aed(value) -> str:
    return f"AED {_q(value):,.2f}"


def fmt_pct(fraction) -> str:
    """The engine stores rates as fractions (0.11 -> '11.00%')."""
    v = (_d(fraction) * 100)
    shown = v.quantize(_TWO) if v == v.quantize(_TWO) else v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return f"{shown:f}%"


_NATIONALITY = {"EXPATRIATE": "Expatriate", "UAE_NATIONAL": "UAE national", "GCC_NATIONAL": "GCC national"}


def ae_payslip_view(data: dict, snapshot: Optional[dict], earnings, deductions, *, total_deductions, net_pay,
                    company_name: str = "", company_address: str = "", period_label: str = "", pay_date=None) -> Optional[dict]:
    """The UAE payslip as plain data, or None when the lines cannot be shown faithfully.

    earnings / deductions: payslip_line_items_coded output [(code, label, amount)]."""
    snap = snapshot or {}
    if not snap:
        return None
    pension = snap.get("pension") or {}
    rates = pension.get("rates") or {}
    pension_amount = _q(pension.get("employee"))
    salary_used = _q(pension.get("salary_used"))

    lines = []
    for code, label, amount in deductions or []:
        amt = _q(amount)
        if amt == 0:
            continue
        line = {"code": code, "label": label, "base": None, "rate": None, "amount": amt}
        if code == "employee_pension" and pension_amount and abs(amt - pension_amount) <= Decimal("0.005"):
            scheme = str(pension.get("scheme") or "")
            line.update(label=f"Pension - employee share ({scheme.replace('_', ' ')})" if scheme else label,
                        base=salary_used, rate=rates.get("employee"))
        lines.append(line)
    total = _q(total_deductions)
    if abs(sum((l["amount"] for l in lines), Decimal("0")) - total) > Decimal("0.005"):
        return None
    net = _q(net_pay)
    gross_lines = [(label, _q(amount)) for _code, label, amount in earnings or [] if _q(amount) != 0]
    gross = _q(data.get("salary"))
    if abs((gross - total) - net) > Decimal("0.005"):
        return None

    employer = []
    gross_share = _q(pension.get("employer_gross"))
    if gross_share:
        employer.append({"label": "Pension - employer share", "base": salary_used, "rate": rates.get("employer"), "amount": gross_share})
    support = _q(pension.get("government_support"))
    if support:
        employer.append({"label": "Government pension support", "base": salary_used, "rate": rates.get("support"), "amount": -support})
    eos = _q((snap.get("end_of_service") or {}).get("employer_amount"))
    if eos:
        employer.append({"label": "End-of-service accrual (employer cost)", "base": None, "rate": None, "amount": eos})
    inputs = snap.get("inputs") or {}
    return {
        "company": {"name": company_name, "address": company_address},
        "period": {"label": period_label, "pay_date": pay_date or data.get("payDate")},
        "employee": {"name": data.get("employee"), "code": data.get("employeeCode"), "department": data.get("department"),
                     "designation": data.get("designation"), "date_of_joining": data.get("dateOfJoining"),
                     "nationality": _NATIONALITY.get(str(inputs.get("nationality_category") or "").upper())},
        "earnings": gross_lines, "gross": gross,
        "deductions": lines, "total_deductions": total, "net_pay": net,
        "employer": employer,
    }


def render_ae_payslip(view: dict, logo_ref=None) -> bytes:
    """The UAE payslip PDF. The masthead shows the organisation's own logo (or its initials badge) beside its name and address,
    and the footer reads "Issued by <organisation> · Powered by [Zoiko Payroll logo]" (payslip_branding, 2027-01-01)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    navy = colors.HexColor("#1e3a8a")
    grey = colors.HexColor("#6B7280")
    line = colors.HexColor("#D1D5DB")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=8.8, leading=11.5)
    bold = ParagraphStyle("bb", parent=base, fontName="Helvetica-Bold")
    small = ParagraphStyle("s", parent=base, fontSize=7.6, textColor=grey, leading=9.6)
    h = ParagraphStyle("h", parent=base, fontName="Helvetica-Bold", fontSize=10.5, leading=13, spaceBefore=6, spaceAfter=3)
    right = ParagraphStyle("r", parent=base, alignment=2)
    right_b = ParagraphStyle("rb", parent=right, fontName="Helvetica-Bold")
    white_b = ParagraphStyle("wb", parent=bold, textColor=colors.white)
    white_r = ParagraphStyle("wr", parent=right_b, textColor=colors.white)

    def P(text, style=base):
        return Paragraph(escape(str(text if text is not None else "")), style)

    co, per, emp = view["company"], view["period"], view["employee"]
    story = []
    from app.modules.payroll.payslip_branding import badge_class, draw_powered_by, fit_line, initials, logo_image
    logo = logo_image(logo_ref, 44 * mm, 14 * mm)
    if logo is not None:
        mark = Table([[logo]], colWidths=[logo.drawWidth + 3 * mm])
        mark.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.white), ("ROUNDEDCORNERS", [1.5 * mm] * 4),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 1.5 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 1.5 * mm),
                                  ("TOPPADDING", (0, 0), (-1, -1), 1.5 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5 * mm)]))
        mark_w = logo.drawWidth + 3 * mm
    else:
        mark, mark_w = badge_class()(initials(co.get("name")), 12 * mm, "Helvetica-Bold", colors.white), 12 * mm
        mark.text_fill = navy
    text_cell = [P(co.get("name") or "", ParagraphStyle("hn", parent=white_b, fontSize=14, leading=17)),
                 P(co.get("address") or "", ParagraphStyle("ha", parent=base, textColor=colors.white))]
    head = Table([[mark, text_cell]], colWidths=[mark_w + 4 * mm, 182 * mm - mark_w - 4 * mm])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story += [head, Spacer(1, 4), P(f"PAYSLIP  -  {per.get('label') or ''}", h),
              P(f"Pay date: {str(per.get('pay_date') or '')[:10]}", base), Spacer(1, 4)]

    cells = [("Employee", emp.get("name")), ("Employee ID", emp.get("code")), ("Designation", emp.get("designation")),
             ("Department", emp.get("department")), ("Date of joining", emp.get("date_of_joining")), ("Nationality", emp.get("nationality"))]
    cells = [(a, b) for a, b in cells if b not in (None, "", "-")]
    rows = []
    for i in range(0, len(cells), 2):
        pair = cells[i:i + 2] + [("", "")] * (2 - len(cells[i:i + 2]))
        rows.append([P(pair[0][0], bold), P(pair[0][1]), P(pair[1][0], bold) if pair[1][0] else "", P(pair[1][1]) if pair[1][0] else ""])
    t = Table(rows, colWidths=[28 * mm, 63 * mm, 28 * mm, 63 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line)]))
    story += [t]

    def grid(head_cells, body, total_row=None, widths=None):
        rows_ = [[P(x, white_b if i == 0 else white_r) for i, x in enumerate(head_cells)]] + body + ([total_row] if total_row else [])
        tb = Table(rows_, colWidths=widths, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.3, line)]
        if total_row:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F3F4F6")))
        tb.setStyle(TableStyle(style))
        return tb

    story += [P("Earnings", h),
              grid(["Description", "Amount"], [[P(l), P(fmt_aed(a), right)] for l, a in view["earnings"]],
                   [P("Gross pay", bold), P(fmt_aed(view["gross"]), right_b)], [140 * mm, 42 * mm])]

    story += [P("Deductions", h)]
    if view["deductions"]:
        body = [[P(l["label"]), P(fmt_aed(l["base"]) if l["base"] is not None else "", right),
                 P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_aed(l["amount"]), right)] for l in view["deductions"]]
        story += [grid(["Description", "Base", "Rate", "Amount"], body,
                       [P("Total deductions", bold), "", "", P(fmt_aed(view["total_deductions"]), right_b)], [70 * mm, 40 * mm, 24 * mm, 48 * mm])]
    else:
        story += [P("No deductions", base)]

    nt = Table([[P("NET PAY", bold), P(fmt_aed(view["net_pay"]), right_b)]], colWidths=[140 * mm, 42 * mm])
    nt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5"))]))
    story += [Spacer(1, 4), nt]

    if view["employer"]:
        body = [[P(l["label"]), P(fmt_aed(l["base"]) if l["base"] is not None else "", right),
                 P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_aed(l["amount"]), right)] for l in view["employer"]]
        story += [P("Employer contributions (not deducted from your pay)", h),
                  grid(["Description", "Base", "Rate", "Amount"], body, None, [70 * mm, 40 * mm, 24 * mm, 48 * mm])]
    story += [Spacer(1, 6), P("Computer-generated payslip.", small)]
    issuer, _ = fit_line(co.get("name") or "the employer", "Helvetica", 70 * mm, 7, 7)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(line)
        canvas.setLineWidth(0.4)
        canvas.line(14 * mm, 13 * mm, A4[0] - 14 * mm, 13 * mm)
        canvas.setFillColor(grey)
        draw_powered_by(canvas, f"Issued by {issuer} · Powered by", y=8.5 * mm, page_width=A4[0], max_width=182 * mm,
                        font="Helvetica")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=17 * mm,
                      title="Payslip", author=co.get("name") or "Employer").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
