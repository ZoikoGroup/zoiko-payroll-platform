"""India payslip PDF (ZP-IN-PSL-001, 2026-12-31): the employer's wage slip in the spec's zone order A-I.

A  masthead: employer logo (when uploaded), legal name, full address, "MONTHLY PAYSLIP · INDIA · <month>"
B  pay context: pay period, issued date, paid / pending
C  employee identity: name, ID, designation, department, joining date, work location (state), the guardian
   ("Father's Name" / "Mother's Name" / "Spouse's Name" / "Guardian's Name"), UAN, PAN, bank, masked account, payment method
D  attendance: calendar (a mid-month joiner: working) days, paid days, LOP days, overtime hours
E  earnings, overtime shown even at 0.00, gross earnings
F  employee deductions: Provident Fund, Professional Tax (with its state), Income Tax (TDS), ESI always shown, then the rest
G  net pay bar and the amount in words
H  employer contributions, not deducted from net pay (only the ones that apply)
I  footer: "Issued by <employer> · Powered by Zoiko Payroll", generated time, payslip reference, page

The layout only reads the stored payslip (service._serialize_payslip, the same figures as the screen); nothing is
calculated here. Before drawing, the lines must add up to the stored gross, total deductions and net pay; if they do not,
the PDF is refused (IndiaPayslipMismatch), never adjusted to fit.
"""
from __future__ import annotations

import io
import logging
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
NAVY = "#0B2A4A"
ORANGE = "#E8731A"
LIGHT = "#EEF4FA"
BORDER = "#D6DEE8"
MUTED = "#5B6B7F"

# Deductions every India payslip shows, even at 0.00 (spec zone F), in this order; anything else follows.
_REQUIRED_DEDUCTIONS = (("pf", "Provident Fund (PF)"), ("professional_tax", "Professional Tax"),
                        ("tds", "Income Tax (TDS)"), ("esi", "Employee State Insurance (ESI)"))


class IndiaPayslipMismatch(ValueError):
    """The payslip lines do not add up to its stored totals: the PDF is refused, never forced to agree.
    `str(exc)` is the full message (what is wrong and how to fix it); `short` is one line for a list of refused payslips."""

    def __init__(self, message: str, short: str = ""):
        super().__init__(message)
        self.short = short or message


def split_fix(employee: Optional[str]) -> str:
    """How to fix a payslip whose earnings lines are missing or do not match the gross: Basic and HRA are set on the
    employee (Employees -> the employee -> Edit -> Salary structure); the payroll run builds the lines from them."""
    who = (employee or "").strip() or "the employee"
    return (f"Open Employees \u2192 {who} \u2192 Edit \u2192 Salary structure. Enter the annual Basic and HRA (Special "
            "Allowance is the rest of the CTC) and save. Then recalculate the payroll run. If the run is already approved, "
            "correct the payslip instead.")


LINES_FIX = ("Recalculate the payroll run so the payslip lines match its totals. If the run is already approved, correct the "
             "payslip instead.")


def _d(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


# ── amount in words (Indian system: thousand, lakh, crore) ──────────────────────────────────────────────────────────
_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen",
         "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def _three(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_ONES[hundreds]} Hundred"] if hundreds else []
    if rest:
        parts.append(_two(rest))
    return " ".join(parts)


def indian_words(n: int) -> str:
    """Whole number in Indian English words: 123456 -> "One Lakh Twenty-Three Thousand Four Hundred Fifty-Six"."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(f"{indian_words(crore)} Crore")
    lakh, n = divmod(n, 100_000)
    if lakh:
        parts.append(f"{_two(lakh)} Lakh")
    thousand, n = divmod(n, 1000)
    if thousand:
        parts.append(f"{_two(thousand)} Thousand")
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_in_words(amount) -> str:
    """Net pay in words, from the exact paise: 26800 -> "Rupees Twenty-Six Thousand Eight Hundred Only";
    1.01 -> "Rupees One and Paise One Only"; 0 -> "Rupees Zero Only"; a negative amount starts "Minus"."""
    value = _d(amount)
    sign = "Minus " if value < 0 else ""
    paise_total = int((abs(value) * 100).to_integral_value())
    rupees, paise = divmod(paise_total, 100)
    text = f"{sign}Rupees {indian_words(rupees)}"
    if paise:
        text += f" and Paise {indian_words(paise)}"
    return text + " Only"


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def guardian_row(compliance_fields: Optional[dict]) -> Optional[tuple]:
    """("Father's Name", "Rajesh Mehta") from the employee's guardian fields, or None when either is missing."""
    cf = compliance_fields or {}
    name = str(cf.get("guardian_name") or "").strip()
    relationship = str(cf.get("guardian_relationship") or "").strip()
    if not name or not relationship:
        return None
    return (f"{relationship}'s Name", name)


