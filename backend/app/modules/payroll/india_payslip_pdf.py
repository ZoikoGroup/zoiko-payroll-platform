"""India payslip PDF (ZP-IN-PSL-001, 2026-12-31; exact reference layout 2026-12-31): the employer's wage slip, zones A-I.

A  masthead: the organisation's uploaded logo, or (no logo / SVG / unreadable upload) a navy badge with the company's
   initials and the company name on one line; a grey divider; "MONTHLY PAYSLIP" over "INDIA · <MONTH YEAR>"; an orange rule
B  employer (name + registered address) and three rounded boxes: PAY PERIOD, ISSUED, PAID (the pay date once the run is
   paid / closed, else "Pending")
C  employee details, ten fields: Name, Employee ID, Designation, Department, Joined, Work location, the guardian
   ("Father's name" ... or "Parent / spouse"), UAN, Bank account (masked), Payment method; empty -> "Not provided"
D  attendance: calendar (a mid-month joiner: working) days, paid days, LOP days, overtime hours
E  earnings: Basic pay, House rent allowance, Special allowance, Dearness allowance, Overtime pay always (0.00 when none),
   then every other stored line, then GROSS EARNINGS
F  employee deductions: Provident fund (EPF), Professional tax (with its state), Income tax (TDS), Employee State Insurance,
   Other deductions always, then every other stored line (LOP ...), then TOTAL DEDUCTIONS
G  net pay band and the amount in words
H  employer contributions, not deducted from net pay (only the ones that apply)
I  footer: "Issued by <employer> · Detailed statutory wage-slip data available in secure employee record · Powered by
   [Zoiko Payroll logo]", generated time, payslip reference, page

The layout only reads the stored payslip (service._serialize_payslip, the same figures as the screen); nothing is
calculated here. Before drawing, the lines must add up to the stored gross, total deductions and net pay; if they do not,
the PDF is refused (IndiaPayslipMismatch), never adjusted to fit.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
NAVY = "#0B2545"
ORANGE = "#E8712B"
LIGHT = "#EEF3FA"
BORDER = "#D5DEEA"
MUTED = "#5B6B7F"
PEACH = "#FDEEE3"                     # employer contribution amounts
# A JPEG (flattened on white): reportlab embeds JPEG bytes as they are, while a PNG is re-compressed with the host's zlib, which made the
# PDF bytes differ between Windows and the Linux CI / production image.
POWERED_BY_LOGO = Path(__file__).resolve().parents[2] / "email_assets" / "zoikopayroll-logo-footer.jpg"

# Earnings every India payslip shows, even at 0.00 (zone E), in this order; anything else follows.
_FIXED_EARNINGS = (("basic", "Basic pay"), ("hra", "House rent allowance"), ("special", "Special allowance"),
                   ("da", "Dearness allowance"), ("overtime", "Overtime pay"))
# Deductions every India payslip shows, even at 0.00 (zone F), in this order; anything else follows.
_REQUIRED_DEDUCTIONS = (("pf", "Provident fund (EPF)"), ("professional_tax", "Professional tax"),
                        ("tds", "Income tax (TDS)"), ("esi", "Employee State Insurance"),
                        ("other_deductions", "Other deductions"))
NOT_PROVIDED = "Not provided"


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
    """("Father's name", "Rajesh Mehta") from the employee's guardian fields, or None when either is missing."""
    cf = compliance_fields or {}
    name = str(cf.get("guardian_name") or "").strip()
    relationship = str(cf.get("guardian_relationship") or "").strip()
    if not name or not relationship:
        return None
    return (f"{relationship}'s name", name)


def initials(company_name: Optional[str]) -> str:
    """The badge letters when no logo is uploaded: the first letter of the first two words ("Tester-India 2" -> "TI",
    "Zoiko Industries Ltd" -> "ZI"); words that start with a digit are used only when there is no other word."""
    words = [w for w in re.split(r"[\W_]+", company_name or "") if w]
    lettered = [w for w in words if w[0].isalpha()] or words
    return "".join(w[0] for w in lettered[:2]).upper() or "?"


