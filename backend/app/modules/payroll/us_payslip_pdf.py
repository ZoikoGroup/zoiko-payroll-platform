"""United States payslip PDF (ZP-US-PSL-001, 2027-01-01): the earnings statement drawn exactly as the reference wireframe
(page 3), US Letter portrait.

A  masthead: the organisation's uploaded logo, or the initials badge + company name (payslip_branding, the same rule for
   every country); "EARNINGS STATEMENT" over "UNITED STATES / STATE-AWARE PAYSLIP"; a "DRAFT" pill while the run is not
   approved; a cyan rule
B  two cards: EMPLOYER OF RECORD (name, address, employer support phone) | EMPLOYEE (name, employee ID, work state)
C  strip: PAY PERIOD, PAY DATE, PAY FREQUENCY
D  left column (58%): 01 EARNINGS (hours / rate / amount, GROSS PAY bar), 02 EMPLOYEE TAXES (federal, Social Security,
   Medicare, state, local, state disability / programmes, TOTAL EMPLOYEE TAXES bar), 03 DEDUCTIONS (TOTAL DEDUCTIONS bar)
E  right column (42%): 04 NET PAY (gross, (taxes), (deductions), the blue "NET PAY $x USD" box), 05 PAYMENT / YTD (masked
   bank account, YTD gross, YTD taxes, YTD net), 06 DYNAMIC LEGAL DISCLOSURES (only the notes the payslip's data calls for)
F  footer on every page: "Issued by <employer> · Powered by [Zoiko Payroll logo]", payslip reference, page N of M

The layout only reads the stored payslip and us_payslip_details (the same figures as the screen); nothing is calculated
here. The SSN is never printed. The taxes and deductions must add up to the stored total deductions and gross less total
deductions must be the net pay; a shortfall is shown as "Other pay" / "Other deductions", lines above a stored total or a
net that does not follow refuse the PDF (USPayslipMismatch).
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
# States with no state income tax on wages (a disclosure line is shown only when the payslip has no state income tax).
NO_WAGE_INCOME_TAX_STATES = {"AK": "Alaska", "FL": "Florida", "NV": "Nevada", "NH": "New Hampshire", "SD": "South Dakota",
                             "TN": "Tennessee", "TX": "Texas", "WA": "Washington", "WY": "Wyoming"}


class USPayslipMismatch(ValueError):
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
    return value.strftime("%b %d, %Y")


def pay_period_text(start: date, end: date) -> str:
    if start.year == end.year:
        return f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"
    return f"{_fmt_date(start)} – {_fmt_date(end)}"


def mask_account(account) -> str:
    s = "".join(str(account or "").split())
    return f"****{s[-4:]}" if len(s) >= 4 else "Not provided"


def state_code(state: Optional[str]) -> str:
    return str(state or "").strip().upper()


def earning_lines(data: dict) -> list:
    """01 EARNINGS as (label, hours, rate, amount): regular salary, named allowances, overtime (one line per band when the
    stored overtime calculation adds up, with its hours and rate), bonus."""
    lines = [("Regular salary", None, None, _d(data.get("basicPay")) + _d(data.get("hra")) + _d(data.get("specialAllowance")))]
    for allowance in data.get("allowanceItems") or []:
        lines.append((str(allowance.get("label") or "Allowance"), None, None, _d(allowance.get("amount"))))
    overtime = _d(data.get("overtime"))
    if overtime:
        facts = data.get("overtimeCalculation") or {}
        bands = [line for line in facts.get("lines") or [] if not line.get("period")]
        rate = _d(facts.get("hourlyRate")) if facts.get("hourlyRate") is not None else None
        if bands and sum((_d(b.get("amount")) for b in bands), Decimal("0")) == overtime:
            for band in bands:
                multiplier = Decimal(str(band.get("multiplier") or 1))
                label = f"Overtime ({multiplier.normalize():f}×)"
                lines.append((label, Decimal(str(band.get("hours") or 0)), (rate * multiplier).quantize(CENT) if rate else None,
                              _d(band.get("amount"))))
        else:
            hours = sum((Decimal(str(b.get("hours") or 0)) for b in bands), Decimal("0"))
            lines.append(("Overtime", hours or None, None, overtime))
    if _d(data.get("additionalCompensation")):
        lines.append(("Bonus / additional pay", None, None, _d(data.get("additionalCompensation"))))
    return lines


def tax_lines(data: dict, us: dict) -> list:
    """02 EMPLOYEE TAXES: federal income tax, Social Security and Medicare always; state / local / disability / programmes
    when not zero, named with the work state."""
    st = state_code(us.get("workState"))
    federal = _d(data.get("federalIncomeTax"))
    split = federal + _d(data.get("stateIncomeTax")) + _d(data.get("localTax"))
    if not split:                                   # a payslip from before the federal / state / local split
        federal = _d(data.get("tds"))
    lines = [("Federal income tax", federal), ("Social Security", _d(data.get("socialSecurity"))),
             ("Medicare", _d(data.get("medicare")))]
    if _d(data.get("stateIncomeTax")):
        lines.append((f"State income tax — {st}" if st else "State income tax", _d(data.get("stateIncomeTax"))))
    if _d(data.get("localTax")):
        locality = str(us.get("workLocality") or "").strip()
        lines.append((f"Local income tax — {locality}" if locality else "Local income tax", _d(data.get("localTax"))))
    if _d(data.get("stateDisabilityInsurance")):
        lines.append((f"State disability insurance — {st}" if st else "State disability insurance",
                      _d(data.get("stateDisabilityInsurance"))))
    if _d(data.get("stateProgramDeductions")):
        lines.append((f"State paid leave / programs — {st}" if st else "State paid leave / programs",
                      _d(data.get("stateProgramDeductions"))))
    return lines


def deduction_lines(data: dict) -> list:
    """03 DEDUCTIONS: the other stored employee deductions, only when not zero."""
    lines = []
    if _d(data.get("employeePension")):
        lines.append(("Retirement plan (employee)", _d(data.get("employeePension"))))
    if _d(data.get("attendanceDeduction")):
        days = data.get("unpaidLeaveDays")
        label = "Unpaid leave" + (f" ({float(days):g} day{'s' if float(days) != 1 else ''})" if days else "")
        lines.append((label, _d(data.get("attendanceDeduction"))))
    return lines


def check_totals(earnings: list, taxes: list, deductions: list, data: dict) -> tuple:
    """The lines against the stored totals. A shortfall becomes "Other pay" / "Other deductions" (never left out); lines
    above a stored total, or a net that is not gross less deductions, refuse the PDF. Returns (earnings, deductions)."""
    from app.modules.payroll.money_format import format_money

    def usd(value) -> str:
        return format_money(value, "US", "$", 2)

    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))
    earned = sum((line[-1] for line in earnings), Decimal("0"))
    withheld = sum((a for _l, a in taxes), Decimal("0")) + sum((a for _l, a in deductions), Decimal("0"))
    sentences, shorts = [], []
    if earned > gross:
        sentences.append(f"The earnings on this payslip add up to {usd(earned)}, but the gross pay is {usd(gross)}.")
        shorts.append(f"earnings add up to {usd(earned)}; gross is {usd(gross)}")
    if withheld > total_deductions:
        sentences.append(f"The taxes and deductions on this payslip add up to {usd(withheld)}, but its total deductions are "
                         f"{usd(total_deductions)}.")
        shorts.append(f"taxes and deductions add up to {usd(withheld)}; total deductions are {usd(total_deductions)}")
    if gross - total_deductions != net:
        sentences.append(f"Gross {usd(gross)} less deductions {usd(total_deductions)} is {usd(gross - total_deductions)}, "
                         f"but the net pay is {usd(net)}.")
        shorts.append(f"gross less deductions is {usd(gross - total_deductions)}; net pay is {usd(net)}")
    if sentences:
        raise USPayslipMismatch(" ".join(sentences) + " " + LINES_FIX + " The PDF is not produced until then.",
                                short="; ".join(shorts))
    earnings, deductions = list(earnings), list(deductions)
    if earned < gross:
        earnings.append(("Other pay", None, None, gross - earned))
    if withheld < total_deductions:
        deductions.append(("Other deductions", total_deductions - withheld))
    return earnings, deductions


def disclosures(data: dict, us: dict) -> list:
    """06 DYNAMIC LEGAL DISCLOSURES: only the notes this payslip's own data calls for."""
    st = state_code(us.get("workState"))
    notes = []
    if _d(data.get("stateDisabilityInsurance")):
        notes.append(f"State disability insurance is withheld for {st or 'your work state'} as that state requires.")
    if _d(data.get("stateProgramDeductions")):
        notes.append(f"State paid-leave / program contributions are withheld for {st or 'your work state'} as that state requires.")
    if _d(data.get("localTax")):
        notes.append(f"Local income tax is withheld for {us.get('workLocality') or 'your work locality'}.")
    if st in NO_WAGE_INCOME_TAX_STATES and not _d(data.get("stateIncomeTax")):
        notes.append(f"{NO_WAGE_INCOME_TAX_STATES[st]} has no state income tax on wages.")
    return notes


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


