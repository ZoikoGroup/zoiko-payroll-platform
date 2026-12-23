"""France payslip PDF detail. Since Bug 19 (2026-12-16) a France payslip uses the standard payslip layout on page 1, like every other
country (each employee contribution line, PAS, net pay); draw_fr_details_page adds page 2 with the French statutory detail: every
employee contribution line the France engine calculated (base, rate, amount), the PAS block, the three nets and the employer
contributions, with the identity from the France employer profile / establishment.

Nothing is computed here. Every figure comes from the payslip's frozen `fr_calculation_snapshot` (written by the France engine at
generation time) and the serialized payslip; the labels are the ones the payroll service already uses for these families
(service._FR_EMPLOYEE_FAMILIES / _FR_EMPLOYER_FAMILIES). The one derived number is each line's displayed RATE: the snapshot stores
base and amount but not the rate, so the rate shown is amount / base (never typed in code).

`fr_payslip_view` returns None when the lines do not add up to the payslip's total deductions to the cent; the caller then prints
page 1 only rather than a detail page that does not reconcile. Mandatory French mentions the repo does not store are listed in
`MENTIONS_NOT_STORED` (not faked on the document).
"""
from __future__ import annotations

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
    """4333.33 -> '4 333,33 €': France's way of writing money (money_format.py), the same as the on-screen payslip and the run
    review; an ordinary space groups the thousands (2026-12-23: was a no-break space the screen never showed)."""
    from app.modules.payroll.money_format import format_money
    return format_money(_q(value), "FR", "\u20ac", 2)


def fmt_num(value) -> str:
    """The same without the currency sign (table cells)."""
    from app.modules.payroll.money_format import COUNTRY_MONEY_STYLE, styled_number
    v = _q(value)
    return ("-" if v < 0 else "") + styled_number(v, COUNTRY_MONEY_STYLE["FR"], 2)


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