def _fmt_date(value) -> str:
    if not value:
        return "-"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    return value.strftime("%d %b %Y")


def _mask_account(account) -> str:
    text = str(account or "").strip()
    if not text:
        return "-"
    return f"Ending {text[-4:]}" if len(text) > 4 else text


def _days(value) -> str:
    if value is None or value == "":
        return "-"
    number = Decimal(str(value))
    return f"{number.normalize():f}" if number != number.to_integral_value() else str(int(number))


def overtime_hours(facts: Optional[dict]) -> Decimal:
    """Overtime hours of this period from the stored overtime calculation (0 when none)."""
    total = Decimal("0")
    for line in (facts or {}).get("lines") or []:
        if not line.get("period"):
            total += Decimal(str(line.get("hours") or 0))
    return total


def earning_lines(data: dict, line_items_coded) -> list:
    """[(label, amount)] earnings with Overtime always present (0.00 when none)."""
    earnings, _ = line_items_coded(data, "IN")
    rows = [(code, label, _d(amount)) for code, label, amount in earnings]
    if not any(code == "overtime" for code, _l, _a in rows):
        rows.append(("overtime", "Overtime", Decimal("0.00")))
    return [(label, amount) for _code, label, amount in rows]


def deduction_lines(data: dict, line_items_coded, state: Optional[str]) -> list:
    """[(label, amount)]: PF, Professional Tax (with its state), Income Tax (TDS) and ESI always, then every other stored line."""
    _, deductions = line_items_coded(data, "IN")
    by_code = {}
    others = []
    for code, label, amount in deductions:
        if code in dict(_REQUIRED_DEDUCTIONS) and code not in by_code:
            by_code[code] = _d(amount)
        else:
            others.append((label, _d(amount)))
    rows = []
    for code, label in _REQUIRED_DEDUCTIONS:
        if code == "professional_tax" and state:
            label = f"Professional Tax — {state}"
        rows.append((label, by_code.get(code, Decimal("0.00"))))
    return rows + others


def employer_lines(data: dict) -> list:
    """[(label, amount)] employer contributions that apply. EPS and the PF residual are the split of employer PF, so either
    the split or the single figure is shown, never both; EDLI, ESI, LWF and NPS are separate costs."""
    rows = []
    eps = _d(data.get("employerEps"))
    if eps > 0:
        rows += [("Employer EPF", _d(data.get("employerPfResidual"))), ("Employer Pension (EPS)", eps)]
    else:
        rows.append(("Employer EPF", _d(data.get("employerPf"))))
    rows += [("EDLI", _d(data.get("employerEdli"))), ("Employer ESI", _d(data.get("employerEsi"))),
             ("Employer LWF", _d(data.get("employerLwf"))), ("Employer NPS", _d(data.get("employerNps")))]
    return [(label, amount) for label, amount in rows if amount > 0]


def check_totals(earnings: list, deductions: list, data: dict) -> None:
    """The lines must add up to the stored gross, total deductions and net pay (to the paisa); refuse otherwise, saying
    exactly what is wrong and how to fix it."""
    from app.modules.payroll.money_format import format_money

    def rs(value) -> str:
        return format_money(value, "IN", "\u20b9", 2)

    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))
    earned = sum((a for _l, a in earnings), Decimal("0"))
    deducted = sum((a for _l, a in deductions), Decimal("0"))
    sentences, shorts, fixes = [], [], []
    if earned != gross:
        if gross > 0 and earned == 0:
            who = (data.get("employee") or "").strip()
            sentences.append(f"Basic, HRA and Special Allowance are not set for {who or 'this employee'}: they are all "
                             f"{rs(0)}, but the gross salary is {rs(gross)}.")
            shorts.append(f"Basic, HRA and Special Allowance not set (all {rs(0)}); gross is {rs(gross)}")
        else:
            sentences.append(f"The earnings on this payslip (Basic, HRA, Special Allowance and the others) add up to "
                             f"{rs(earned)}, but the gross salary is {rs(gross)}.")
            shorts.append(f"earnings add up to {rs(earned)}; gross is {rs(gross)}")
        fixes.append(split_fix(data.get("employee")))
    if deducted != total_deductions:
        sentences.append(f"The deductions on this payslip add up to {rs(deducted)}, but its total deductions are "
                         f"{rs(total_deductions)}.")
        shorts.append(f"deductions add up to {rs(deducted)}; total deductions are {rs(total_deductions)}")
    if gross - total_deductions != net:
        sentences.append(f"Gross {rs(gross)} less deductions {rs(total_deductions)} is {rs(gross - total_deductions)}, "
                         f"but the net pay is {rs(net)}.")
        shorts.append(f"gross less deductions is {rs(gross - total_deductions)}; net pay is {rs(net)}")
    if sentences:
        fix = fixes[0] if fixes else LINES_FIX
        raise IndiaPayslipMismatch(" ".join(sentences) + " " + fix + " The PDF is not produced until then.",
                                   short="; ".join(shorts))


