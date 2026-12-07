"""France payslip PDF (bulletin de paie). A France payslip is not the generic Indian-style layout: it shows every employee contribution
line the France engine calculated (base, rate, amount), the PAS block, the three nets and the employer contributions, and it takes
its identity from the France employer profile / establishment.

Nothing is computed here. Every figure comes from the payslip's frozen `fr_calculation_snapshot` (written by the France engine at
generation time) and the serialized payslip; the labels are the ones the payroll service already uses for these families
(service._FR_EMPLOYEE_FAMILIES / _FR_EMPLOYER_FAMILIES). The one derived number is each line's displayed RATE: the snapshot stores
base and amount but not the rate, so the rate shown is amount / base (never typed in code).

`fr_payslip_view` returns None when the lines do not add up to the payslip's total deductions to the cent; the caller then keeps the
generic layout rather than print a statement that does not reconcile. Mandatory French mentions the repo does not store are listed in
`MENTIONS_NOT_STORED` (not faked on the document).
"""
from __future__ import annotations

import io
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

# French payslip mentions this platform does not store, so none is printed (a follow-up list, never a made-up value).
MENTIONS_NOT_STORED = (
    "NAF / APE code of the employer or establishment",
    "Collective agreement NAME for the IDCC (only the IDCC code is stored on the employer profile)",
    "Job classification / coefficient / level of the employee",
    "Hours actually worked and paid in the period (only the contractual monthly hours are stored)",
    "Paid-leave (conges payes) balance and days taken",
    "Year-to-date cumulative gross, net taxable and PAS (the engine keeps only the CSG / RGDU accumulators)",
    "Names and addresses of the social-contribution bodies (Urssaf, Agirc-Arrco, ...) per line",
    "Payment mode and bank name on the document (the IBAN is deliberately masked)",
    "Notice period / seniority bonuses and any employer-specific mention required by the collective agreement",
)

_TWO = Decimal("0.01")


def _d(value) -> Decimal:
    try:
        return Decimal(str(value)) if value not in (None, "") else Decimal("0")
    except Exception:
        return Decimal("0")


def _q(value) -> Decimal:
    return _d(value).quantize(_TWO, rounding=ROUND_HALF_UP)


# ── fr-FR formatting ────────────────────────────────────────────────────
_NBSP = " "


def fmt_eur(value) -> str:
    """4333.33 -> '4 333,33 €' (no-break space as the thousands separator and before the euro sign)."""
    text = f"{_q(value):,.2f}".replace(",", _NBSP).replace(".", ",")
    return f"{text}{_NBSP}€"


def fmt_num(value) -> str:
    """The same without the currency sign (table cells)."""
    return f"{_q(value):,.2f}".replace(",", _NBSP).replace(".", ",")


def fmt_pct(value) -> str:
    """6.9 -> '6,90 %'."""
    v = _d(value)
    shown = v.quantize(_TWO) if v == v.quantize(_TWO) else v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return f"{shown:f}".replace(".", ",") + f"{_NBSP}%"


def fmt_date_fr(value) -> str:
    if not value:
        return ""
    text = str(value)[:10]
    try:
        y, m, d = text.split("-")
        return f"{d}/{m}/{y}"
    except ValueError:
        return text


def _derived_rate(base, amount) -> Optional[Decimal]:
    """amount / base as a percentage, or None when the base is zero."""
    b = _d(base)
    if b == 0:
        return None
    return (_d(amount) / b * 100)


def _family_label(labels: dict, family: str) -> str:
    return labels.get(family) or family.replace("_", " ").title()


# ── view ────────────────────────────────────────────────────────────────

