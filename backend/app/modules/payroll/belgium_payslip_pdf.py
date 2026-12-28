"""Belgian payslip PDF (ZP-BE-ENG-001 spec §11; Block H1).

Every Belgian payslip PDF (download, run ZIP, payslip e-mail) goes through the checks here:

  * the content is the payslip's frozen ``be_calculation_snapshot`` (bases, employee lines, net, employer
    composition, obligations, sector fields, document version) plus the payslip's own stored earnings,
    total deductions and net pay. Nothing is computed here except the sum check of the printed lines;
  * page 1 is the standard payslip that every country prints (service.generate_payslip_pdf_bytes: employee
    details, earnings and deductions side by side, the summary, net pay in words, payment details); page 2 is
    draw_be_details_page: each deduction with its reductions, the employer contributions, the bases and the
    obligations (Bug 24, 2026-12-24; Bug 12 had kept a Belgian stacked layout);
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


def be_payslip_snapshot(item) -> dict:
    """The payslip's frozen Belgian calculation (without the frozen inputs), or 409 BE_PAYSLIP_NO_SNAPSHOT: a Belgian
    payslip without one is never printed (the §11 content would be missing)."""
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
    return snapshot


def be_identity_rows(snapshot: dict) -> list:
    """The Belgian cells of page 1's employee-details grid: the NISS / BIS (masked only), the joint committee and
    the employment line. Sub-committee and function class are on page 2."""
    sector = (snapshot or {}).get("sector") or {}
    return [("NISS / BIS", be_masked_identifier(snapshot)), ("Joint committee", sector.get("jointCommittee")),
            ("Employment line", (snapshot or {}).get("employmentLine"))]


def draw_be_details_page(c, snapshot: dict, data: dict, total_deductions, width: float, height: float,
                         demo: bool) -> None:
    """Bug 24 (2026-12-24): a Belgian payslip uses the standard payslip layout on page 1, like every other country
    (employee details, earnings, the deducted lines, net pay in words, payment). This draws page 2 on canvas `c` (the
    caller starts the page): each deduction with its reductions, the employer contributions (not deducted), the bases
    and the obligations, and the §11 footer. The DEMO watermark is on every page of a demo payslip."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Frame, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    from app.modules.payroll.service import _draw_evaluation_watermark

    data = data or {}
    navy = colors.HexColor("#1e3a8a")
    grey = colors.HexColor("#6B7280")
    line = colors.HexColor("#D1D5DB")
    shade = colors.HexColor("#F3F4F6")
    base = ParagraphStyle("be_b", fontName="Helvetica", fontSize=8.6, leading=10.8)
    bold = ParagraphStyle("be_bb", parent=base, fontName="Helvetica-Bold")
    small = ParagraphStyle("be_s", parent=base, fontSize=7.6, textColor=grey, leading=9.4)
    heading = ParagraphStyle("be_h", parent=base, fontName="Helvetica-Bold", fontSize=10, leading=12.5,
                             spaceBefore=6, spaceAfter=3)
    title = ParagraphStyle("be_t", parent=base, fontName="Helvetica-Bold", fontSize=12.5, leading=15)
    right = ParagraphStyle("be_r", parent=base, alignment=2)
    right_b = ParagraphStyle("be_rb", parent=right, fontName="Helvetica-Bold")
    white_b = ParagraphStyle("be_wb", parent=bold, textColor=colors.white)
    white_r = ParagraphStyle("be_wr", parent=right_b, textColor=colors.white)

    def P(text, style=base):
        return Paragraph(escape(str(text if text is not None else "")), style)

    def grid(head_cells, body, total_row=None, widths=None):
        rows = [[P(x, white_r if i == len(head_cells) - 1 else white_b) for i, x in enumerate(head_cells)]] + body
        rows += [total_row] if total_row else []
        table = Table(rows, colWidths=widths, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.3, line),
                 ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8)]
        if total_row:
            style.append(("BACKGROUND", (0, -1), (-1, -1), shade))
        table.setStyle(TableStyle(style))
        return table

    sector = (snapshot or {}).get("sector") or {}
    period = data.get("period") or ""
    story = [P("Belgium - payslip details", title),
             P(f"{data.get('employee') or ''}{' (' + str(data['employeeCode']) + ')' if data.get('employeeCode') else ''}"
               f"{'  -  ' + str(period) if period else ''}", small), Spacer(1, 3)]
    ident = [("Joint committee", sector.get("jointCommittee")), ("Sub-committee", sector.get("subCommittee")),
             ("Function class", sector.get("functionClass")), ("Employment line", (snapshot or {}).get("employmentLine"))]
    ident = [(label, value) for label, value in ident if value not in (None, "")]
    if ident:
        table = Table([[P(label, bold), P(value)] for label, value in ident], colWidths=[50 * mm, 132 * mm])
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line)]))
        story += [table]

    deductions = be_deduction_rows(snapshot, total_deductions, data.get("attendanceDeduction"))
    story += [P("Employee contributions and withholding", heading)]
    if deductions:
        story += [grid(["Deduction", "Details", "Amount"],
                       [[P(label), P(note, small), P(_eur(amount), right)] for label, note, amount in deductions],
                       [P("Total deductions", bold), "", P(_eur(total_deductions), right_b)],
                       [62 * mm, 82 * mm, 38 * mm])]
    else:
        story += [P("No deductions")]

    sections = dict(be_payslip_sections(snapshot))
    for section in ("Employer contributions (not deducted)", "Bases", "Obligations"):
        lines = sections.get(section) or []
        if not lines:
            continue
        body = [[P(label, bold if label == "Employer total" else base),
                 P(_eur(amount), right_b if label == "Employer total" else right)] for label, amount in lines]
        story += [P(section, heading), grid(["Description", "Amount"], body, None, [144 * mm, 38 * mm])]

    story += [Spacer(1, 6),
              P(f"Belgian payslip (spec §11) - document version {(snapshot or {}).get('documentVersion') or '-'}. "
                "Employer contributions and obligations are paid by the employer and are not deducted from your pay. "
                "Computer-generated payslip.", small)]

    def frame():
        return Frame(14 * mm, 10 * mm, width - 28 * mm, height - 20 * mm, leftPadding=0, rightPadding=0,
                     topPadding=0, bottomPadding=0)

    if demo:
        _draw_evaluation_watermark(c, width, height, text=belgium_demo.DEMO_LABEL)
    frame().addFromList(story, c)
    while story:                                    # a long payslip continues on the next page, never cut off
        c.showPage()
        if demo:
            _draw_evaluation_watermark(c, width, height, text=belgium_demo.DEMO_LABEL)
        frame().addFromList(story, c)
