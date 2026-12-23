"""Belgian payslip PDF (ZP-BE-ENG-001 spec §11; Block H1).

Every Belgian payslip PDF (download, run ZIP, payslip e-mail) is produced here and nowhere else:

  * the content is the payslip's frozen ``be_calculation_snapshot`` (bases, employee lines, net, employer
    composition, obligations, sector fields, document version) plus the payslip's own stored earnings,
    total deductions and net pay. Nothing is computed here except the sum check of the printed lines;
  * the layout is the standard Zoiko payslip (navy header, employee details grid, Earnings with gross pay,
    Deductions with the total, the net-pay box), so a Belgian payslip reads like every other country's.
    The Belgian-only sections (employer contributions, bases, obligations) follow below it (Bug 12, 2026-12-16);
  * only the deducted lines are in Deductions: employee ONSS after the social work bonus, and the professional
    withholding (the fiscal work bonus is already inside it). The reductions are shown as notes, never as
    extra deduction rows, so the Deductions lines add up to the stored total deductions;
  * the NISS / BIS is printed only as the snapshot's masked form; a value carrying any digit is never
    printed (a second guard behind the engine's own masking). The bank account is masked too;
  * a DEMO payslip (DEMO pack version, or an organisation on BE_DEMO_ORG_IDS) carries the
    "DEMO — NOT FOR PAYROLL" watermark on every page (free-trial workspaces carry no watermark);
  * a Belgian payslip without a snapshot is refused with a clear message — never a generic layout.

Payslip templates (main's PR #158) never apply to Belgium: payslip_template_service refuses a BE scope and
refuses to render a Belgian payslip, so the template / xhtml2pdf path cannot emit an unmarked Belgian PDF.
"""
from __future__ import annotations

import io
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import HTTPException, status

from app.modules.payroll import belgium_demo

BE_PAYSLIP_PDF_NO_SNAPSHOT = "BE_PAYSLIP_NO_SNAPSHOT"
BE_TEMPLATE_REFUSAL = ("Belgian payslips use the Belgian statutory payslip layout (spec §11: masked NISS, "
                       "DEMO watermark); organisation payslip templates do not apply to Belgium.")
_DIGIT = re.compile(r"\d")
_CENT = Decimal("0.01")
_HALF_CENT = Decimal("0.005")


def be_is_belgian_payslip(item, data: Optional[dict] = None) -> bool:
    country = (getattr(item, "country_code", None) or (data or {}).get("country") or "").strip().upper()
    return country == "BE"


def be_masked_identifier(snapshot: dict) -> str:
    value = str((snapshot or {}).get("identifierMasked") or "").strip()
    if not value or _DIGIT.search(value):
        return "held in the identifier vault (not printed)"
    return value


def be_payslip_is_demo(snapshot: dict, organization_id) -> bool:
    return belgium_demo.be_snapshot_is_demo(snapshot) or belgium_demo.be_is_demo_org(organization_id)


# Block L2: the header / section / net-pay labels and their nl / fr / de content keys (D10) — the same keys as the
# on-screen view (frontend bePayslipLines.js BE_PAYSLIP_LABELS); tests/test_belgium_payslip_labels.py pins the match.
BE_PAYSLIP_LABEL_KEYS = {
    "Payslip": "be.payslip.header",
    "Bases": "be.payslip.section.bases",
    "Employee contributions and withholding": "be.payslip.section.employee",
    "Net pay": "be.payslip.net",
    "Employer contributions (not deducted)": "be.payslip.section.employer",
    "Obligations": "be.payslip.section.obligations",
}

# Plain words for the snapshot's base keys (the same words as bePayslipLines.js BE_BASE_LABELS); an unknown key
# falls back to its own name in lower case.
BE_BASE_LABELS = {
    "HOLIDAY_BASE": "Holiday pay base",
    "ONSS_EMPLOYEE": "Employee ONSS base",
    "ONSS_EMPLOYER": "Employer ONSS base",
    "SECTOR_MIN_WAGE": "Sector minimum wage",
    "WITHHOLDING_REGULAR": "Taxable pay for withholding (after employee ONSS)",
}
_EMPLOYER_LABELS = {
    "BASE": "Employer ONSS — base",
    "WAGE_MODERATION": "Employer ONSS — special (wage moderation)",
    "SPECIAL_160": "Employer ONSS — special (workforce test)",
}
_OBLIGATION_LABELS = {
    "HOLIDAY_FUND_QUARTERLY": "Holiday fund contribution — holiday (manual workers)",
    "HOLIDAY_FUND_ANNUAL_DEBIT": "Holiday fund annual debit — holiday",
}