def fr_payslip_view(data: dict, snapshot: Optional[dict], *, profile: Optional[dict] = None, establishment: Optional[dict] = None,
                    employee: Optional[dict] = None, full_time_hours=None, company_name: str = "", company_address: str = "",
                    period_label: str = "", period_start=None, period_end=None, pay_date=None,
                    employee_family_labels: Optional[dict] = None, employer_family_labels: Optional[dict] = None) -> Optional[dict]:
    """The whole France payslip as plain data, or None when it cannot be shown faithfully (no snapshot, or the lines do not reconcile).

    data: the serialized (already masked) payslip. snapshot: PayslipItem.fr_calculation_snapshot. profile / establishment / employee: plain
    dicts (legal_name, address, siren, siret, urssaf_account, idcc / name, address / nir, job title, cadre, hours)."""
    snap = snapshot or {}
    if not snap or snap.get("net_a_payer") is None or not snap.get("contributions"):
        return None
    ee_labels = employee_family_labels or {}
    er_labels = employer_family_labels or {}
    profile, establishment, employee = profile or {}, establishment or {}, employee or {}

    # Earnings: ONE base-salary line (as the engine computed it) unless the payslip carries configured allowance components, in which
    # case the stored lines are shown as they are. The generic Basic / Housing / Other split is a salary-structure split of the CTC, not
    # something the France engine uses, so it is not printed on its own.
    gross = _q((snap.get("bases") or {}).get("gross") or data.get("salary"))
    overtime = _q(data.get("overtime"))
    additional = _q(data.get("additionalCompensation"))
    allowances = [a for a in (data.get("allowanceItems") or []) if _d(a.get("amount")) != 0]
    earnings = []
    if allowances:
        for label, key in (("Basic salary", "basicPay"), ("Housing allowance", "hra")):
            if _d(data.get(key)) != 0:
                earnings.append({"label": label, "amount": _q(data.get(key))})
        earnings += [{"label": a.get("label") or a.get("key"), "amount": _q(a.get("amount"))} for a in allowances]
        if _d(data.get("specialAllowance")) != 0:
            earnings.append({"label": "Other allowances", "amount": _q(data.get("specialAllowance"))})
    else:
        earnings.append({"label": "Base salary (salaire de base)", "amount": _q(gross - overtime - additional)})
    if overtime:
        earnings.append({"label": "Overtime", "amount": overtime})
    if additional:
        earnings.append({"label": "Additional compensation", "amount": additional})
    earnings_total = _q(sum((e["amount"] for e in earnings), Decimal("0")))

    # Employee contribution lines: every family the engine charged the employee for, with its own base.
    employee_lines, employer_lines = [], []
    for c in snap.get("contributions") or []:
        ee, er = _q(c.get("ee")), _q(c.get("er"))
        family = c.get("family") or ""
        if ee > 0:
            rate = _derived_rate(c.get("base"), c.get("ee"))
            employee_lines.append({"family": family, "code": c.get("code"), "label": _family_label(ee_labels, family),
                                   "base": _q(c.get("base")), "rate": rate, "amount": ee})
        if er > 0:
            rate = _derived_rate(c.get("base"), c.get("er"))
            employer_lines.append({"family": family, "code": c.get("code"), "label": _family_label(er_labels, family),
                                   "base": _q(c.get("base")), "rate": rate, "amount": er})
    contributions_total = _q(sum((l["amount"] for l in employee_lines), Decimal("0")))

    pas = snap.get("pas") or {}
    pas_amount = _q(pas.get("withheld"))
    total_deductions = _q(data.get("totalDeductions"))
    if abs((contributions_total + pas_amount) - total_deductions) > Decimal("0.005"):
        return None                                                    # does not reconcile: keep the generic layout
    net_social = _q(snap.get("net_social"))
    net_a_payer = _q(snap.get("net_a_payer"))
    if abs(net_a_payer - _q(data.get("netPay"))) > Decimal("0.005"):
        return None

    relief = _q((snap.get("calculation") or {}).get("relief_granted_period"))
    employer_before = _q(sum((l["amount"] for l in employer_lines), Decimal("0")))
    employer_total = _q(snap.get("employer_total"))

    cf = data.get("complianceFields") or {}
    cadre = str(cf.get("cadre") or "").strip().upper()
    hours = cf.get("working_hours")
    siret = establishment.get("siret") or (snap.get("calculation") or {}).get("siret") or cf.get("siret")
    return {
        "employer": {
            "name": profile.get("legal_name") or company_name,
            "address": profile.get("address") or company_address,
            "siren": profile.get("siren"), "siret": siret, "urssaf_account": profile.get("urssaf_account"),
            "establishment_name": establishment.get("name"), "establishment_address": establishment.get("address"),
            "idcc": profile.get("idcc"), "idcc_status": profile.get("idcc_status"), "agreement_name": profile.get("agreement_name"),
        },
        "employee": {
            "name": data.get("employee"), "code": data.get("employeeCode"), "nir": cf.get("nir"),
            "job_title": data.get("designation"), "department": data.get("department"),
            "cadre": "Cadre" if cadre == "YES" else ("Non-cadre" if cadre == "NO" else None),
            "monthly_hours": (str(hours) if hours not in (None, "") else (str(full_time_hours) if full_time_hours else None)),
            "monthly_hours_note": None if hours not in (None, "") else ("full time" if full_time_hours else None),
            "date_of_joining": data.get("dateOfJoining"),
        },
        "period": {"label": period_label, "start": period_start, "end": period_end, "pay_date": pay_date or data.get("payDate")},
        "earnings": earnings, "earnings_total": earnings_total,
        "employee_lines": employee_lines, "employee_contributions_total": contributions_total,
        "pas": {"net_taxable": _q(snap.get("net_imposable")), "base": _q((snap.get("bases") or {}).get("pas")),
                "rate_type": pas.get("rate_type"), "rate_pct": pas.get("rate_pct"), "amount": pas_amount},
        "total_deductions": total_deductions,
        "net_social": net_social, "net_before_pas": net_social, "net_pay": net_a_payer,
        "employer_lines": employer_lines, "employer_before_relief": employer_before, "employer_relief": relief,
        "employer_total": employer_total,
    }