def fit_line(text: str, font: str, max_width: float, size: float, smallest: float):
    """(text, size) so `text` fits on one line of `max_width` points: the size shrinks to `smallest`, then the text is cut
    with "…". Never wraps."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    text = str(text or "").strip()
    while size > smallest and stringWidth(text, font, size) > max_width:
        size -= 0.5
    if stringWidth(text, font, size) <= max_width:
        return text, size
    while text and stringWidth(text + "…", font, size) > max_width:
        text = text[:-1]
    return text.rstrip() + "…", size


def _fmt_date(value) -> str:
    if not value:
        return NOT_PROVIDED
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    return value.strftime("%d %b %Y")


def pay_period_text(start: date, end: date) -> str:
    """"01–30 Nov 2026"; across months "15 Oct–14 Nov 2026"; across years "15 Dec 2026–14 Jan 2027"."""
    if (start.year, start.month) == (end.year, end.month):
        return f"{start:%d}–{end:%d %b %Y}"
    if start.year == end.year:
        return f"{start:%d %b}–{end:%d %b %Y}"
    return f"{start:%d %b %Y}–{end:%d %b %Y}"


def _mask_account(account) -> str:
    text = str(account or "").strip()
    if not text:
        return NOT_PROVIDED
    return f"Ending {text[-4:]}" if len(text) > 4 else text


def _days(value) -> str:
    if value is None or value == "":
        return "0"
    number = Decimal(str(value))
    return f"{number.normalize():f}" if number != number.to_integral_value() else str(int(number))


def overtime_hours(facts: Optional[dict]) -> Decimal:
    """Overtime hours of this period from the stored overtime calculation (0 when none)."""
    total = Decimal("0")
    for line in (facts or {}).get("lines") or []:
        if not line.get("period"):
            total += Decimal(str(line.get("hours") or 0))
    return total


def _is_dearness(code: str, label: str) -> bool:
    return code in ("da", "allowance_da", "allowance_dearness", "allowance_dearness_allowance") or \
        str(label or "").strip().lower().startswith("dearness")


def earning_lines(data: dict, line_items_coded) -> list:
    """[(label, amount)]: Basic pay, House rent allowance, Special allowance, Dearness allowance and Overtime pay always
    (0.00 when none), then every other stored line (named allowances, additional pay) under its own label."""
    earnings, _ = line_items_coded(data, "IN")
    fixed, others = {}, []
    for code, label, amount in earnings:
        key = "da" if _is_dearness(code, label) else code
        if key in dict(_FIXED_EARNINGS) and key not in fixed:
            fixed[key] = _d(amount)
        else:
            others.append((label, _d(amount)))
    return [(label, fixed.get(key, Decimal("0.00"))) for key, label in _FIXED_EARNINGS] + others


def deduction_lines(data: dict, line_items_coded, state: Optional[str]) -> list:
    """[(label, amount)]: Provident fund (EPF), Professional tax (with its state), Income tax (TDS), Employee State Insurance
    and Other deductions always (0.00 when none), then every other stored line (LOP, LWF, ...)."""
    _, deductions = line_items_coded(data, "IN")
    by_code, others = {}, []
    for code, label, amount in deductions:
        if code in dict(_REQUIRED_DEDUCTIONS) and code not in by_code:
            by_code[code] = _d(amount)
        else:
            others.append((label, _d(amount)))
    rows = []
    for code, label in _REQUIRED_DEDUCTIONS:
        if code == "professional_tax" and state:
            label = f"Professional tax — {state}"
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


# ── small vector drawings: the initials badge and the section icons (no image files) ───────────────────────────────
def _flowables():
    """The badge and icon flowable classes (built on first use so reportlab is imported only when a PDF is drawn)."""
    from reportlab.lib import colors
    from reportlab.platypus import Flowable

    class Badge(Flowable):
        """A navy rounded square with the company's initials in white: the logo spot when no logo is uploaded."""

        def __init__(self, text, size, font, fill):
            super().__init__()
            self.text, self.size, self.font, self.fill = text, size, font, fill
            self.width = self.height = size

        def draw(self):
            c, s = self.canv, self.size
            c.setFillColor(self.fill)
            c.roundRect(0, 0, s, s, s * 0.18, stroke=0, fill=1)
            c.setFillColor(colors.white)
            font_size = s * (0.42 if len(self.text) > 1 else 0.5)
            c.setFont(self.font, font_size)
            c.drawCentredString(s / 2, s / 2 - font_size * 0.35, self.text)

    class Icon(Flowable):
        """A small line icon: calendar, person, clock, wallet, shield, people."""

        def __init__(self, kind, size, color):
            super().__init__()
            self.kind, self.size, self.color = kind, size, color
            self.width = self.height = size

        def draw(self):
            c, s = self.canv, self.size
            c.saveState()
            c.setStrokeColor(self.color)
            c.setFillColor(self.color)
            c.setLineWidth(max(0.7, s * 0.08))
            c.setLineCap(1)
            c.setLineJoin(1)
            k = self.kind
            if k == "calendar":
                c.roundRect(s * 0.1, s * 0.08, s * 0.8, s * 0.72, s * 0.1, stroke=1, fill=0)
                c.line(s * 0.1, s * 0.58, s * 0.9, s * 0.58)
                c.line(s * 0.32, s * 0.7, s * 0.32, s * 0.92)
                c.line(s * 0.68, s * 0.7, s * 0.68, s * 0.92)
            elif k == "person":
                c.circle(s * 0.5, s * 0.68, s * 0.18, stroke=1, fill=0)
                path = c.beginPath()
                path.moveTo(s * 0.16, s * 0.08)
                path.curveTo(s * 0.16, s * 0.5, s * 0.84, s * 0.5, s * 0.84, s * 0.08)
                c.drawPath(path, stroke=1, fill=0)
            elif k == "people":
                for x, r in ((0.36, 0.15), (0.7, 0.12)):
                    c.circle(s * x, s * 0.66, s * r, stroke=1, fill=0)
                path = c.beginPath()
                path.moveTo(s * 0.06, s * 0.1)
                path.curveTo(s * 0.06, s * 0.48, s * 0.66, s * 0.48, s * 0.66, s * 0.1)
                c.drawPath(path, stroke=1, fill=0)
                path = c.beginPath()
                path.moveTo(s * 0.62, s * 0.42)
                path.curveTo(s * 0.86, s * 0.48, s * 0.96, s * 0.32, s * 0.96, s * 0.1)
                c.drawPath(path, stroke=1, fill=0)
            elif k == "clock":
                c.circle(s * 0.5, s * 0.5, s * 0.4, stroke=1, fill=0)
                c.line(s * 0.5, s * 0.5, s * 0.5, s * 0.76)
                c.line(s * 0.5, s * 0.5, s * 0.68, s * 0.4)
            elif k == "wallet":
                c.roundRect(s * 0.08, s * 0.14, s * 0.84, s * 0.62, s * 0.1, stroke=1, fill=0)
                c.line(s * 0.2, s * 0.86, s * 0.78, s * 0.86)
                c.roundRect(s * 0.6, s * 0.34, s * 0.32, s * 0.22, s * 0.06, stroke=1, fill=0)
                c.circle(s * 0.72, s * 0.45, s * 0.03, stroke=0, fill=1)
            elif k == "shield":
                path = c.beginPath()
                path.moveTo(s * 0.5, s * 0.94)
                path.lineTo(s * 0.86, s * 0.8)
                path.curveTo(s * 0.86, s * 0.42, s * 0.72, s * 0.2, s * 0.5, s * 0.06)
                path.curveTo(s * 0.28, s * 0.2, s * 0.14, s * 0.42, s * 0.14, s * 0.8)
                path.close()
                c.drawPath(path, stroke=1, fill=0)
                c.line(s * 0.34, s * 0.5, s * 0.46, s * 0.38)
                c.line(s * 0.46, s * 0.38, s * 0.66, s * 0.62)
            c.restoreState()

    return Badge, Icon