def _plain(name) -> str:
    return str(name).lower().replace("_", " ")


def _d(value) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal(0)
    except Exception:
        return Decimal(0)


def _q(value) -> Decimal:
    return _d(value).quantize(_CENT, rounding=ROUND_HALF_UP)


def _eur(value) -> str:
    """Belgium's way of writing money ("€ 1.234,56"), the same as the on-screen payslip and the run review (money_format.py)."""
    from app.modules.payroll.money_format import format_money
    return format_money(_q(value), "BE", "\u20ac", 2)


def _is_zero(amount) -> bool:
    return amount in (None, "") or str(amount).strip() in ("0", "0.00", "0.0") or _d(amount) == 0


def be_payslip_sections(snapshot: dict) -> list:
    """(title, [(label, amount)]) — the same split as the on-screen view (bePayslipLines.js)."""
    s = snapshot or {}

    def rows(pairs):
        return [(label, amount) for label, amount in pairs if not _is_zero(amount)]

    employee = [("Employee ONSS — base", s.get("be_onss_employee")),
                ("Social work bonus — reduction", s.get("be_social_work_bonus")),
                ("Employee ONSS after reduction", s.get("be_employee_total")),
                ("Professional withholding — regular", s.get("be_withholding_regular")),
                ("Fiscal work bonus — reduction (already in the withholding)", s.get("be_fiscal_work_bonus"))]
    for group, line in sorted((s.get("be_withholding_exceptional") or {}).items()):
        employee.append((f"Professional withholding — exceptional ({_plain(group)})", (line or {}).get("withholding")))
    employer = [(_EMPLOYER_LABELS.get(name) or f"Employer ONSS — {_plain(name)}", amount)
                for name, amount in sorted((s.get("be_onss_employer") or {}).items())]
    employer += [(f"Employer fund — {_plain(name)}", amount) for name, amount in sorted((s.get("be_funds") or {}).items())]
    employer.append(("Occupational pension — special", s.get("be_pension_special")))
    employer.append(("Employer total", s.get("be_employer_total")))
    return [
        ("Bases", rows((BE_BASE_LABELS.get(name) or _plain(name), amount)
                       for name, amount in sorted((s.get("bases") or {}).items()))),
        ("Employee contributions and withholding", rows(employee)),
        ("Net pay", rows([("Net pay", s.get("be_net"))])),
        ("Employer contributions (not deducted)", rows(employer)),
        ("Obligations", rows((_OBLIGATION_LABELS.get(name) or _plain(name), amount)
                             for name, amount in sorted((s.get("obligationDeltas") or {}).items()))),
    ]


def be_deduction_rows(snapshot: dict, total_deductions, attendance_deduction=None) -> list:
    """The deducted lines only, as (label, note, amount): employee ONSS after the social work bonus and the
    professional withholding (the fiscal work bonus is already in it), with the reductions as notes. Any
    unpaid-leave line, then any remainder to the stored total deductions ("Other deductions"), so the rows
    always add up to the total printed under them."""
    s = snapshot or {}
    rows = []
    onss, social, employee_total = s.get("be_onss_employee"), s.get("be_social_work_bonus"), s.get("be_employee_total")
    if not _is_zero(employee_total):
        note = f"Employee ONSS {_eur(onss)} less social work bonus {_eur(social)}" if not _is_zero(social) else \
            "Employee social security (ONSS)"
        rows.append(("Employee ONSS (after social work bonus)", note, _q(employee_total)))
    if not _is_zero(s.get("be_withholding")):
        parts = []
        if not _is_zero(s.get("be_withholding_regular")):
            regular = f"Regular {_eur(s.get('be_withholding_regular'))}"
            if not _is_zero(s.get("be_fiscal_work_bonus")):
                regular += f" (fiscal work bonus {_eur(s.get('be_fiscal_work_bonus'))} already deducted)"
            parts.append(regular)
        for group, line in sorted((s.get("be_withholding_exceptional") or {}).items()):
            if not _is_zero((line or {}).get("withholding")):
                parts.append(f"exceptional ({_plain(group)}) {_eur((line or {}).get('withholding'))}")
        rows.append(("Professional withholding", "; ".join(parts), _q(s.get("be_withholding"))))
    if not _is_zero(attendance_deduction):
        rows.append(("Unpaid leave deduction", "", _q(attendance_deduction)))
    rest = _q(total_deductions) - sum((amount for _label, _note, amount in rows), Decimal(0))
    if abs(rest) > _HALF_CENT:
        rows.append(("Other deductions", "", rest))
    return rows