# ── renderer ────────────────────────────────────────────────────────────

def render_fr_payslip(view: dict, *, watermark=None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    navy = colors.HexColor("#1e3a8a")
    grey = colors.HexColor("#6B7280")
    line = colors.HexColor("#D1D5DB")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=8.6, leading=11)
    bold = ParagraphStyle("bb", parent=base, fontName="Helvetica-Bold")
    small = ParagraphStyle("s", parent=base, fontSize=7.6, textColor=grey, leading=9.6)
    h = ParagraphStyle("h", parent=base, fontName="Helvetica-Bold", fontSize=10.5, leading=13, spaceBefore=6, spaceAfter=3)
    right = ParagraphStyle("r", parent=base, alignment=2)
    right_b = ParagraphStyle("rb", parent=right, fontName="Helvetica-Bold")
    white_b = ParagraphStyle("wb", parent=bold, textColor=colors.white)
    white_r = ParagraphStyle("wr", parent=right_b, textColor=colors.white)

    def P(text, style=base):
        return Paragraph(escape(str(text if text is not None else "")), style)

    emp, er, per = view["employee"], view["employer"], view["period"]
    story = []

    # Header: the employer as registered on the France employer profile / establishment.
    ident = [x for x in (f"SIREN {er['siren']}" if er.get("siren") else None, f"SIRET {er['siret']}" if er.get("siret") else None,
                         f"Urssaf {er['urssaf_account']}" if er.get("urssaf_account") else None,
                         (f"IDCC {er['idcc']}" + (f" - {er['agreement_name']}" if er.get("agreement_name") else "")) if er.get("idcc") else None)
             if x]
    head = Table([[P(er.get("name") or "", ParagraphStyle("hn", parent=white_b, fontSize=14, leading=17))],
                  [P(er.get("address") or "", ParagraphStyle("ha", parent=base, textColor=colors.white))],
                  [P(" | ".join(ident), ParagraphStyle("hi", parent=base, textColor=colors.white, fontSize=8))]],
                 colWidths=[182 * mm])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 3),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story += [head, Spacer(1, 4)]
    if er.get("establishment_name") or er.get("establishment_address"):
        story += [P("Establishment: " + ", ".join(x for x in (er.get("establishment_name"), er.get("establishment_address")) if x), small)]
    story += [P(f"BULLETIN DE PAIE / PAYSLIP  -  {per.get('label') or ''}", h),
              P(f"Period: {fmt_date_fr(per.get('start'))} - {fmt_date_fr(per.get('end'))}    Payment date: {fmt_date_fr(per.get('pay_date'))}", base),
              Spacer(1, 4)]

    # Employee block (only the fields we hold).
    cells = [("Employee", emp.get("name")), ("Employee ID", emp.get("code")), ("NIR", emp.get("nir")), ("Job title", emp.get("job_title")),
             ("Status", emp.get("cadre")), ("Department", emp.get("department")),
             ("Monthly hours", (f"{emp['monthly_hours']} ({emp['monthly_hours_note']})" if emp.get("monthly_hours_note") else emp.get("monthly_hours"))
              if emp.get("monthly_hours") else None),
             ("Date of joining", fmt_date_fr(emp.get("date_of_joining")) or None)]
    cells = [(a, b) for a, b in cells if b not in (None, "")]
    rows = [[P(a, bold), P(b), P(c, bold) if c else "", P(d) if d else ""]
            for (a, b), (c, d) in zip(cells[0::2], (cells[1::2] + [("", "")] * len(cells))[:(len(cells) + 1) // 2])]
    t = Table(rows, colWidths=[28 * mm, 63 * mm, 28 * mm, 63 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t]

    def table(head_cells, body, total_row=None, widths=None):
        data_rows = [[P(x, white_b if i == 0 else white_r) for i, x in enumerate(head_cells)]] + body
        if total_row:
            data_rows.append(total_row)
        tb = Table(data_rows, colWidths=widths, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.3, line), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        if total_row:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F3F4F6")))
        tb.setStyle(TableStyle(style))
        return tb

    story += [P("Earnings / Rémunération", h)]
    story += [table(["Description", "Amount"], [[P(e["label"]), P(fmt_eur(e["amount"]), right)] for e in view["earnings"]],
                    [P("Gross pay (salaire brut)", bold), P(fmt_eur(view["earnings_total"]), right_b)], [140 * mm, 42 * mm])]

    story += [P("Employee contributions / Cotisations salariales", h)]
    body = [[P(l["label"]), P(fmt_num(l["base"]), right), P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_num(l["amount"]), right)]
            for l in view["employee_lines"]]
    story += [table(["Contribution", "Base (EUR)", "Rate", "Amount (EUR)"], body,
                    [P("Total employee contributions", bold), "", "", P(fmt_num(view["employee_contributions_total"]), right_b)],
                    [84 * mm, 32 * mm, 26 * mm, 40 * mm])]

    pas = view["pas"]
    story += [P("Income tax at source / Prélèvement à la source (PAS)", h)]
    pas_rows = [[P("Net taxable (net imposable)"), P(fmt_eur(pas["net_taxable"]), right)],
                [P("PAS base"), P(fmt_eur(pas["base"]), right)],
                [P(f"PAS rate ({str(pas.get('rate_type') or '').title()})"), P(fmt_pct(pas["rate_pct"]) if pas.get("rate_pct") is not None else "", right)],
                [P("PAS withheld", bold), P(fmt_eur(pas["amount"]), right_b)]]
    pt = Table(pas_rows, colWidths=[140 * mm, 42 * mm])
    pt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line)]))
    story += [pt, Spacer(1, 4)]

    sums = [[P("Total deductions (contributions + PAS)"), P(fmt_eur(view["total_deductions"]), right)],
            [P("Net social amount (montant net social)"), P(fmt_eur(view["net_social"]), right)],
            [P("Net pay before PAS (net à payer avant impôt sur le revenu)"), P(fmt_eur(view["net_before_pas"]), right)],
            [P("NET PAY (net à payer)", bold), P(fmt_eur(view["net_pay"]), right_b)]]
    st = Table(sums, colWidths=[140 * mm, 42 * mm])
    st.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ECFDF5"))]))
    story += [st]

    story += [P("Employer contributions / Cotisations patronales (not deducted from your pay)", h)]
    body = [[P(l["label"]), P(fmt_num(l["base"]), right), P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_num(l["amount"]), right)]
            for l in view["employer_lines"]]
    if view["employer_relief"]:
        body.append([P("General reduction of contributions (RGDU)"), "", "", P("-" + fmt_num(view["employer_relief"]), right)])
    story += [table(["Contribution", "Base (EUR)", "Rate", "Amount (EUR)"], body,
                    [P("Total employer contributions", bold), "", "", P(fmt_num(view["employer_total"]), right_b)],
                    [84 * mm, 32 * mm, 26 * mm, 40 * mm])]
    story += [Spacer(1, 6), P("Rates shown are each line's amount divided by its own base. Computer-generated payslip; keep it without time limit.", small)]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title="Payslip", author="Zoiko Payroll")
    if watermark:
        doc.build(story, onFirstPage=watermark, onLaterPages=watermark)
    else:
        doc.build(story)
    return buf.getvalue()