def _logo_image(logo_ref: Optional[str], max_width: float, max_height: float):
    """The organisation's uploaded logo as a platypus Image no larger than max_width x max_height, or None (no logo, SVG,
    missing or unreadable upload). Every step - reading, decoding, sizing - is inside the guard: a logo never blocks the
    payslip. The upload is re-encoded as PNG first, so any format Pillow reads (PNG, JPEG, WEBP, CMYK JPEG...) is drawn,
    and a huge upload is shrunk. (Before 2026-12-31 an ImageReader was handed to platypus Image, which only takes a file
    name or a file object, so EVERY payslip of an organisation with a logo failed.)"""
    if not logo_ref or str(logo_ref).lower().endswith(".svg"):
        return None
    try:
        from PIL import Image as PILImage
        from reportlab.platypus import Image

        from app.core import object_storage
        with PILImage.open(io.BytesIO(object_storage.read_bytes(logo_ref))) as src:
            img = src.convert("RGBA")
        img.thumbnail((1200, 1200))
        iw, ih = img.size
        if not iw or not ih:
            return None
        png = io.BytesIO()
        img.save(png, format="PNG")
        png.seek(0)
        scale = min(max_width / iw, max_height / ih)
        flowable = Image(png, width=iw * scale, height=ih * scale)
        flowable.hAlign = "LEFT"
        return flowable
    except Exception as exc:                       # a missing or unreadable upload never blocks the payslip
        logger.warning("India payslip: organisation logo not drawn (%s)", type(exc).__name__)
        return None


