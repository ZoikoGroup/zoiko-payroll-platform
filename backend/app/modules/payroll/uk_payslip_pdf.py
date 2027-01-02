"""United Kingdom payslip PDF (ZP-UK-PSL-001, 2027-01-01): the itemised pay statement (Employment Rights Act 1996 s.8),
drawn exactly as the reference wireframe (page 3), A4 portrait.

A  masthead: the organisation's uploaded logo, or the initials badge + company name (payslip_branding, the same rule for
   every country); "MONTHLY PAYSLIP" over "UK / TAX YEAR 2026-27"; a "DRAFT" pill while the run is not approved; a cyan rule
B  two cards: LEGAL EMPLOYER (name, registered address, employer PAYE reference) | EMPLOYEE (name, employee ID and the
   masked NI number, department)
C  strip: PAY PERIOD, PAY DATE, TAX PERIOD ("MONTH 09")
D  strip: TAX CODE, NI CATEGORY, REGIME (S -> SCOTLAND, C -> WALES, else ENGLAND), PENSION ("—": the pension method is
   not recorded)
E  01 EARNINGS (Fixed monthly salary, named allowances, Variable-time earnings, Bonus / additional pay, GROSS PAY bar) |
   02 DEDUCTIONS (PAYE income tax, Employee Class 1 NI, Pension always; loans, unpaid leave and any others when not zero;
   TOTAL DEDUCTIONS bar)
F  net band: NET PAY THIS PERIOD and TAX YEAR TO DATE NET; the equation strip GROSS PAY − DEDUCTIONS = NET PAY
G  03 CUMULATIVE / TAX BASIS (year to date) | 04 EMPLOYER PAID / PAYMENT (employer pension and Class 1 NI, not deducted;
   "BACS to account ****1234")
H  conditional fields: what applies this period (tax basis, loans, unpaid leave, overtime), else "None this period"
I  footer on every page: "Issued by <employer> · Powered by [Zoiko Payroll logo]", payslip reference, page N of M

The layout only reads the stored payslip and uk_payslip_details (the same figures as the screen); nothing is calculated
here. The lines must add up to the stored gross, total deductions and net pay; a shortfall is shown as "Other pay" /
"Other deductions", lines above a stored total or a net that does not follow refuse the PDF (UKPayslipMismatch).
"""
from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from app.modules.payroll.payslip_branding import fit_line

CENT = Decimal("0.01")
NAVY = "#082E4A"
BLUE = "#0679B8"
CYAN = "#0BB5DD"
PALE = "#E9F7FD"
BORDER = "#CFE3EE"
MUTED = "#5B6B7F"
DASH = "—"


class UKPayslipMismatch(ValueError):
    """The payslip lines do not add up to its stored totals: the PDF is refused, never forced to agree."""

    def __init__(self, message: str, short: str = ""):
        super().__init__(message)
        self.short = short or message


LINES_FIX = ("Recalculate the payroll run so the payslip lines match its totals. If the run is already approved, correct the "
             "figures with a correction run.")


def _d(value) -> Decimal:
    try:
        return Decimal(str(value or 0)).quantize(CENT)
    except Exception:  # noqa: BLE001 - an unreadable figure counts as zero
        return Decimal("0.00")


def _fmt_date(value) -> str:
    if not value:
        return DASH
    if isinstance(value, str):
        try:
            value = datetime.strptime(value[:10], "%Y-%m-%d").date()
        except ValueError:
            return value
    return value.strftime("%d %b %Y")


def pay_period_text(start: date, end: date) -> str:
    if start.year == end.year and start.month == end.month:
        return f"{start.day:02d}–{end.day:02d} {end.strftime('%b %Y')}"
    return f"{_fmt_date(start)} – {_fmt_date(end)}"


def mask_nino(nino: Optional[str]) -> str:
    """"QQ123456C" -> "*** ** ** 56 *": only the last pair of digits is printed."""
    n = "".join(str(nino or "").split()).upper()
    return f"*** ** ** {n[6:8]} *" if len(n) >= 8 else "Not provided"


def mask_account(account) -> str:
    s = "".join(str(account or "").split())
    return f"****{s[-4:]}" if len(s) >= 4 else "Not provided"


def regime(tax_code: Optional[str]) -> str:
    code = str(tax_code or "").strip().upper()
    if code.startswith("S"):
        return "SCOTLAND"
    if code.startswith("C"):
        return "WALES"
    return "ENGLAND"


def tax_year_label(tax_year: Optional[str]) -> str:
    return str(tax_year or "").replace("/", "-") or DASH