def _mask_account(value) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text if len(text) <= 4 else "X" * (len(text) - 4) + text[-4:]


def be_payslip_pdf_bytes(data: dict, item, run, company_name: str, company_address: str,
                         organization_id) -> bytes:
    """The Belgian payslip PDF in the standard payslip layout, or 409 BE_PAYSLIP_NO_SNAPSHOT."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    from app.modules.payroll.service import _draw_evaluation_watermark, payslip_line_items

    snapshot = {k: v for k, v in (getattr(item, "be_calculation_snapshot", None) or {}).items()
                if k != "frozenContext"}
    if not snapshot:
        from app.modules.payroll.belgium_observability import be_log_event

        be_log_event("be.payslip.pdf_refused", code=BE_PAYSLIP_PDF_NO_SNAPSHOT,
                     organization_id=getattr(item, "organization_id", None), payslip_id=getattr(item, "id", None),
                     employee_id=getattr(item, "employee_id", None))
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "code": BE_PAYSLIP_PDF_NO_SNAPSHOT,
            "message": "This Belgian payslip has no frozen Belgian calculation, so no PDF is produced "
                       "(a generic layout would omit the §11 content). Recalculate the run."})
    demo = be_payslip_is_demo(snapshot, organization_id)
    data = data or {}
    sector = snapshot.get("sector") or {}

    navy = colors.HexColor("#1e3a8a")
    grey = colors.HexColor("#6B7280")
    line = colors.HexColor("#D1D5DB")
    shade = colors.HexColor("#F3F4F6")
    green = colors.HexColor("#ECFDF5")
    base = ParagraphStyle("be_b", fontName="Helvetica", fontSize=9, leading=12)
    bold = ParagraphStyle("be_bb", parent=base, fontName="Helvetica-Bold")
    small = ParagraphStyle("be_s", parent=base, fontSize=8, textColor=grey, leading=10)
    heading = ParagraphStyle("be_h", parent=base, fontName="Helvetica-Bold", fontSize=10, leading=13,
                             spaceBefore=6, spaceAfter=3)
    right = ParagraphStyle("be_r", parent=base, alignment=2)
    right_b = ParagraphStyle("be_rb", parent=right, fontName="Helvetica-Bold")
    white_b = ParagraphStyle("be_wb", parent=bold, textColor=colors.white)
    white_r = ParagraphStyle("be_wr", parent=right_b, textColor=colors.white)
    title_style = ParagraphStyle("be_t", parent=white_b, fontSize=14, leading=17)
    address_style = ParagraphStyle("be_a", parent=base, textColor=colors.white)

    def P(text, style=base):
        return Paragraph(escape(str(text if text is not None else "")), style)

    story = []
    if demo:
        story += [P(belgium_demo.DEMO_LABEL, heading)]
    head = Table([[P(company_name or "Company", title_style)], [P(company_address or "", address_style)]],
                 colWidths=[182 * mm])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    period_label = data.get("period") or getattr(run, "period_label", None) or ""
    pay_date = data.get("payDate") or getattr(run, "pay_date", None) or ""
    story += [head, Spacer(1, 4), P(f"PAYSLIP  -  {period_label}", heading),
              P(f"Pay date: {str(pay_date)[:10]}"), Spacer(1, 4)]

    start, end = getattr(run, "period_start", None), getattr(run, "period_end", None)
    cells = [
        ("Employee", data.get("employee") or getattr(item, "employee_name", None)),
        ("Employee ID", data.get("employeeCode")),
        ("Department", data.get("department")),
        ("Designation", data.get("designation")),
        ("Payslip no.", data.get("payslipNumber") or getattr(item, "payslip_number", None)),
        ("Pay period", f"{start} to {end}" if start and end else None),
        ("Date of joining", str(data.get("dateOfJoining") or "")[:10] or None),
        ("NISS / BIS", be_masked_identifier(snapshot)),
        ("Joint committee", sector.get("jointCommittee")),
        ("Sub-committee", sector.get("subCommittee")),
        ("Function class", sector.get("functionClass")),
        ("Employment line", snapshot.get("employmentLine")),
        ("Bank", data.get("bankName")),
        ("Account no.", _mask_account(data.get("bankAccount"))),
    ]
    cells = [(label, value) for label, value in cells if value not in (None, "", "-")]
    rows = []
    for i in range(0, len(cells), 2):
        pair = cells[i:i + 2] + [("", "")] * (2 - len(cells[i:i + 2]))
        rows.append([P(pair[0][0], bold), P(pair[0][1]), P(pair[1][0], bold) if pair[1][0] else "",
                     P(pair[1][1]) if pair[1][0] else ""])
    details = Table(rows, colWidths=[32 * mm, 59 * mm, 32 * mm, 59 * mm])
    details.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line)]))
    story += [details]

    def grid(head_cells, body, total_row=None, widths=None):
        rows_ = [[P(x, white_b if i == 0 else white_r) for i, x in enumerate(head_cells)]] + body
        rows_ += [total_row] if total_row else []
        table = Table(rows_, colWidths=widths, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.3, line),
                 ("VALIGN", (0, 0), (-1, -1), "TOP")]
        if total_row:
            style.append(("BACKGROUND", (0, -1), (-1, -1), shade))
        table.setStyle(TableStyle(style))
        return table

    earnings, _generic_deductions = payslip_line_items(dict(data), "BE")
    earnings = [(label, amount) for label, amount in earnings if not _is_zero(amount)]
    gross = data.get("salary") if data.get("salary") is not None else getattr(item, "gross_salary", None)
    story += [P("Earnings", heading),
              grid(["Description", "Amount"], [[P(label), P(_eur(amount), right)] for label, amount in earnings],
                   [P("Gross pay", bold), P(_eur(gross), right_b)], [140 * mm, 42 * mm])]

    total_deductions = getattr(item, "total_deductions", None)
    if total_deductions is None:
        total_deductions = data.get("totalDeductions")
    deductions = be_deduction_rows(snapshot, total_deductions, data.get("attendanceDeduction"))
    story += [P("Employee contributions and withholding", heading)]
    if deductions:
        body = [[P(label), P(note, small), P(_eur(amount), right)] for label, note, amount in deductions]
        story += [grid(["Deduction", "Details", "Amount"], body,
                       [P("Total deductions", bold), "", P(_eur(total_deductions), right_b)],
                       [70 * mm, 70 * mm, 42 * mm])]
    else:
        story += [P("No deductions")]

    net = getattr(item, "net_pay", None)
    net = net if net is not None else snapshot.get("be_net")
    net_box = Table([[P("Net pay", bold), P(_eur(net), right_b)]], colWidths=[140 * mm, 42 * mm])
    net_box.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line), ("BACKGROUND", (0, 0), (-1, -1), green)]))
    story += [Spacer(1, 4), net_box]

    sections = dict(be_payslip_sections(snapshot))
    for title in ("Employer contributions (not deducted)", "Bases", "Obligations"):
        lines = sections.get(title) or []
        if not lines:
            continue
        body = [[P(label, bold if label == "Employer total" else base),
                 P(_eur(amount), right_b if label == "Employer total" else right)] for label, amount in lines]
        story += [P(title, heading), grid(["Description", "Amount"], body, None, [140 * mm, 42 * mm])]

    story += [Spacer(1, 6),
              P(f"Belgian payslip (spec §11) - document version {snapshot.get('documentVersion') or '-'}. "
                "Employer contributions and obligations are paid by the employer and are not deducted from your pay. "
                "Computer-generated payslip.", small)]

    def stamp(canvas, doc):
        width, height = A4
        if demo:
            _draw_evaluation_watermark(canvas, width, height, text=belgium_demo.DEMO_LABEL)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title="Belgian payslip (DEMO)" if demo else "Belgian payslip",
                            author="Zoiko Payroll")
    doc.build(story, onFirstPage=stamp, onLaterPages=stamp)
    return buf.getvalue()