# Above this many rows in the left column the two columns are stacked full width, so a long payslip can run onto more pages
# (a table cell cannot split across pages).
_SIDE_BY_SIDE_MAX_ROWS = 24


def render(data: dict, us: dict, *, period_start: date, period_end: date, pay_date, company_name: str,
           company_address: str, logo_ref: Optional[str], approved: bool) -> bytes:
    """The US payslip PDF bytes. `us` is service.us_payslip_details; `approved`: no DRAFT pill once the run is approved."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.payroll import pdf_fonts
    from app.modules.payroll.money_format import format_money
    from app.modules.payroll.payslip_branding import draw_powered_by, masthead_identity

    fonts = pdf_fonts.unicode_font()
    regular, bold = fonts if fonts else ("Helvetica", "Helvetica-Bold")

    def money(value) -> str:
        return format_money(float(value), "US", "$", 2)

    taxes = tax_lines(data, us)
    earnings, deductions = check_totals(earning_lines(data), taxes, deduction_lines(data), data)
    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))
    total_taxes = sum((a for _l, a in taxes), Decimal("0"))
    other_deductions = total_deductions - total_taxes
    ytd = us.get("ytd") or {}

    navy, blue, cyan, pale, border, muted = (colors.HexColor(c) for c in (NAVY, BLUE, CYAN, PALE, BORDER, MUTED))
    company_name = str(company_name or "").strip() or "Employer"
    page_w = letter[0]

    def style(name, size=8.6, font=None, color=colors.black, align=0, leading=None):
        return ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=leading or size * 1.25,
                              textColor=color, alignment=align)

    s_text, s_right = style("t"), style("r", align=TA_RIGHT)
    s_label = style("l", 6.8, bold, blue, leading=8.5)
    s_value = style("v", 9, bold, navy, leading=11.5)
    s_head = style("sh", 8.8, bold, colors.white)
    s_bar, s_bar_r = style("gb", 8.8, bold, colors.white), style("gbr", 9, bold, colors.white, TA_RIGHT)
    s_small_r = style("sr", 8, color=muted, align=TA_RIGHT)

    def p(text, st=s_text):
        return Paragraph(escape(str(text if text not in (None, "") else DASH)), st)

    def box(content, col_width, fill=None, line=border):
        table = Table([[content]], colWidths=[col_width])
        table.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, line), ("BACKGROUND", (0, 0), (-1, -1), fill or colors.white),
                                   ("ROUNDEDCORNERS", [2 * mm] * 4), ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm), ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return table

    def row_of(cells, widths, gap=3 * mm):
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

    def section(title, header_cells, rows, col_widths, total_label=None, total=None, note=None):
        """A numbered section: navy title row, optional column headings, rows, optional blue total bar."""
        n_cols = len(col_widths)
        body = [[p(title, s_head)] + [""] * (n_cols - 1)]
        if header_cells:
            body.append([p(h, style(f"hc{i}", 6.8, bold, muted, TA_RIGHT if i else 0, 8.5)) for i, h in enumerate(header_cells)])
        body += rows
        if total_label is not None:
            body.append([p(total_label, s_bar)] + [""] * (n_cols - 2) + [p(money(total), s_bar_r)])
        if note:
            body.append([p(note, style("nt", 7.2, color=muted, leading=9.2))] + [""] * (n_cols - 1))
        table = Table(body, colWidths=col_widths, repeatRows=1)
        commands = [("BACKGROUND", (0, 0), (-1, 0), navy), ("SPAN", (0, 0), (-1, 0)), ("BOX", (0, 0), (-1, -1), 0.6, border),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("TOPPADDING", (0, 0), (-1, 0), 1.8 * mm),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 1.8 * mm)]
        last_line = len(body) - 1 - (1 if note else 0)
        first_line = 2 if header_cells else 1
        if last_line - (1 if total_label is not None else 0) >= first_line:
            commands.append(("LINEBELOW", (0, first_line), (-1, last_line - (1 if total_label is not None else 0)), 0.3, border))
        if header_cells:
            commands.append(("LINEBELOW", (0, 1), (-1, 1), 0.5, border))
        if total_label is not None:
            commands += [("BACKGROUND", (0, last_line), (-1, last_line), blue),
                         ("SPAN", (0, last_line), (n_cols - 2, last_line))]
        if note:
            commands.append(("SPAN", (0, -1), (-1, -1)))
        table.setStyle(TableStyle(commands))
        return table

    width = page_w - 24 * mm
    story = []

    # A. masthead
    left_width = width * 0.5
    identity = masthead_identity(company_name, logo_ref, left_width, bold, navy, logo_width=55 * mm, logo_height=16 * mm,
                                 badge_size=12 * mm)
    title = [p("EARNINGS STATEMENT", style("tt", 17, bold, navy, TA_RIGHT, 20)),
             p("UNITED STATES / STATE-AWARE PAYSLIP", style("ts", 8.5, bold, blue, TA_RIGHT, 11))]
    if not approved:
        pill = Table([[p("DRAFT", style("dp", 7.5, bold, colors.white, TA_CENTER, 9))]], colWidths=[18 * mm])
        pill.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), blue), ("ROUNDEDCORNERS", [1.8 * mm] * 4),
                                  ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        pill.hAlign = "RIGHT"
        title += [Spacer(1, 1.5 * mm), pill]
    masthead = Table([[identity, title]], colWidths=[left_width, width - left_width])
    masthead.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    rule = Table([[""]], colWidths=[width], rowHeights=[0.1])
    rule.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 2, cyan)]))
    story += [masthead, Spacer(1, 2.5 * mm), rule, Spacer(1, 4 * mm)]

    # B. EMPLOYER OF RECORD | EMPLOYEE
    half = (width - 3 * mm) / 2
    employer_card = [p("EMPLOYER OF RECORD", s_label), Spacer(1, 1),
                     p(company_name, style("en", 10.5, bold, navy, leading=13)),
                     p(company_address or "Registered address to be confirmed", style("ea", 8, color=muted, leading=10)),
                     p(f"Employer support: {us.get('employerPhone') or DASH}", style("ep", 8, bold, navy, leading=10.5))]
    employee_card = [p("EMPLOYEE", s_label), Spacer(1, 1),
                     p(data.get("employee"), style("nn", 10.5, bold, navy, leading=13)),
                     p(f"Employee ID: {data.get('employeeCode') or DASH}", style("ei", 8, color=muted, leading=10)),
                     p(f"Work state: {state_code(us.get('workState')) or DASH}", style("ws", 8, bold, navy, leading=10.5))]
    story += [row_of([box(employer_card, half), box(employee_card, half)], [half, half]), Spacer(1, 3 * mm)]

    # C. PAY PERIOD | PAY DATE | PAY FREQUENCY
    third = (width - 6 * mm) / 3
    facts = [("PAY PERIOD", pay_period_text(period_start, period_end)), ("PAY DATE", _fmt_date(pay_date)),
             ("PAY FREQUENCY", us.get("payFrequency"))]
    story += [row_of([box([p(label, s_label), p(value, s_value)], third, fill=pale) for label, value in facts], [third] * 3),
              Spacer(1, 4 * mm)]

    # D + E. left: 01 / 02 / 03 | right: 04 / 05 / 06
    left_rows = len(earnings) + len(taxes) + max(1, len(deductions)) + 9
    side_by_side = left_rows <= _SIDE_BY_SIDE_MAX_ROWS
    left_w = width * 0.58 - 1.5 * mm if side_by_side else width
    right_w = width * 0.42 - 1.5 * mm if side_by_side else width

    def hours_text(value):
        return f"{value:.2f}" if value is not None else ""

    earning_rows = [[p(label), p(hours_text(hours), s_small_r), p(money(rate) if rate is not None else "", s_small_r),
                     p(money(amount), s_right)] for label, hours, rate, amount in earnings]
    earnings_table = section("01  EARNINGS", ["Description", "Hours", "Rate", "Amount"], earning_rows,
                             [left_w * 0.46, left_w * 0.14, left_w * 0.18, left_w * 0.22], "GROSS PAY", gross)
    taxes_table = section("02  EMPLOYEE TAXES", None, [[p(label), p(money(amount), s_right)] for label, amount in taxes],
                          [left_w * 0.7, left_w * 0.3], "TOTAL EMPLOYEE TAXES", total_taxes)
    deduction_rows = [[p(label), p(money(amount), s_right)] for label, amount in deductions] or \
                     [[p("None this period", style("nd", 8.2, color=muted)), p("", s_right)]]
    deductions_table = section("03  DEDUCTIONS", None, deduction_rows, [left_w * 0.7, left_w * 0.3], "TOTAL DEDUCTIONS",
                               other_deductions)

    amount_text = money(net)
    amount_size = 18
    while amount_size > 11 and stringWidth(f"{amount_text} USD", bold, amount_size) > right_w - 10 * mm:
        amount_size -= 1
    net_box = Table([[p("NET PAY", style("nl", 8, bold, colors.HexColor("#BFE6F5"), TA_CENTER, 10))],
                     [p(f"{amount_text} USD", style("nv", amount_size, bold, colors.white, TA_CENTER, amount_size * 1.2))]],
                    colWidths=[right_w - 5 * mm])
    net_box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), blue), ("ROUNDEDCORNERS", [2 * mm] * 4),
                                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    net_rows = [[p("Gross pay"), p(money(gross), s_right)], [p("Employee taxes"), p(f"({money(total_taxes)})", s_right)],
                [p("Deductions"), p(f"({money(other_deductions)})", s_right)], [net_box, ""]]
    net_table = section("04  NET PAY", None, net_rows, [right_w * 0.55, right_w * 0.45])
    net_table.setStyle(TableStyle([("SPAN", (0, 4), (-1, 4)), ("TOPPADDING", (0, 4), (-1, 4), 2 * mm),
                                   ("BOTTOMPADDING", (0, 4), (-1, 4), 2 * mm)]))
    year = us.get("calendarYear") or (pay_date.year if hasattr(pay_date, "year") else "")
    payment_rows = [[p(f"Direct deposit {mask_account(data.get('bankAccount'))}"), p(amount_text, s_right)],
                    [p(f"YTD gross ({year})"), p(money(ytd.get("gross") or 0), s_right)],
                    [p("YTD employee taxes"), p(money(ytd.get("taxes") or 0), s_right)],
                    [p("YTD net pay"), p(money(ytd.get("net") or 0), s_right)]]
    payment_table = section("05  PAYMENT / YTD", None, payment_rows, [right_w * 0.6, right_w * 0.4])
    notes = disclosures(data, us) or ["No state-specific disclosures this period."]
    disclosure_table = section("06  DYNAMIC LEGAL DISCLOSURES", None,
                               [[p(f"• {note}", style("dn", 7.8, color=navy, leading=10))] for note in notes], [right_w])

    left = [earnings_table, Spacer(1, 3 * mm), taxes_table, Spacer(1, 3 * mm), deductions_table]
    right = [net_table, Spacer(1, 3 * mm), payment_table, Spacer(1, 3 * mm), disclosure_table]
    if side_by_side:
        columns = Table([[left, "", right]], colWidths=[left_w, 3 * mm, right_w])
        columns.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                     ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                     ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(columns)
    else:
        story += left + [Spacer(1, 3 * mm), KeepTogether([net_table]), Spacer(1, 3 * mm), KeepTogether([payment_table]),
                         Spacer(1, 3 * mm), KeepTogether([disclosure_table])]

    # F. footer on every page
    reference = data.get("payslipNumber") or f"PS-{data.get('id')}"
    issuer, _ = fit_line(company_name, regular, 70 * mm, 7, 7)
    issued_text = f"Issued by {issuer} · Powered by"

    def footer(canvas, page, total):
        canvas.saveState()
        canvas.setStrokeColor(cyan)
        canvas.setLineWidth(1)
        canvas.line(12 * mm, 17 * mm, page_w - 12 * mm, 17 * mm)
        canvas.setFillColor(muted)
        draw_powered_by(canvas, issued_text, y=12 * mm, page_width=page_w, max_width=width, font=regular)
        canvas.setFont(regular, 7)
        canvas.drawCentredString(page_w / 2, 7.5 * mm, f"Payslip {reference} · Page {page} of {total}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=21 * mm,
                            title=f"Earnings statement {period_start.strftime('%B %Y')} - {data.get('employee') or ''}",
                            author=company_name)
    doc.build(story, canvasmaker=_numbered_canvas(footer))
    return buf.getvalue()