def earning_lines(data: dict) -> list:
    """01 EARNINGS: the stored components, Fixed monthly salary first (the UK has no HRA: basic + fixed allowances)."""
    lines = [("Fixed monthly salary", _d(data.get("basicPay")) + _d(data.get("hra")) + _d(data.get("specialAllowance")))]
    for allowance in data.get("allowanceItems") or []:
        lines.append((str(allowance.get("label") or "Allowance"), _d(allowance.get("amount"))))
    if _d(data.get("overtime")):
        lines.append(("Variable-time earnings", _d(data.get("overtime"))))
    if _d(data.get("additionalCompensation")):
        lines.append(("Bonus / additional pay", _d(data.get("additionalCompensation"))))
    return lines


def deduction_lines(data: dict) -> list:
    """02 DEDUCTIONS: PAYE, Class 1 NI and pension always; loans and unpaid leave only when not zero."""
    lines = [("PAYE income tax", _d(data.get("tds"))), ("Employee Class 1 NI", _d(data.get("niEmployee"))),
             ("Pension", _d(data.get("employeePension")))]
    for label, key in (("Student loan", "studyLoanDeduction"), ("Postgraduate loan", "postgradLoanDeduction")):
        if _d(data.get(key)):
            lines.append((label, _d(data.get(key))))
    if _d(data.get("attendanceDeduction")):
        days = data.get("unpaidLeaveDays")
        label = "Unpaid leave" + (f" ({float(days):g} day{'s' if float(days) != 1 else ''})" if days else "")
        lines.append((label, _d(data.get("attendanceDeduction"))))
    return lines


def check_totals(earnings: list, deductions: list, data: dict) -> tuple:
    """The lines against the stored totals. A shortfall becomes "Other pay" / "Other deductions" (never left out); lines
    above a stored total, or a net that is not gross less deductions, refuse the PDF. Returns (earnings, deductions)."""
    from app.modules.payroll.money_format import format_money

    def gbp(value) -> str:
        return format_money(value, "UK", "£", 2)

    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))
    earned = sum((a for _l, a in earnings), Decimal("0"))
    deducted = sum((a for _l, a in deductions), Decimal("0"))
    sentences, shorts = [], []
    if earned > gross:
        sentences.append(f"The earnings on this payslip add up to {gbp(earned)}, but the gross pay is {gbp(gross)}.")
        shorts.append(f"earnings add up to {gbp(earned)}; gross is {gbp(gross)}")
    if deducted > total_deductions:
        sentences.append(f"The deductions on this payslip add up to {gbp(deducted)}, but its total deductions are "
                         f"{gbp(total_deductions)}.")
        shorts.append(f"deductions add up to {gbp(deducted)}; total deductions are {gbp(total_deductions)}")
    if gross - total_deductions != net:
        sentences.append(f"Gross {gbp(gross)} less deductions {gbp(total_deductions)} is {gbp(gross - total_deductions)}, "
                         f"but the net pay is {gbp(net)}.")
        shorts.append(f"gross less deductions is {gbp(gross - total_deductions)}; net pay is {gbp(net)}")
    if sentences:
        raise UKPayslipMismatch(" ".join(sentences) + " " + LINES_FIX + " The PDF is not produced until then.",
                                short="; ".join(shorts))
    earnings, deductions = list(earnings), list(deductions)
    if earned < gross:
        earnings.append(("Other pay", gross - earned))
    if deducted < total_deductions:
        deductions.append(("Other deductions", total_deductions - deducted))
    return earnings, deductions


def employer_lines(data: dict) -> list:
    return [("Employer pension", _d(data.get("employerPension"))), ("Employer Class 1 NI", _d(data.get("employerNi")))]


def conditional_fields(data: dict, uk: dict) -> list:
    """What applies this period beyond the standard lines (zone H)."""
    items = []
    if (uk.get("taxBasis") or "Cumulative") != "Cumulative":
        items.append(f"Tax basis: {uk.get('taxBasis')} (non-cumulative)")
    if _d(data.get("studyLoanDeduction")):
        items.append("Student loan repayment deducted")
    if _d(data.get("postgradLoanDeduction")):
        items.append("Postgraduate loan repayment deducted")
    if _d(data.get("attendanceDeduction")):
        items.append("Unpaid leave deducted")
    if _d(data.get("overtime")):
        items.append("Variable-time earnings (overtime) paid")
    return items


def _numbered_canvas(footer):
    """A canvas that knows the page count, so the footer can say "Page N of M"."""
    from reportlab.pdfgen import canvas as rl_canvas

    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                footer(self, self._pageNumber, total)
                super().showPage()
            super().save()

    return NumberedCanvas