def draw_fr_details_page(c, view: dict, width: float, height: float) -> None:
    """Bug 19 (2026-12-16): a France payslip uses the standard payslip layout on page 1 (the same as every other country: employee
    details, earnings, every deduction line, net pay). This draws page 2 on canvas `c` (the caller starts the page): the French
    statutory detail the standard layout has no room for - employer identity (SIREN / SIRET / Urssaf / IDCC / establishment), each
    employee contribution with its base and rate, the PAS block, the three nets and the employer contributions with the RGDU."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Frame, Paragraph, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    navy = colors.HexColor("#1e3a8a")
    grey = colors.HexColor("#6B7280")
    line = colors.HexColor("#D1D5DB")
    base = ParagraphStyle("fr_b", fontName="Helvetica", fontSize=8.4, leading=10.4)
    bold = ParagraphStyle("fr_bb", parent=base, fontName="Helvetica-Bold")
    small = ParagraphStyle("fr_s", parent=base, fontSize=7.4, textColor=grey, leading=9.2)
    h = ParagraphStyle("fr_h", parent=base, fontName="Helvetica-Bold", fontSize=10, leading=12.5, spaceBefore=5, spaceAfter=3)
    title = ParagraphStyle("fr_t", parent=base, fontName="Helvetica-Bold", fontSize=12.5, leading=15)
    right = ParagraphStyle("fr_r", parent=base, alignment=2)
    right_b = ParagraphStyle("fr_rb", parent=right, fontName="Helvetica-Bold")
    white_b = ParagraphStyle("fr_wb", parent=bold, textColor=colors.white)
    white_r = ParagraphStyle("fr_wr", parent=right_b, textColor=colors.white)

    def P(text, style=base):
        return Paragraph(escape(str(text if text is not None else "")), style)

    def table(head_cells, body, total_row=None, widths=None):
        rows = [[P(x, white_b if i == 0 else white_r) for i, x in enumerate(head_cells)]] + body
        if total_row:
            rows.append(total_row)
        tb = Table(rows, colWidths=widths)
        style = [("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.3, line), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]
        if total_row:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F3F4F6")))
        tb.setStyle(TableStyle(style))
        return tb

    def plain(rows, last_green=False):
        tb = Table(rows, colWidths=[140 * mm, 42 * mm])
        style = [("GRID", (0, 0), (-1, -1), 0.3, line), ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]
        if last_green:
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ECFDF5")))
        tb.setStyle(TableStyle(style))
        return tb

    emp, er, per = view["employee"], view["employer"], view["period"]
    story = [P("France - statutory details (bulletin de paie)", title),
             P(f"{emp.get('name') or ''}{' (' + emp['code'] + ')' if emp.get('code') else ''}  -  "
               f"Period {fmt_date_fr(per.get('start'))} - {fmt_date_fr(per.get('end'))}, payment date {fmt_date_fr(per.get('pay_date'))}", small),
             Spacer(1, 3)]

    ident = [("Employer", er.get("name")), ("SIREN", er.get("siren")), ("SIRET", er.get("siret")), ("Urssaf account", er.get("urssaf_account")),
             ("IDCC", (f"{er['idcc']}" + (f" - {er['agreement_name']}" if er.get("agreement_name") else "")) if er.get("idcc") else None),
             ("Establishment", ", ".join(x for x in (er.get("establishment_name"), er.get("establishment_address")) if x) or None),
             ("NIR", emp.get("nir")), ("Status", emp.get("cadre")), ("Job title", emp.get("job_title")),
             ("Monthly hours", (f"{emp['monthly_hours']} ({emp['monthly_hours_note']})" if emp.get("monthly_hours_note") else emp.get("monthly_hours"))
              if emp.get("monthly_hours") else None)]
    ident = [(a, b) for a, b in ident if b not in (None, "")]
    if ident:
        pairs = [ident[i:i + 2] + [("", "")] * (2 - len(ident[i:i + 2])) for i in range(0, len(ident), 2)]
        t = Table([[P(a, bold), P(b), P(c_, bold) if c_ else "", P(d) if c_ else ""] for (a, b), (c_, d) in pairs],
                  colWidths=[28 * mm, 63 * mm, 28 * mm, 63 * mm])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]))
        story += [t]

    story += [P("Employee contributions / Cotisations salariales", h)]
    body = [[P(l["label"]), P(fmt_num(l["base"]), right), P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_num(l["amount"]), right)]
            for l in view["employee_lines"]]
    story += [table(["Contribution", "Base (EUR)", "Rate", "Amount (EUR)"], body,
                    [P("Total employee contributions", bold), "", "", P(fmt_num(view["employee_contributions_total"]), right_b)],
                    [84 * mm, 32 * mm, 26 * mm, 40 * mm])]

    pas = view["pas"]
    story += [P("Income tax at source / Prélèvement à la source (PAS)", h),
              plain([[P("Net taxable (net imposable)"), P(fmt_eur(pas["net_taxable"]), right)],
                     [P("PAS base"), P(fmt_eur(pas["base"]), right)],
                     [P(f"PAS rate ({str(pas.get('rate_type') or '').title()})"), P(fmt_pct(pas["rate_pct"]) if pas.get("rate_pct") is not None else "", right)],
                     [P("PAS withheld", bold), P(fmt_eur(pas["amount"]), right_b)]]),
              Spacer(1, 3),
              plain([[P("Total deductions (contributions + PAS)"), P(fmt_eur(view["total_deductions"]), right)],
                     [P("Net social amount (montant net social)"), P(fmt_eur(view["net_social"]), right)],
                     [P("Net pay before PAS (net à payer avant impôt sur le revenu)"), P(fmt_eur(view["net_before_pas"]), right)],
                     [P("NET PAY (net à payer)", bold), P(fmt_eur(view["net_pay"]), right_b)]], last_green=True)]

    story += [P("Employer contributions / Cotisations patronales (not deducted from your pay)", h)]
    body = [[P(l["label"]), P(fmt_num(l["base"]), right), P(fmt_pct(l["rate"]) if l["rate"] is not None else "", right), P(fmt_num(l["amount"]), right)]
            for l in view["employer_lines"]]
    if view["employer_relief"]:
        body.append([P("General reduction of contributions (RGDU)"), "", "", P("-" + fmt_num(view["employer_relief"]), right)])
    story += [table(["Contribution", "Base (EUR)", "Rate", "Amount (EUR)"], body,
                    [P("Total employer contributions", bold), "", "", P(fmt_num(view["employer_total"]), right_b)],
                    [84 * mm, 32 * mm, 26 * mm, 40 * mm]),
              Spacer(1, 4),
              P("Rates shown are each line's amount divided by its own base. Computer-generated payslip; keep it without time limit.", small)]

    frame = Frame(14 * mm, 10 * mm, width - 28 * mm, height - 20 * mm, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    frame.addFromList(story, c)
    if story:                         # never silently drop content: whatever did not fit goes on a further page
        c.showPage()
        Frame(14 * mm, 10 * mm, width - 28 * mm, height - 20 * mm, leftPadding=0, rightPadding=0, topPadding=0,
              bottomPadding=0).addFromList(story, c)