# ── the document ────────────────────────────────────────────────────────────────────────────────────────────────────
def render(data: dict, *, period_start: date, period_end: date, company_name: str, company_address: str,
           state: Optional[str], logo_ref: Optional[str], paid: bool, joining: Optional[dict],
           line_items_coded, issued_on=None, generated_at: Optional[datetime] = None) -> bytes:
    """The India payslip PDF bytes. `paid`: the run is paid / closed (the "Paid" box shows the credit date only then)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.payroll import pdf_fonts
    from app.modules.payroll.money_format import format_money

    from reportlab import rl_config
    if rl_config.invariant:
        # reportlab's repeatable-output mode (the byte-pin tests): a fixed time and issue date, so the bytes depend only on
        # the payslip. Production never sets it.
        generated_at, issued_on = datetime(2000, 1, 1, tzinfo=timezone.utc), period_end

    fonts = pdf_fonts.unicode_font()
    regular, bold = fonts if fonts else ("Helvetica", "Helvetica-Bold")
    symbol = "₹" if fonts else "Rs."

    def money(value) -> str:
        return format_money(float(value), "IN", symbol, 2)

    earnings = earning_lines(data, line_items_coded)
    deductions = deduction_lines(data, line_items_coded, state)
    check_totals(earnings, deductions, data)
    gross, total_deductions, net = _d(data.get("salary")), _d(data.get("totalDeductions")), _d(data.get("netPay"))

    navy, orange, light, border, muted = (colors.HexColor(c) for c in (NAVY, ORANGE, LIGHT, BORDER, MUTED))

    def style(name, size=9, font=None, color=colors.black, align=0, leading=None):
        return ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=leading or size * 1.25,
                              textColor=color, alignment=align)

    s_text, s_bold = style("t"), style("b", font=bold)
    s_label, s_muted = style("l", 8.5, bold, navy), style("m", 8, color=muted)
    s_right, s_right_bold = style("r", align=TA_RIGHT), style("rb", font=bold, align=TA_RIGHT)
    s_white_h = style("wh", 10, bold, colors.white)

    def p(text, st=s_text):
        from xml.sax.saxutils import escape
        return Paragraph(escape(str(text if text not in (None, "") else "-")), st)

    width = A4[0] - 28 * mm
    story = []

    # A. masthead: logo (or the name) | title
    logo = _logo_image(logo_ref, 55 * mm, 16 * mm)
    left = logo if logo is not None else p(company_name, style("cn", 15, bold, navy))
    month_label = period_start.strftime("%B %Y").upper()
    title = [p("MONTHLY PAYSLIP", style("tt", 20, bold, navy, TA_RIGHT, 23)),
             p(f"INDIA · {month_label}", style("ts", 9.5, bold, muted, TA_RIGHT))]
    masthead = Table([[left, title]], colWidths=[width * 0.45, width * 0.55])
    masthead.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 2, orange),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [masthead, Spacer(1, 4 * mm)]

    # B. employer + pay context boxes
    # Without a logo the masthead already shows the name, so this block carries the address only.
    employer = ([p(company_name, style("en", 12, bold, navy))] if logo is not None else []) + \
        [p(company_address or "-", style("ea", 8.5, color=muted))]
    paid_value = _fmt_date(data.get("payDate")) if paid else "Pending"

    def box(label, value):
        return [p(label.upper(), style("bl", 7, bold, muted)), p(value, style("bv", 9.5, bold, navy))]

    boxes = Table([[box("Pay period", f"{period_start.strftime('%d')}–{_fmt_date(period_end)}"),
                    box("Issued", _fmt_date(issued_on or period_end)), box("Paid", paid_value)]],
                  colWidths=[(width * 0.6 - 6) / 3 * w for w in (1.25, 0.875, 0.875)])
    boxes.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("LINEAFTER", (0, 0), (1, 0), 0.5, border),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    context = Table([[employer, boxes]], colWidths=[width * 0.4, width * 0.6])
    context.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 0),
                                 ("RIGHTPADDING", (-1, 0), (-1, 0), 0)]))
    story += [context, Spacer(1, 5 * mm)]

    def section_bar(text):
        bar = Table([[p(text, s_white_h)]], colWidths=[width])
        bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        return bar

    # C. employee details
    cells = [("Name", data.get("employee")), ("Employee ID", data.get("employeeCode")),
             ("Designation", data.get("designation")), ("Department", data.get("department")),
             ("Date of joining", _fmt_date(data.get("dateOfJoining"))), ("Work location", state)]
    guardian = guardian_row(data.get("complianceFields"))
    if guardian:
        cells.append(guardian)
    cells += [("UAN", data.get("uan") or "Not provided"), ("PAN", data.get("pan")),
              ("Bank", data.get("bankName")), ("Bank account", _mask_account(data.get("bankAccount"))),
              ("Payment method", _payment_method())]
    if len(cells) % 2:
        cells.append(None)

    def pair(cell):
        return [p(cell[0], s_label), p(cell[1])] if cell else ["", ""]

    rows = [pair(cells[i]) + pair(cells[i + 1]) for i in range(0, len(cells), 2)]
    details = Table(rows, colWidths=[width * 0.17, width * 0.33, width * 0.17, width * 0.33])
    details.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, border), ("BACKGROUND", (0, 0), (0, -1), light),
                                 ("BACKGROUND", (2, 0), (2, -1), light), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [KeepTogether([section_bar("EMPLOYEE DETAILS"), details]), Spacer(1, 4 * mm)]

    # D. attendance
    first_box = ("Working days", data.get("totalWorkingDays")) if joining else ("Calendar days", (period_end - period_start).days + 1)
    hours = overtime_hours(data.get("overtimeCalculation"))
    strip_cells = [first_box, ("Paid days", data.get("payableDays")), ("LOP days", data.get("unpaidLeaveDays") or 0),
                   ("Overtime", f"{_days(hours)} h")]
    strip = Table([[p("ATTENDANCE SUMMARY", style("as", 8.5, bold, navy))]
                   + [[p(label.upper(), style("al", 7, bold, muted, 1)), p(_days(value) if label != "Overtime" else value,
                                                                            style("av", 13, bold, navy, 1, 15))]
                      for label, value in strip_cells]],
                  colWidths=[width * 0.2] + [width * 0.2] * 4)
    strip.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("LINEAFTER", (0, 0), (-2, 0), 0.5, border), ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story.append(strip)
    if joining:
        story.append(p(f"Joined {_fmt_date(joining.get('joiningDate'))}: pay is for the days worked from the joining date.", s_muted))
    story.append(Spacer(1, 4 * mm))

    # E + F. earnings | employee deductions, side by side; the header row repeats on a continuation page
    n = max(len(earnings), len(deductions))
    body = [[p("EARNINGS", s_white_h), "", "", p("EMPLOYEE DEDUCTIONS", s_white_h), ""]]
    for i in range(n):
        e = earnings[i] if i < len(earnings) else ("", None)
        d = deductions[i] if i < len(deductions) else ("", None)
        body.append([p(e[0]) if e[0] else "", p(money(e[1]), s_right) if e[1] is not None else "", "",
                     p(d[0]) if d[0] else "", p(money(d[1]), s_right) if d[1] is not None else ""])
    body.append([p("GROSS EARNINGS", s_bold), p(money(gross), s_right_bold), "",
                 p("TOTAL DEDUCTIONS", s_bold), p(money(total_deductions), s_right_bold)])
    lines = Table(body, colWidths=[width * 0.3, width * 0.17, width * 0.06, width * 0.3, width * 0.17], repeatRows=1)
    lines.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (1, 0), navy), ("BACKGROUND", (3, 0), (4, 0), navy), ("SPAN", (0, 0), (1, 0)), ("SPAN", (3, 0), (4, 0)),
        ("LINEBELOW", (0, 1), (1, -2), 0.3, border), ("LINEBELOW", (3, 1), (4, -2), 0.3, border),
        ("BACKGROUND", (0, -1), (1, -1), light), ("BACKGROUND", (3, -1), (4, -1), light),
        ("LINEABOVE", (0, -1), (1, -1), 0.8, navy), ("LINEABOVE", (3, -1), (4, -1), 0.8, navy),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story += [lines, Spacer(1, 5 * mm)]

    # G. net pay
    net_bar = Table([[[p("NET PAY", style("np", 18, bold, colors.white, leading=20)),
                       p("Gross earnings − employee deductions", style("ns", 8.5, color=colors.white))],
                      p(money(net), style("na", 22, bold, orange, TA_RIGHT, 25))]], colWidths=[width * 0.5, width * 0.5])
    net_bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    words = Table([[p(f"In words: {amount_in_words(net)}", style("w", 9.5, bold, navy))]], colWidths=[width])
    words.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("LINEBEFORE", (0, 0), (0, 0), 3, orange)]))
    story += [KeepTogether([net_bar, Spacer(1, 2 * mm), words]), Spacer(1, 5 * mm)]

    # H. employer contributions (only when there are any)
    employer_rows = employer_lines(data)
    if employer_rows:
        head = Table([[p("EMPLOYER CONTRIBUTIONS — NOT DEDUCTED FROM NET PAY", style("eh", 9.5, bold, navy))]], colWidths=[width])
        head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light)]))
        rows = [[p(label, s_bold), p(money(amount), s_right_bold)] for label, amount in employer_rows]
        rows.append([p("Employer costs are not employee earnings.", s_muted), ""])
        table = Table(rows, colWidths=[width * 0.7, width * 0.3])
        table.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -2), 0.3, border), ("BOX", (0, 0), (-1, -1), 0.4, border)]))
        story.append(KeepTogether([head, table]))

    # I. footer on every page
    generated = (generated_at or datetime.now(timezone.utc)).strftime("%d %b %Y %H:%M UTC")
    reference = data.get("payslipNumber") or f"PS-{data.get('id')}"

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(orange)
        canvas.setLineWidth(1)
        canvas.line(14 * mm, 16 * mm, A4[0] - 14 * mm, 16 * mm)
        canvas.setFont(regular, 7.5)
        canvas.setFillColor(muted)
        canvas.drawCentredString(A4[0] / 2, 11.5 * mm, f"Issued by {company_name} · Powered by Zoiko Payroll")
        canvas.drawCentredString(A4[0] / 2, 7.5 * mm, f"Generated {generated} · Payslip {reference} · Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=20 * mm,
                            title=f"Payslip {month_label.title()} - {data.get('employee') or ''}", author=company_name)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _payment_method() -> str:
    from app.modules.payroll import bank_routing
    return bank_routing.payslip_payment_mode_text("IN")