def render(data: dict, uk: dict, *, period_start: date, period_end: date, pay_date, company_name: str,
           company_address: str, logo_ref: Optional[str], approved: bool) -> bytes:
    """The UK payslip PDF bytes. `uk` is service.uk_payslip_details; `approved`: no DRAFT pill once the run is approved."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.payroll import bank_routing, pdf_fonts
    from app.modules.payroll.money_format import format_money
    from app.modules.payroll.payslip_branding import draw_powered_by, masthead_identity

    fonts = pdf_fonts.unicode_font()
    regular, bold = fonts if fonts else ("Helvetica", "Helvetica-Bold")

    def money(value) -> str:
        return format_money(float(value), "UK", "£", 2)

    earnings, deductions = check_totals(earning_lines(data), deduction_lines(data), data)
    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))
    ytd = uk.get("ytd") or {}

    navy, blue, cyan, pale, border, muted = (colors.HexColor(c) for c in (NAVY, BLUE, CYAN, PALE, BORDER, MUTED))
    company_name = str(company_name or "").strip() or "Employer"

    def style(name, size=8.8, font=None, color=colors.black, align=0, leading=None):
        return ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=leading or size * 1.25,
                              textColor=color, alignment=align)

    s_text, s_right = style("t"), style("r", align=TA_RIGHT)
    s_label = style("l", 6.8, bold, blue, leading=8.5)
    s_value = style("v", 9, bold, navy, leading=11.5)

    def p(text, st=s_text):
        return Paragraph(escape(str(text if text not in (None, "") else DASH)), st)

    def box(content, col_width, fill=None, padding=2.5 * mm, line=border):
        table = Table([[content]], colWidths=[col_width])
        table.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, line), ("BACKGROUND", (0, 0), (-1, -1), fill or colors.white),
                                   ("ROUNDEDCORNERS", [2 * mm] * 4), ("LEFTPADDING", (0, 0), (-1, -1), padding),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), padding), ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return table

    def row_of(cells, widths, gap=3 * mm):
        """Boxes side by side with a gap between them."""
        parts, col_widths = [], []
        for i, (cell, w) in enumerate(zip(cells, widths)):
            if i:
                parts.append("")
                col_widths.append(gap)
            parts.append(cell)
            col_widths.append(w)
        table = Table([parts], colWidths=col_widths)
        table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return table

    width = A4[0] - 24 * mm
    story = []

    # A. masthead
    left_width = width * 0.5
    identity = masthead_identity(company_name, logo_ref, left_width, bold, navy, logo_width=55 * mm, logo_height=16 * mm,
                                 badge_size=12 * mm)
    title = [p("MONTHLY PAYSLIP", style("tt", 18, bold, navy, TA_RIGHT, 21)),
             p(f"UK / TAX YEAR {tax_year_label(uk.get('taxYear'))}", style("ts", 9, bold, blue, TA_RIGHT, 12))]
    if not approved:
        pill = Table([[p("DRAFT", style("dp", 7.5, bold, colors.white, TA_CENTER, 9))]], colWidths=[18 * mm])
        pill.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), blue), ("ROUNDEDCORNERS", [1.8 * mm] * 4),
                                  ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        pill.hAlign = "RIGHT"
        title.append(Spacer(1, 1.5 * mm))
        title.append(pill)
    masthead = Table([[identity, title]], colWidths=[left_width, width - left_width])
    masthead.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    rule = Table([[""]], colWidths=[width], rowHeights=[0.1])
    rule.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 2, cyan)]))
    story += [masthead, Spacer(1, 2.5 * mm), rule, Spacer(1, 4 * mm)]

    # B. LEGAL EMPLOYER | EMPLOYEE
    half = (width - 3 * mm) / 2
    employer_card = [p("LEGAL EMPLOYER", s_label), Spacer(1, 1),
                     p(company_name, style("en", 10.5, bold, navy, leading=13)),
                     p(company_address or "Registered address to be confirmed", style("ea", 8, color=muted, leading=10)),
                     p(f"PAYE ref: {uk.get('payeReference') or DASH}", style("ep", 8, bold, navy, leading=10.5))]
    employee_card = [p("EMPLOYEE", s_label), Spacer(1, 1),
                     p(data.get("employee"), style("nn", 10.5, bold, navy, leading=13)),
                     p(f"Employee: {data.get('employeeCode') or DASH} · NI: {mask_nino(uk.get('nino'))}",
                       style("ni", 8, color=muted, leading=10)),
                     p(f"Department: {data.get('department') or DASH}", style("dp2", 8, bold, navy, leading=10.5))]
    story += [row_of([box(employer_card, half), box(employee_card, half)], [half, half]), Spacer(1, 3 * mm)]

    # C + D. the two fact strips
    def strip(cells):
        w = (width - 3 * mm * (len(cells) - 1)) / len(cells)
        return row_of([box([p(label, s_label), p(value, s_value)], w, fill=pale) for label, value in cells], [w] * len(cells))

    tax_month = uk.get("taxMonth")
    story += [strip([("PAY PERIOD", pay_period_text(period_start, period_end)), ("PAY DATE", _fmt_date(pay_date)),
                     ("TAX PERIOD", f"MONTH {int(tax_month):02d}" if tax_month else DASH)]), Spacer(1, 2.5 * mm),
              strip([("TAX CODE", uk.get("taxCode")), ("NI CATEGORY", uk.get("niCategory")),
                     ("REGIME", regime(uk.get("taxCode"))), ("PENSION", DASH)]), Spacer(1, 4 * mm)]

    # E. 01 EARNINGS | 02 DEDUCTIONS side by side; the header row repeats on a continuation page
    col = [half * 0.66, half * 0.34]
    s_head = style("sh", 9, bold, colors.white)
    n = max(len(earnings), len(deductions))
    body = [[p("01  EARNINGS", s_head), "", "", p("02  DEDUCTIONS", s_head), ""]]
    for i in range(n):
        e = earnings[i] if i < len(earnings) else ("", None)
        d = deductions[i] if i < len(deductions) else ("", None)
        body.append([p(e[0]) if e[0] else "", p(money(e[1]), s_right) if e[1] is not None else "", "",
                     p(d[0]) if d[0] else "", p(money(d[1]), s_right) if d[1] is not None else ""])
    s_bar, s_bar_r = style("gb", 9, bold, colors.white), style("gbr", 9.2, bold, colors.white, TA_RIGHT)
    body.append([p("GROSS PAY", s_bar), p(money(gross), s_bar_r), "", p("TOTAL DEDUCTIONS", s_bar), p(money(total_deductions), s_bar_r)])
    lines = Table(body, colWidths=[col[0], col[1], 3 * mm, col[0], col[1]], repeatRows=1)
    lines.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (1, 0), navy), ("BACKGROUND", (3, 0), (4, 0), navy), ("SPAN", (0, 0), (1, 0)), ("SPAN", (3, 0), (4, 0)),
        ("BOX", (0, 0), (1, -1), 0.6, border), ("BOX", (3, 0), (4, -1), 0.6, border),
        ("LINEBELOW", (0, 1), (1, -2), 0.3, border), ("LINEBELOW", (3, 1), (4, -2), 0.3, border),
        ("BACKGROUND", (0, -1), (1, -1), blue), ("BACKGROUND", (3, -1), (4, -1), blue),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("LEFTPADDING", (2, 0), (2, -1), 0), ("RIGHTPADDING", (2, 0), (2, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, 0), 2 * mm), ("BOTTOMPADDING", (0, 0), (-1, 0), 2 * mm),
    ]))
    story += [lines, Spacer(1, 4 * mm)]

    # F. net band + equation strip
    amount_text = money(net)
    amount_size = 22
    while amount_size > 14 and stringWidth(amount_text, bold, amount_size) > width * 0.36:
        amount_size -= 1
    light_text = colors.HexColor("#BFE6F5")
    net_band = Table([[[p("NET PAY", style("np", 14, bold, colors.white, leading=17)),
                        p("THIS PERIOD", style("tp", 7.5, bold, light_text, leading=9.5))],
                       p(amount_text, style("na", amount_size, bold, colors.white, TA_CENTER, amount_size * 1.15)),
                       [p("TAX YEAR TO DATE NET", style("yl", 7, bold, light_text, TA_RIGHT, 9)),
                        p(money(ytd.get("net") or 0), style("yv", 11, bold, colors.white, TA_RIGHT, 13.5))]]],
                     colWidths=[width * 0.3, width * 0.4, width * 0.3])
    net_band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("ROUNDEDCORNERS", [2 * mm] * 4),
                                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 5 * mm),
                                  ("RIGHTPADDING", (-1, 0), (-1, 0), 5 * mm), ("TOPPADDING", (0, 0), (-1, -1), 3.5 * mm),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5 * mm)]))
    s_eq_l, s_eq_v = style("el", 6.8, bold, blue, TA_CENTER, 8.5), style("ev", 10, bold, navy, TA_CENTER, 12.5)
    s_op = style("op", 14, bold, blue, TA_CENTER, 16)
    eq_w = (width - 2 * 10 * mm) / 3
    equation = Table([[[p("GROSS PAY", s_eq_l), p(money(gross), s_eq_v)], p("−", s_op),
                       [p("DEDUCTIONS", s_eq_l), p(money(total_deductions), s_eq_v)], p("=", s_op),
                       [p("NET PAY", s_eq_l), p(amount_text, s_eq_v)]]],
                     colWidths=[eq_w, 10 * mm, eq_w, 10 * mm, eq_w])
    equation.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), pale), ("BOX", (0, 0), (-1, -1), 0.6, border),
                                  ("ROUNDEDCORNERS", [2 * mm] * 4), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                  ("TOPPADDING", (0, 0), (-1, -1), 2 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm)]))
    story += [KeepTogether([net_band, Spacer(1, 2 * mm), equation]), Spacer(1, 4 * mm)]

    # G. 03 CUMULATIVE / TAX BASIS | 04 EMPLOYER PAID / PAYMENT
    def panel(title_text, rows, note=None):
        body = [[p(title_text, s_head), ""]] + [[p(label), p(value, s_right)] for label, value in rows]
        if note:
            body.append([p(note, style("pn", 7.4, color=muted, leading=9.5)), ""])
        table = Table(body, colWidths=col)
        commands = [("BACKGROUND", (0, 0), (-1, 0), navy), ("SPAN", (0, 0), (-1, 0)), ("BOX", (0, 0), (-1, -1), 0.6, border),
                    ("LINEBELOW", (0, 1), (-1, -2), 0.3, border), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
                    ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, 0), 2 * mm), ("BOTTOMPADDING", (0, 0), (-1, 0), 2 * mm)]
        if note:
            commands.append(("SPAN", (0, -1), (-1, -1)))
        table.setStyle(TableStyle(commands))
        return table

    cumulative = panel("03  CUMULATIVE / TAX BASIS", [
        ("Gross pay YTD", money(ytd.get("gross") or 0)), ("PAYE YTD", money(ytd.get("tax") or 0)),
        ("Employee NI YTD", money(ytd.get("ni") or 0)), ("Pension (employee) YTD", money(ytd.get("pension") or 0)),
        ("Taxable pay YTD", DASH), ("Tax basis", uk.get("taxBasis") or DASH)])
    employer_rows = [(label, money(amount)) for label, amount in employer_lines(data)]
    employer_rows += [("Employer pension YTD", money(ytd.get("employerPension") or 0)),
                      (f"BACS to account {mask_account(data.get('bankAccount'))}", amount_text)]
    employer_panel = panel("04  EMPLOYER PAID / PAYMENT", employer_rows,
                           note="Employer contributions are not deducted from your pay. "
                                f"Payment: {bank_routing.payslip_payment_mode_text('UK') or 'BACS'}.")
    story += [KeepTogether([row_of([cumulative, employer_panel], [half, half])]), Spacer(1, 4 * mm)]

    # H. conditional fields
    applied = conditional_fields(data, uk) or ["None this period"]
    conditional = box([p("CONDITIONAL FIELDS", s_label), Spacer(1, 1)]
                      + [p(f"• {line}", style("cf", 8, color=navy, leading=10.5)) for line in applied], width, fill=pale, line=cyan)
    story.append(KeepTogether([conditional]))

    # I. footer on every page
    reference = data.get("payslipNumber") or f"PS-{data.get('id')}"
    issuer, _ = fit_line(company_name, regular, 70 * mm, 7, 7)
    issued_text = f"Issued by {issuer} · Powered by"

    def footer(canvas, page, total):
        canvas.saveState()
        canvas.setStrokeColor(cyan)
        canvas.setLineWidth(1)
        canvas.line(12 * mm, 17 * mm, A4[0] - 12 * mm, 17 * mm)
        canvas.setFillColor(muted)
        draw_powered_by(canvas, issued_text, y=12 * mm, page_width=A4[0], max_width=width, font=regular)
        canvas.setFont(regular, 7)
        canvas.drawCentredString(A4[0] / 2, 7.5 * mm, f"Payslip {reference} · Page {page} of {total}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=21 * mm,
                            title=f"Payslip {period_start.strftime('%B %Y')} - {data.get('employee') or ''}", author=company_name)
    doc.build(story, canvasmaker=_numbered_canvas(footer))
    return buf.getvalue()