# ── the document ────────────────────────────────────────────────────────────────────────────────────────────────────
def render(data: dict, *, period_start: date, period_end: date, company_name: str, company_address: str,
           state: Optional[str], logo_ref: Optional[str], paid: bool, joining: Optional[dict],
           line_items_coded, issued_on=None, generated_at: Optional[datetime] = None) -> bytes:
    """The India payslip PDF bytes. `paid`: the run is paid / closed (the "Paid" box shows the credit date only then)."""
    from xml.sax.saxutils import escape

    from reportlab import rl_config
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.payroll import pdf_fonts
    from app.modules.payroll.money_format import format_money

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

    navy, orange, light, border, muted, peach = (colors.HexColor(c) for c in (NAVY, ORANGE, LIGHT, BORDER, MUTED, PEACH))
    Badge, Icon = _flowables()
    company_name = str(company_name or "").strip() or "Employer"

    def style(name, size=9, font=None, color=colors.black, align=0, leading=None):
        return ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=leading or size * 1.25,
                              textColor=color, alignment=align)

    s_text, s_bold = style("t", 8.8), style("b", 8.8, bold)
    s_label, s_value = style("l", 7.2, bold, muted), style("v", 9, bold, navy)
    s_right, s_right_bold = style("r", 8.8, align=TA_RIGHT), style("rb", 8.8, bold, align=TA_RIGHT)
    s_white_h = style("wh", 9.5, bold, colors.white)

    def p(text, st=s_text):
        return Paragraph(escape(str(text if text not in (None, "") else NOT_PROVIDED)), st)

    def tight(table, *extra):
        table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                   ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), *extra]))
        return table

    def with_icon(kind, content, color, size=3.6 * mm, gap=2 * mm, content_width=None):
        """An icon followed by its text (a Paragraph or a list of them)."""
        return tight(Table([[Icon(kind, size, color), content]], colWidths=[size + gap, content_width]))

    width = A4[0] - 28 * mm
    radius = 2.2 * mm
    story = []

    # A. masthead: logo, or the initials badge + the name on one line | divider | title; orange rule below
    left_width = width * 0.46
    logo = _logo_image(logo_ref, 55 * mm, 16 * mm)
    if logo is not None:
        left = logo
    else:
        badge = 12 * mm
        name, size = fit_line(company_name, bold, left_width - badge - 6 * mm, 14, 8.5)
        left = tight(Table([[Badge(initials(company_name), badge, bold, navy),
                             Paragraph(escape(name), style("cn", size, bold, navy, leading=size * 1.15))]],
                           colWidths=[badge + 3 * mm, left_width - badge - 3 * mm]))
    month_label = period_start.strftime("%B %Y").upper()
    title = [p("MONTHLY PAYSLIP", style("tt", 18, bold, navy, leading=21)),
             p(f"INDIA · {month_label}", style("ts", 9, bold, muted, leading=12))]
    masthead = Table([[left, title]], colWidths=[left_width, width - left_width])
    masthead.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEAFTER", (0, 0), (0, 0), 0.8, border),
                                  ("LEFTPADDING", (0, 0), (0, 0), 0), ("LEFTPADDING", (1, 0), (1, 0), 5 * mm),
                                  ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    rule = Table([[""]], colWidths=[width], rowHeights=[0.1])
    rule.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 2, orange)]))
    story += [masthead, Spacer(1, 2.5 * mm), rule, Spacer(1, 4 * mm)]

    # B. employer (always: name + registered address) | PAY PERIOD, ISSUED, PAID boxes
    employer = [p(company_name, style("en", 11.5, bold, navy, leading=14)),
                p(company_address or "Registered address to be confirmed", style("ea", 8.2, color=muted, leading=10.5))]
    paid_value = _fmt_date(data.get("payDate")) if paid and data.get("payDate") else "Pending"
    box_widths = [width * 0.64 * w for w in (0.38, 0.31, 0.31)]

    def date_box(label, value, box_width):
        # The value stays on one line in any font (DejaVu on the server is wider than Arial): it shrinks to fit instead of wrapping.
        content_width = box_width - 3.6 * mm - 2 * mm - 6.5 * mm
        text, size = fit_line(value, bold, content_width, 8.8, 6.5)
        inner = with_icon("calendar", [p(label, style("bl", 6.8, bold, muted, leading=8.5)),
                                       Paragraph(escape(text), style("bv", size, bold, navy, leading=11))], navy,
                          content_width=content_width)
        cell = Table([[inner]], colWidths=[box_width - 3 * mm])
        cell.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, border), ("ROUNDEDCORNERS", [radius] * 4),
                                  ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                                  ("TOPPADDING", (0, 0), (-1, -1), 2.2 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm)]))
        return cell

    boxes = tight(Table([[date_box("PAY PERIOD", pay_period_text(period_start, period_end), box_widths[0]),
                          date_box("ISSUED", _fmt_date(issued_on or period_end), box_widths[1]),
                          date_box("PAID", paid_value, box_widths[2])]], colWidths=box_widths),
                  ("ALIGN", (0, 0), (-1, -1), "RIGHT"))
    context = tight(Table([[employer, boxes]], colWidths=[width * 0.36, width * 0.64]))
    story += [context, Spacer(1, 5 * mm)]

    def header_bar(kind, text, fill=None, text_style=None, icon_color=colors.white, corners=(radius, radius, 0, 0)):
        bar = Table([[with_icon(kind, p(text, text_style or s_white_h), icon_color, content_width=width - 20 * mm)]],
                    colWidths=[width])
        bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), fill or navy), ("ROUNDEDCORNERS", list(corners)),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm)]))
        return bar

    # C. employee details: ten fields in two columns; empty -> "Not provided"
    guardian = guardian_row(data.get("complianceFields")) or ("Parent / spouse", NOT_PROVIDED)
    left_cells = [("Name", data.get("employee")), ("Designation", data.get("designation")),
                  ("Joined", _fmt_date(data.get("dateOfJoining"))), guardian,
                  ("Bank account", _mask_account(data.get("bankAccount")))]
    right_cells = [("Employee ID", data.get("employeeCode")), ("Department", data.get("department")),
                   ("Work location", state), ("UAN", data.get("uan")), ("Payment method", _payment_method())]
    rows = [[p(a[0], s_label), p(a[1], s_value), p(b[0], s_label), p(b[1], s_value)] for a, b in zip(left_cells, right_cells)]
    details = Table(rows, colWidths=[width * 0.19, width * 0.31, width * 0.19, width * 0.31])
    details.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, border), ("ROUNDEDCORNERS", [0, 0, radius, radius]),
                                 ("LINEBELOW", (0, 0), (-1, -2), 0.4, border), ("LINEAFTER", (1, 0), (1, -1), 0.4, border),
                                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
                                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story += [KeepTogether([header_bar("person", "EMPLOYEE DETAILS"), details]), Spacer(1, 4 * mm)]

    # D. attendance: one rounded box
    first_box = ("WORKING DAYS", data.get("totalWorkingDays")) if joining else ("CALENDAR DAYS", (period_end - period_start).days + 1)
    hours = overtime_hours(data.get("overtimeCalculation"))
    strip_cells = [(first_box[0], _days(first_box[1])), ("PAID DAYS", _days(data.get("payableDays"))),
                   ("LOP DAYS", _days(data.get("unpaidLeaveDays") or 0)), ("OVERTIME", f"{_days(hours)} h")]
    cell_w = (width - width * 0.24) / 4
    strip = Table([[with_icon("clock", p("ATTENDANCE SUMMARY", style("as", 8.3, bold, navy, leading=10)), navy,
                              content_width=width * 0.24 - 10 * mm)]
                   + [[p(label, style("al", 6.8, bold, muted, TA_CENTER, 8.5)),
                       p(value, style("av", 12.5, bold, navy, TA_CENTER, 15))] for label, value in strip_cells]],
                  colWidths=[width * 0.24] + [cell_w] * 4)
    strip.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("ROUNDEDCORNERS", [radius] * 4),
                               ("BOX", (0, 0), (-1, -1), 0.6, border), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                               ("LINEAFTER", (0, 0), (-2, 0), 0.5, border), ("LEFTPADDING", (0, 0), (0, 0), 3 * mm),
                               ("TOPPADDING", (0, 0), (-1, -1), 2.2 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2 * mm)]))
    story += [strip, Spacer(1, 4 * mm)]

    # E + F. earnings | employee deductions, side by side; the header row repeats on a continuation page
    half = (width - 4 * mm) / 2
    col = [half * 0.64, half * 0.36]

    def column_head(kind, text):
        return with_icon(kind, p(text, s_white_h), colors.white, content_width=half - 12 * mm)

    n = max(len(earnings), len(deductions))
    body = [[column_head("wallet", "EARNINGS"), "", "", column_head("shield", "EMPLOYEE DEDUCTIONS"), ""]]
    for i in range(n):
        e = earnings[i] if i < len(earnings) else ("", None)
        d = deductions[i] if i < len(deductions) else ("", None)
        body.append([p(e[0]) if e[0] else "", p(money(e[1]), s_right) if e[1] is not None else "", "",
                     p(d[0]) if d[0] else "", p(money(d[1]), s_right) if d[1] is not None else ""])
    body.append([p("GROSS EARNINGS", style("ge", 8.8, bold, navy)), p(money(gross), style("gv", 9.2, bold, navy, TA_RIGHT)), "",
                 p("TOTAL DEDUCTIONS", style("td", 8.8, bold, navy)),
                 p(money(total_deductions), style("tv", 9.2, bold, navy, TA_RIGHT))])
    lines = Table(body, colWidths=[col[0], col[1], 4 * mm, col[0], col[1]], repeatRows=1)
    lines.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (1, 0), navy), ("BACKGROUND", (3, 0), (4, 0), navy), ("SPAN", (0, 0), (1, 0)), ("SPAN", (3, 0), (4, 0)),
        ("BOX", (0, 0), (1, -1), 0.6, border), ("BOX", (3, 0), (4, -1), 0.6, border),
        ("LINEBELOW", (0, 1), (1, -2), 0.3, border), ("LINEBELOW", (3, 1), (4, -2), 0.3, border),
        ("BACKGROUND", (0, -1), (1, -1), light), ("BACKGROUND", (3, -1), (4, -1), light),
        ("LINEABOVE", (0, -1), (1, -1), 0.8, navy), ("LINEABOVE", (3, -1), (4, -1), 0.8, navy),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("LEFTPADDING", (2, 0), (2, -1), 0), ("RIGHTPADDING", (2, 0), (2, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, 0), 2 * mm), ("BOTTOMPADDING", (0, 0), (-1, 0), 2 * mm),
    ]))
    story += [lines, Spacer(1, 5 * mm)]

    # G. net pay band (wallet icon, title, divider, amount in white) and the amount in words
    amount_text = money(net)
    amount_size = 22
    while amount_size > 14 and stringWidth(amount_text, bold, amount_size) > width * 0.42:
        amount_size -= 1
    net_bar = Table([[Icon("wallet", 7 * mm, colors.white),
                      [p("NET PAY", style("np", 15, bold, colors.white, leading=18)),
                       p("Gross earnings − employee deductions", style("ns", 8.2, color=colors.HexColor("#C9D6E8")))],
                      p(amount_text, style("na", amount_size, bold, colors.white, TA_RIGHT, amount_size * 1.15))]],
                    colWidths=[11 * mm, width * 0.5 - 11 * mm, width * 0.5])
    net_bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("ROUNDEDCORNERS", [radius] * 4),
                                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEAFTER", (1, 0), (1, 0), 0.8, colors.HexColor("#3A5373")),
                                 ("TOPPADDING", (0, 0), (-1, -1), 3.5 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5 * mm),
                                 ("LEFTPADDING", (0, 0), (0, 0), 4 * mm), ("RIGHTPADDING", (-1, 0), (-1, 0), 5 * mm)]))
    words = Table([[p(f"In words: {amount_in_words(net)}", style("w", 9, bold, navy))]], colWidths=[width])
    words.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("LINEBEFORE", (0, 0), (0, 0), 3, orange),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3.5 * mm), ("TOPPADDING", (0, 0), (-1, -1), 2.2 * mm),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * mm)]))
    story += [KeepTogether([net_bar, Spacer(1, 2 * mm), words]), Spacer(1, 5 * mm)]

    # H. employer contributions (only when there are any)
    employer_rows = employer_lines(data)
    if employer_rows:
        head = header_bar("people", "EMPLOYER CONTRIBUTIONS — NOT DEDUCTED FROM NET PAY", fill=light,
                          text_style=style("eh", 9, bold, navy), icon_color=navy)
        rows = [[p(label, s_bold), p(money(amount), s_right_bold)] for label, amount in employer_rows]
        rows.append([p("Employer costs are not employee earnings.", style("en2", 7.6, color=muted)), ""])
        table = Table(rows, colWidths=[width * 0.72, width * 0.28])
        table.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -3), 0.3, border), ("BOX", (0, 0), (-1, -1), 0.6, border),
                                   ("ROUNDEDCORNERS", [0, 0, radius, radius]), ("BACKGROUND", (1, 0), (1, -2), peach),
                                   ("SPAN", (0, -1), (-1, -1)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
                                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(KeepTogether([head, table]))

    # I. footer on every page: issued-by line with the Zoiko Payroll logo, then generated time, reference and page
    generated = (generated_at or datetime.now(timezone.utc)).strftime("%d %b %Y %H:%M UTC")
    reference = data.get("payslipNumber") or f"PS-{data.get('id')}"
    issuer, _ = fit_line(company_name, regular, 60 * mm, 7, 7)
    issued_text = f"Issued by {issuer} · Detailed statutory wage-slip data available in secure employee record · Powered by"
    logo_h = 3.6 * mm
    logo_w = logo_h * 606 / 216 if POWERED_BY_LOGO.is_file() else 0

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(orange)
        canvas.setLineWidth(1)
        canvas.line(14 * mm, 17 * mm, A4[0] - 14 * mm, 17 * mm)
        canvas.setFillColor(muted)
        size = 7
        while size > 5.5 and stringWidth(issued_text, regular, size) + logo_w + 2 > width:
            size -= 0.25
        canvas.setFont(regular, size)
        text_w = stringWidth(issued_text, regular, size)
        x = (A4[0] - (text_w + (logo_w + 1.5 * mm if logo_w else 0))) / 2
        canvas.drawString(x, 12 * mm, issued_text if logo_w else issued_text + " Zoiko Payroll")
        if logo_w:
            try:
                canvas.drawImage(str(POWERED_BY_LOGO), x + text_w + 1.5 * mm, 12 * mm - 1.1 * mm, logo_w, logo_h)
            except Exception:                      # the footer logo never blocks the payslip
                pass
        canvas.setFont(regular, 7)
        canvas.drawCentredString(A4[0] / 2, 7.5 * mm, f"Generated {generated} · Payslip {reference} · Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=21 * mm,
                            title=f"Payslip {month_label.title()} - {data.get('employee') or ''}", author=company_name)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _payment_method() -> str:
    from app.modules.payroll import bank_routing
    return bank_routing.payslip_payment_mode_text("IN") or NOT_PROVIDED
