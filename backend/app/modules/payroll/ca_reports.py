"""Canada T4 / RL-1 / ROE: the year, the employer numbers and the checks each
slip needs (UK/CA reports Phase 1, 2026-12-18).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips, and nothing
here changes how CPP, EI, QPP or tax is worked out. A missing employer number
refuses that slip with what is missing, why and where to add it; it never
blocks payroll.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from app.core.exceptions import BadRequestException
from app.modules.payroll.overtime_service import contribution_pay, income_tax_pay

CA_PAYSLIP_COUNTRY_CODES = ("CA",)

_FIX = "My Organization → Edit organization → Tax & registration → {label} (or Company Compliance → Tax identifiers)"

_EMPLOYER_NUMBER = {
    # report type: (reference key, label on the form, authority)
    "T4": ("ca_payroll_account_number", "CRA payroll program account (RP)", "The CRA"),
    "ROE": ("ca_payroll_account_number", "CRA payroll program account (RP)", "Service Canada"),
    "RL1": ("ca_rq_identification_number", "Revenu Québec identification number", "Revenu Québec"),
}


def certificate_context(report_type: str, employee, as_of_date: Optional[date], employer_ids: dict) -> dict:
    """Year bounds, employer numbers, warnings and the employee values a
    T4 / RL-1 / ROE shows. Raises BadRequestException when the slip can't be
    produced (no employer number in the right format)."""
    # SIN masked as on the payslip (XXX-XXX-123); the full SIN only ever on the form PDF.
    from app.modules.payroll.service import _sin_masked, employer_reference_value

    on = as_of_date or date.today()
    key, label, authority = _EMPLOYER_NUMBER[report_type]
    number = employer_reference_value(key, employer_ids)
    if not number:
        raise BadRequestException(
            f"{'RL-1' if report_type == 'RL1' else report_type} can't be produced: your {label} isn't set. "
            f"{authority} requires it on every {'RL-1' if report_type == 'RL1' else report_type}. "
            f"Add it under {_FIX.format(label=label)}, then generate again. Payroll is not affected."
        )
    if report_type == "ROE":
        # The last 53 weeks up to the interruption of earnings (Block 15C); one ROE per interruption date.
        start, end, label_year = on - timedelta(weeks=53), on, on.isoformat()
    else:
        start, end, label_year = date(on.year, 1, 1), date(on.year, 12, 31), str(on.year)
    warnings = []
    sin = ((getattr(employee, "compliance_fields", None) or {}).get("sin") or "").strip()
    if not sin:
        warnings.append({"level": "WARNING", "code": "SIN_MISSING",
                         "message": f"{employee.name} has no Social Insurance Number, so it is left blank. "
                                    "Add it under Employees → edit employee → SIN."})
    business_number = employer_reference_value("ca_business_number", employer_ids)
    return {
        "periodStart": start, "periodEnd": end, "yearLabel": label_year,
        "countryCodes": CA_PAYSLIP_COUNTRY_CODES,
        # T4 / RL-1 certify the year's pay: refuse when there is none.
        "requirePay": report_type in ("T4", "RL1"),
        "noPayFix": "Approve this year's payroll run(s) under Payroll → Runs, then generate again.",
        "periodText": (f"{start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}" if report_type == "ROE"
                       else f"calendar year {on.year}"),
        "employerReferences": {
            "business_number": business_number,
            "payroll_account_number": employer_reference_value("ca_payroll_account_number", employer_ids),
            "rq_identification_number": employer_reference_value("ca_rq_identification_number", employer_ids),
            "neq": employer_reference_value("ca_neq", employer_ids),
        },
        # The seeded "employer_bn" field: the number this slip is filed under.
        "fieldOverrides": {"employer_bn": number},
        "employeeOverrides": {"sin": _sin_masked(sin)},
        "warnings": warnings,
        "extra": {"lastDayPaid": on.isoformat()} if report_type == "ROE" else {},
    }


# ── Phase 2: the sample's sections, from stored payroll / employee data ──────
NOT_RECORDED = "Not recorded"
# Payroll deducts QPIP instead of EI for Québec employees (engine/countries/canada.py); the slips say so rather than
# showing an EI figure that was never taken. Owner decision 2026-12-22: reports only, no calculation change.
QC_EI_WARNING = {"level": "WARNING", "code": "QC_EI_NOT_DEDUCTED",
                 "message": "Québec employees: payroll deducts QPIP but not employment insurance (EI) today, so the EI "
                            "boxes (T4 18 and 24, RL-1 C) read \"Not recorded\". Check the employee's EI before filing."}
# Block 16 wording: the same list the ROE record is checked against.
from app.modules.payroll.statutory_records import ROE_REASON_CODES as ROE_REASON_TEXT  # noqa: E402


def _money(items, column) -> float:
    return round(sum(float(getattr(i, column, 0) or 0) for i in items), 2)


def _income_tax_money(items) -> float:
    """Employment income for income-tax boxes (T4 14, RL-1 A, T4 Summary 14): gross pay less overtime paid untaxed."""
    return round(float(sum((income_tax_pay(i) for i in items), Decimal("0"))), 2)


def _period_delta(item, keys) -> Optional[float]:
    """This payslip's pensionable / insurable earnings as recorded by the
    calculation (ytd_snapshot after - before) - None when not recorded."""
    snap = getattr(item, "ytd_snapshot", None)
    if not isinstance(snap, dict):
        return None
    for key in keys:
        entry = snap.get(key)
        if isinstance(entry, dict):
            try:
                return float(entry.get("ytd_after")) - float(entry.get("ytd_before"))
            except (TypeError, ValueError):
                return None
    return None


def _recorded_total(items, keys) -> Optional[float]:
    values = [_period_delta(i, keys) for i in items]
    if not values or any(v is None for v in values):
        return None          # some payslip has no record: never show a partial total as the year's
    return round(sum(values), 2)


def _address(employee) -> Optional[str]:
    parts = [getattr(employee, f, None) for f in ("address_line1", "address_line2", "address_town",
                                                   "address_county", "address_postcode")]
    return ", ".join(p for p in parts if p) or None


def _province(employee) -> Optional[str]:
    return ((getattr(employee, "compliance_fields", None) or {}).get("province")
            or getattr(employee, "work_state", None) or None)


def form_sections(report_type: str, employee, rows: list, ctx: dict, employer: dict, employer_ids: dict,
                  records: Optional[list] = None) -> dict:
    """formDetails / formSections in the sample's order (T4 page 7, ROE page 6)
    and RL-1's boxes. Figures are totals of finalized payslips; pensionable /
    insurable earnings come from what each payslip's calculation recorded."""
    items = [item for item, _run, _when in rows]
    refs = ctx["employerReferences"]
    sin = ctx["employeeOverrides"].get("sin")
    province = _province(employee)
    is_qc = (province or "").upper() == "QC"
    employer_line = ", ".join(v for v in (employer.get("name"), employer.get("address")) if v) or None
    employee_line = ", ".join(v for v in (employee.name, _address(employee)) if v)
    pensionable = _recorded_total(items, ("qpp", "cpp") if is_qc else ("cpp",))
    insurable = _recorded_total(items, ("ei",))
    sections = []
    warnings = []

    def box(no, description, value):
        return {"box": no, "description": description, "amount": NOT_RECORDED if value is None else value}

    if report_type == "T4":
        details = [
            {"key": "year", "label": "Year", "value": ctx["yearLabel"]},
            {"key": "employer", "label": "Employer's name", "value": employer.get("name")},
            {"key": "employee", "label": "Employee's name and address", "value": employee_line},
            {"key": "sin", "label": "Social insurance number (Box 12)", "value": sin},
            {"key": "account", "label": "Employer's account number (Box 54)", "value": refs.get("payroll_account_number")},
            {"key": "province", "label": "Province of employment (Box 10)", "value": province},
            {"key": "employeeNumber", "label": "Employee number", "value": getattr(employee, "employee_code", None)},
            {"key": "employmentCode", "label": "Employment code (Box 29)", "value": None},
        ]
        pension_box = ("17", "Employee's QPP contributions") if is_qc else ("16", "Employee's CPP contributions")
        boxes = [
            box("14", "Employment income", _income_tax_money(items)),
            box(*pension_box, _money(items, "social_security")),
            box("16A" if not is_qc else "17A", "Employee's second CPP/QPP contributions", _money(items, "cpp2")),
            box("18", "Employee's EI premiums", None if is_qc else _money(items, "esi")),
            box("20", "RPP contributions", _money(items, "employee_pension")),
            # Québec: box 22 is the FEDERAL tax only; Québec tax goes on the RL-1 (box E). `tds` holds both.
            box("22", "Income tax deducted" + (" (federal portion only)" if is_qc else ""),
                _money(items, "federal_income_tax") if is_qc else _money(items, "tds")),
            box("24", "EI insurable earnings", None if is_qc else insurable),
            box("26", "CPP/QPP pensionable earnings", pensionable),
        ]
        if is_qc:   # Specimen page 7: QPIP premiums (55) and QPIP insurable earnings (56) after box 26.
            boxes += [box("55", "Employee's PPIP premiums", _money(items, "esi")),
                      box("56", "PPIP insurable earnings", _recorded_total(items, ("qpip", "ei")))]
            warnings.append(QC_EI_WARNING)
        boxes += [box("44", "Union dues", None), box("46", "Charitable donations", None),
                  box("52", "Pension adjustment", None)]
        sections.append({"key": "boxes", "title": "Boxes", "kind": "table",
                         "columns": [["box", "Box", "text"], ["description", "Description", "text"],
                                     ["amount", "Amount", "currency"]], "rows": boxes})
    elif report_type == "RL1":
        details = [
            {"key": "year", "label": "Year", "value": ctx["yearLabel"]},
            {"key": "employer", "label": "Employer", "value": employer_line},
            {"key": "rqId", "label": "Revenu Québec identification number", "value": refs.get("rq_identification_number")},
            {"key": "employee", "label": "Employee's name and address", "value": employee_line},
            {"key": "sin", "label": "Social insurance number", "value": sin},
        ]
        state_tax = [getattr(i, "state_income_tax", None) for i in items]
        # Specimen page 10: cases A to I. C (EI) is not deducted by payroll for Québec employees today (QPIP only);
        # F (union dues) is not stored - both print "Not recorded".
        boxes = [
            box("A", "Employment income", _income_tax_money(items)),
            box("B", "QPP contributions", round(_money(items, "social_security") + _money(items, "cpp2"), 2)),
            box("C", "Employment insurance premiums", None),
            box("D", "Registered pension plan (RPP) contributions", _money(items, "employee_pension")),
            box("E", "Québec income tax withheld",
                _money(items, "state_income_tax") if any(v is not None for v in state_tax) else None),
            box("F", "Union dues", None),
            box("G", "Pensionable salary under the QPP", _recorded_total(items, ("qpp", "cpp"))),
            box("H", "QPIP premium", _money(items, "esi")),
            box("I", "Eligible salary under the QPIP", _recorded_total(items, ("qpip", "ei"))),
        ]
        warnings.append(QC_EI_WARNING)
        sections.append({"key": "boxes", "title": "Boxes", "kind": "table",
                         "columns": [["box", "Box", "text"], ["description", "Description", "text"],
                                     ["amount", "Amount", "currency"]], "rows": boxes})
    else:  # ROE
        roe = (records or [None])[-1] or {}
        recall = roe.get("recall")
        recall_text = (NOT_RECORDED if not roe else {"NOT_RETURNING": "Not returning", "UNKNOWN": "Unknown"}.get(recall, recall))
        reason = roe.get("reasonCode")
        hours = roe.get("hoursByPeriod") or []
        last = rows[-1] if rows else None
        joined = getattr(employee, "date_of_joining", None)
        details = [
            {"key": "serial", "label": "Serial number", "value": roe.get("serialNumber") or NOT_RECORDED},
            {"key": "issued", "label": "Date issued", "value": date.today().isoformat()},
            {"key": "employer", "label": "Employer (Block 6)", "value": employer_line},
            {"key": "account", "label": "Payroll business number (Block 5)", "value": refs.get("payroll_account_number")},
            {"key": "employee", "label": "Employee (Block 2)", "value": employee_line},
            {"key": "sin", "label": "SIN (Block 3)", "value": sin},
            {"key": "firstDay", "label": "First day worked (Block 10)", "value": joined.isoformat() if joined else None},
            {"key": "lastDayPaid", "label": "Last day for which paid (Block 11)", "value": ctx["periodEnd"].isoformat()},
            {"key": "finalPeriod", "label": "Final pay period ending date (Block 12)",
             "value": last[1].period_end.isoformat() if last and last[1].period_end else None},
            {"key": "occupation", "label": "Occupation (Block 13)", "value": getattr(employee, "designation", None)},
            {"key": "recall", "label": "Expected date of recall (Block 14)", "value": recall_text},
            {"key": "payPeriodType", "label": "Pay period type", "value": getattr(employee, "pay_frequency", None)},
        ]
        periods = [{"no": n, "periodEnding": run.period_end.isoformat() if run.period_end else when.isoformat(),
                    "hours": hours[n - 1] if n <= len(hours) else NOT_RECORDED,
                    "earnings": round(float(contribution_pay(item)), 2)}
                   for n, (item, run, when) in enumerate(reversed(rows), start=1)][:53]
        sections.append({"key": "block15", "title": "Insurable hours and earnings (Block 15)", "kind": "table",
                         "columns": [["block", "Block", "text"], ["description", "Description", "text"],
                                     ["entry", "Entry", "text"]],
                         "rows": [
                             {"block": "15A", "description": "Total insurable hours",
                              "entry": NOT_RECORDED if roe.get("totalInsurableHours") is None
                              else f"{roe['totalInsurableHours']:,g}"},
                             {"block": "15B", "description": "Total insurable earnings",
                              "entry": f"${sum(p['earnings'] for p in periods):,.2f}"},
                             {"block": "16", "description": "Reason for issuing ROE",
                              "entry": f"{reason} – {ROE_REASON_TEXT.get(reason, '')}" if reason else NOT_RECORDED},
                             {"block": "17A", "description": "Vacation pay paid on final pay period",
                              "entry": NOT_RECORDED if roe.get("vacationPay") is None else f"${roe['vacationPay']:,.2f}"},
                             {"block": "18", "description": "Comments", "entry": roe.get("comments")},
                         ]})
        sections.append({"key": "block15c", "title": "Block 15C – earnings by pay period (most recent first)",
                         "kind": "table",
                         "columns": [["no", "Pay period (1 = last)", "text"], ["periodEnding", "Period ending", "text"],
                                     ["hours", "Insurable hours", "text"], ["earnings", "Insurable earnings", "currency"]],
                         "rows": periods,
                         "note": "Earnings are each period's gross pay from finalized payroll; remove any amount that "
                                 "is not insurable before filing on ROE Web."})
    return {"formDetails": details, "formSections": sections, "formWarnings": warnings}


# ── Phase 4: T4 Summary and the PD7A monthly breakdown (UK/CA reports, 2026-12-18) ─
# QPP / QPIP of Québec employees is paid to Revenu Québec (RL-1 Summary), not to
# the CRA: these columns of a Québec employee's payslip are left out of CRA totals,
# exactly as their T4 slips leave them out (Phase 2).
CRA_EXCLUDED_FOR_QC = ("social_security", "cpp2", "esi", "employer_social_security", "employer_cpp2", "employer_esi")
CRA_REMITTED_COLUMNS = ("tds", "social_security", "employer_social_security", "cpp2", "employer_cpp2", "esi", "employer_esi")


def _cra_value(item, column, is_qc: bool) -> float:
    """What the CRA is owed from this payslip's column. A Québec employee's `tds` holds federal AND Québec tax; only
    the federal part (federal_income_tax) is remitted to the CRA, the Québec part goes to Revenu Québec."""
    if is_qc and column == "tds":
        return float(getattr(item, "federal_income_tax", 0) or 0)
    return float(getattr(item, column, 0) or 0)


def cra_total(items, column, provinces: dict) -> float:
    total = 0.0
    for i in items:
        is_qc = (provinces.get(i.employee_id) or "").upper() == "QC"
        if column in CRA_EXCLUDED_FOR_QC and is_qc:
            continue
        total += _cra_value(i, column, is_qc)
    return round(total, 2)


def require_payroll_account(form_name: str, employer_ids: dict) -> str:
    """The CRA payroll account (BN + RP) a T4 Summary / PD7A is filed under;
    refuses that report (never payroll) with where to add it."""
    from app.modules.payroll.service import employer_reference_value

    number = employer_reference_value("ca_payroll_account_number", employer_ids)
    if not number:
        label = "CRA payroll program account (RP)"
        raise BadRequestException(
            f"{form_name} can't be produced: your {label} isn't set. The CRA identifies the employer by it on every "
            f"{form_name}. Add it under {_FIX.format(label=label)}, then generate again. Payroll is not affected."
        )
    return number


def remittance_due_date(year: int, month: int) -> date:
    """Regular remitter: deductions from pay made in a month are due on the 15th
    of the next month; a weekend moves it to the next business day (public
    holidays are not modelled)."""
    due = date(year + (month == 12), month % 12 + 1, 15)
    while due.weekday() >= 5:
        due += timedelta(days=1)
    return due


def _payments_by_month(payments: list) -> dict:
    out: dict = {}
    for record in payments:
        out.setdefault(record.period_key, []).append(record.data or {})
    return out


def monthly_remittance_rows(rows: list, provinces: dict, payments: list, months: list) -> list:
    """One line per month (by pay date): what the CRA is owed from finalized
    payroll, its due date, and the payments recorded for it (Not recorded when
    none)."""
    paid = _payments_by_month(payments)
    out = []
    for year, month in months:
        items = [item for item, _run, when in rows if (when.year, when.month) == (year, month)]
        owed = round(sum(cra_total(items, c, provinces) for c in CRA_REMITTED_COLUMNS), 2)
        recorded = paid.get(f"{year}-{month:02d}")
        amount_paid = round(sum(float(p.get("amount") or 0) for p in recorded), 2) if recorded else None
        out.append({
            "month": f"{year}-{month:02d}", "employees": len({i.employee_id for i in items}),
            "tax": cra_total(items, "tds", provinces),
            "cpp": round(sum(cra_total(items, c, provinces) for c in ("social_security", "cpp2", "employer_social_security", "employer_cpp2")), 2),
            "ei": round(cra_total(items, "esi", provinces) + cra_total(items, "employer_esi", provinces), 2),
            "owed": owed, "dueDate": remittance_due_date(year, month).isoformat(),
            "paid": amount_paid if amount_paid is not None else NOT_RECORDED,
            "paidOn": ", ".join(p.get("paidDate") or "" for p in recorded) if recorded else None,
            "confirmation": ", ".join(p.get("confirmationNumber") or "" for p in recorded).strip(", ") or None if recorded else None,
            "difference": round(owed - amount_paid, 2) if amount_paid is not None else None,
        })
    return out


MONTHLY_COLUMNS = [["month", "Month", "text"], ["employees", "Employees paid", "number"],
                   ["tax", "Income tax", "currency"], ["cpp", "CPP (employee + employer)", "currency"],
                   ["ei", "EI (employee + employer)", "currency"], ["owed", "Remittance owed", "currency"],
                   ["dueDate", "Due", "date"], ["paid", "Paid (recorded)", "currency"], ["paidOn", "Paid on", "text"],
                   ["confirmation", "Confirmation", "text"], ["difference", "Owed – paid", "currency"]]

PAYMENT_FIX = "Reports → Canada → Statutory records → CRA remittance payment"


def _is_qc(item, provinces: dict) -> bool:
    return (provinces.get(item.employee_id) or "").upper() == "QC"


def pd7a_sections(rows: list, provinces: dict, payments: list, months: list) -> dict:
    """Specimen page 5 (2026-12-22): the components owed to the CRA for each pay date (employee / employer CPP and
    EI, income tax outside Québec, federal tax of Québec employees) and what is due per pay date, plus the header
    (remitter type, due date, paid). Same finalized payslips and CRA rules as the monthly table."""
    by_date: dict = {}
    for item, run, when in rows:
        by_date.setdefault(when, []).append((item, run))
    dates = sorted(by_date)

    def components(items):
        outside = [i for i in items if not _is_qc(i, provinces)]
        inside = [i for i in items if _is_qc(i, provinces)]
        return [
            ("Employee CPP (incl. CPP2) – outside Québec",
             round(cra_total(items, "social_security", provinces) + cra_total(items, "cpp2", provinces), 2)),
            ("Employer CPP (incl. CPP2) – outside Québec",
             round(cra_total(items, "employer_social_security", provinces) + cra_total(items, "employer_cpp2", provinces), 2)),
            ("Employee EI", cra_total(items, "esi", provinces)),
            ("Employer EI", cra_total(items, "employer_esi", provinces)),
            ("Income tax withheld – outside Québec (federal + provincial)", _money(outside, "tds")),
            ("Federal income tax withheld – Québec employees", _money(inside, "federal_income_tax")),
        ]

    columns = [["component", "Component", "text"]]
    per_date = {}
    for n, when in enumerate(dates):
        columns.append([f"d{n}", when.isoformat(), "currency"])
        per_date[n] = components([i for i, _r in by_date[when]])
    columns.append(["total", "Total", "currency"])
    all_items = [item for item, _run, _when in rows]
    total_components = components(all_items)
    table = []
    for k, (label, total) in enumerate(total_components):
        row = {"component": label, "total": total}
        for n in per_date:
            row[f"d{n}"] = per_date[n][k][1]
        table.append(row)
    total_row = {"component": "Total", "total": round(sum(v for _l, v in total_components), 2), "total_row": True}
    for n in per_date:
        total_row[f"d{n}"] = round(sum(v for _l, v in per_date[n]), 2)
    table.append(total_row)

    pay_dates = []
    for when in dates:
        items = [i for i, _r in by_date[when]]
        runs = {r.id: r for _i, r in by_date[when]}
        periods = ", ".join(sorted({f"{r.period_start:%d %b} – {r.period_end:%d %b %Y}" for r in runs.values()
                                    if getattr(r, "period_start", None) and getattr(r, "period_end", None)}))
        pay_dates.append({"payDate": when.isoformat(), "period": periods or None,
                          "employees": len({i.employee_id for i in items}),
                          "due": round(sum(cra_total(items, c, provinces) for c in CRA_REMITTED_COLUMNS), 2)})
    pay_dates.append({"payDate": "Total", "period": None, "employees": len({i.employee_id for i in all_items}),
                      "due": round(sum(r["due"] for r in pay_dates), 2), "total_row": True})

    paid = _payments_by_month(payments)
    month_labels = [date(y, m, 1).strftime("%B %Y") for y, m in months]
    due_dates = [remittance_due_date(y, m).isoformat() for y, m in months]
    paid_text = "; ".join(
        ", ".join(filter(None, [f"${float(p.get('amount') or 0):,.2f}", p.get("paidDate"), p.get("confirmationNumber")]))
        for y, m in months for p in paid.get(f"{y}-{m:02d}", [])) or NOT_RECORDED
    details = [
        {"key": "remitterType", "label": "Remitter type", "value": "Regular (monthly) – as assigned by the CRA"},
        {"key": "remittancePeriod", "label": "Remittance period", "value": ", ".join(month_labels)},
        {"key": "dueDate", "label": "Due date", "value": ", ".join(due_dates)},
        {"key": "paid", "label": "Paid", "value": paid_text},
    ]
    sections = [
        {"key": "components", "title": "Source deductions payable to the CRA (per pay date)", "kind": "table",
         "columns": columns, "rows": table,
         "note": "Québec employees: only federal income tax (and EI, when deducted) goes to the CRA; QPP, QPIP, "
                 "Québec income tax and the Health Services Fund go to Revenu Québec."},
        {"key": "payDates", "title": "Remittance summary by pay date", "kind": "table",
         "columns": [["payDate", "Pay date", "text"], ["period", "Pay period", "text"],
                     ["employees", "Employees paid", "number"], ["due", "Amount due", "currency"]],
         "rows": pay_dates},
    ]
    return {"formDetails": details, "formSections": sections}


def t4_summary(rows: list, provinces: dict, payments: list, year: int) -> dict:
    """T4 Summary boxes for a calendar year: totals of the year's T4 slips
    (finalized payroll; Québec QPP / QPIP left out as on the slips) and box 82
    from the CRA payments recorded for the year."""
    items = [item for item, _run, _when in rows]
    t = lambda column: cra_total(items, column, provinces)
    boxes = {"88": len({i.employee_id for i in items}), "14": _income_tax_money(items), "16": t("social_security"),
             "16A": t("cpp2"), "27": t("employer_social_security"), "27A": t("employer_cpp2"), "18": t("esi"),
             "19": t("employer_esi"), "20": t("employee_pension"), "22": t("tds")}
    boxes["80"] = round(sum(boxes[b] for b in ("16", "16A", "27", "27A", "18", "19", "22")), 2)
    months = [(year, m) for m in range(1, 13)]
    monthly = monthly_remittance_rows(rows, provinces, payments, months)
    recorded = [r["paid"] for r in monthly if r["paid"] != NOT_RECORDED]
    boxes["82"] = round(sum(recorded), 2) if recorded else None
    difference = round(boxes["80"] - boxes["82"], 2) if boxes["82"] is not None else None
    boxes["84"] = -difference if difference is not None and difference < 0 else (0.0 if difference is not None else None)
    boxes["86"] = difference if difference is not None and difference > 0 else (0.0 if difference is not None else None)
    warnings = []
    if boxes["82"] is None:
        warnings.append({"level": "WARNING", "code": "REMITTANCES_NOT_RECORDED",
                         "message": f"Box 82 is blank: no CRA payments are recorded for {year}, so the balance due / "
                                    f"overpayment can't be worked out. Record them under {PAYMENT_FIX}."})
    elif any(r["paid"] == NOT_RECORDED and r["owed"] for r in monthly):
        missing = ", ".join(r["month"] for r in monthly if r["paid"] == NOT_RECORDED and r["owed"])
        warnings.append({"level": "WARNING", "code": "REMITTANCE_MONTHS_MISSING",
                         "message": f"No CRA payment is recorded for {missing}. Add them under {PAYMENT_FIX}."})
    if any((provinces.get(i.employee_id) or "").upper() == "QC" for i in items):
        warnings.append({"level": "INFO", "code": "QC_EMPLOYEES",
                         "message": "Québec employees' QPP and QPIP are paid to Revenu Québec (RL-1 Summary) and are "
                                    "not included in the CPP / EI boxes here."})
    descriptions = [("14", "Employment income"),
                    ("16", "Employees' CPP contributions"), ("16A", "Employees' second CPP contributions"),
                    ("27", "Employer's CPP contributions"), ("27A", "Employer's second CPP contributions"),
                    ("18", "Employees' EI premiums"), ("19", "Employer's EI premiums"),
                    ("20", "Registered pension plan (RPP) contributions"), ("22", "Income tax deducted"),
                    ("80", "Total deductions reported (16 + 16A + 27 + 27A + 18 + 19 + 22)"),
                    ("82", "Minus: remittances"), ("84", "Overpayment"), ("86", "Balance due")]
    table = [{"box": b, "description": d,
              "amount": boxes[b] if boxes[b] is not None else NOT_RECORDED} for b, d in descriptions]
    # Specimen page 8 (2026-12-22): slips by province, one line per slip, and the reconciliation to the CRA account.
    by_employee: dict = {}
    for item in items:
        by_employee.setdefault(item.employee_id, []).append(item)
    slip_rows, by_province = [], {}
    for employee_id, mine in sorted(by_employee.items(), key=lambda kv: (kv[1][0].employee_name or "").lower()):
        qc = _is_qc(mine[0], provinces)
        province = (provinces.get(employee_id) or "").upper() or "—"
        by_province[province] = by_province.get(province, 0) + 1
        slip_rows.append({"employee": mine[0].employee_name, "province": province, "box14": _income_tax_money(mine),
                          "box16": 0.0 if qc else _money(mine, "social_security"),
                          "box18": NOT_RECORDED if qc else _money(mine, "esi"),
                          "box22": round(sum(_cra_value(i, "tds", qc) for i in mine), 2)})
    slip_rows.append({"employee": "Total", "province": None, "box14": boxes["14"], "box16": boxes["16"],
                      "box18": boxes["18"], "box22": boxes["22"], "total_row": True})
    split = ", ".join(f"{n} {p}" for p, n in sorted(by_province.items()))
    reconciliation = [
        {"item": "Employer CPP (incl. CPP2)", "amount": round(boxes["27"] + boxes["27A"], 2)},
        {"item": "Employer EI", "amount": boxes["19"]},
        {"item": "Total deductions reported (box 80)", "amount": boxes["80"], "total_row": True},
        {"item": "Total CRA remittances recorded for the year (box 82)",
         "amount": boxes["82"] if boxes["82"] is not None else NOT_RECORDED},
        {"item": "Difference", "amount": difference if difference is not None else NOT_RECORDED, "total_row": True},
    ]
    return {
        "boxes": boxes, "warnings": warnings,
        "formDetails": [{"key": "slips", "label": "Total number of T4 slips filed (box 88)",
                         "value": f"{boxes['88']} ({split})" if split else boxes["88"]}],
        "formSections": [
            {"key": "boxes", "title": "T4 Summary", "kind": "table",
             "columns": [["box", "Box", "text"], ["description", "Description", "text"], ["amount", "Amount", "currency"]],
             "rows": table},
            {"key": "reconciliation", "title": "Reconciliation to the CRA payroll account", "kind": "table",
             "columns": [["item", "Item", "text"], ["amount", "Amount", "currency"]], "rows": reconciliation,
             "note": "Québec employees' QPP, QPIP and Québec income tax are remitted to Revenu Québec and are not in "
                     "these totals."},
            {"key": "slips", "title": "Slip detail", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["province", "Province", "text"],
                         ["box14", "Box 14", "currency"], ["box16", "Box 16 CPP", "currency"],
                         ["box18", "Box 18 EI", "currency"], ["box22", "Box 22 tax", "currency"]],
             "rows": slip_rows},
            {"key": "months", "title": "Remittances by month", "kind": "table", "columns": MONTHLY_COLUMNS,
             "rows": monthly, "note": f"Payments come from {PAYMENT_FIX}; months are by pay date."},
        ],
    }


# ── P2 (2026-12-22): Revenu Québec source deductions return + RL-1 Summary (specimen Category A) ──────────────────
# Québec employees only. Same finalized payslips; QPP / QPIP / Québec income tax and the employer's Health Services
# Fund (HSF) and labour standards (CNT) contributions are what Revenu Québec is owed. Nothing here changes payroll.

RQ_PAYMENT_FIX = "Reports → Canada → Statutory records → Revenu Québec remittance payment"
_RQ_FIX_LABEL = "Revenu Québec identification number"

# (key, label, how the amount is worked out from a list of Québec payslips)
RQ_COMPONENTS = [
    ("qppEmployee", "QPP – employee (incl. QPP2)", lambda items: round(_money(items, "social_security") + _money(items, "cpp2"), 2)),
    ("qppEmployer", "QPP – employer (incl. QPP2)",
     lambda items: round(_money(items, "employer_social_security") + _money(items, "employer_cpp2"), 2)),
    ("qpipEmployee", "QPIP – employee", lambda items: _money(items, "esi")),
    ("qpipEmployer", "QPIP – employer", lambda items: _money(items, "employer_esi")),
    ("qcTax", "Québec income tax withheld", lambda items: _money(items, "state_income_tax")),
    ("hsf", "Health Services Fund (employer)", lambda items: _money(items, "employer_qc_hsf")),
    ("cnt", "Labour standards contribution – CNT (employer)", lambda items: _money(items, "employer_qc_labour_standards")),
]


def require_rq_id(form_name: str, employer_ids: dict) -> str:
    """The Revenu Québec identification number the return / RL-1 Summary is filed under; refuses that report (never
    payroll) with where to add it."""
    from app.modules.payroll.service import employer_reference_value
    number = employer_reference_value("ca_rq_identification_number", employer_ids)
    if not number:
        raise BadRequestException(
            f"{form_name} can't be produced: your {_RQ_FIX_LABEL} isn't set. Revenu Québec identifies the employer "
            f"by it. Add it under {_FIX.format(label=_RQ_FIX_LABEL)}, then generate again. Payroll is not affected."
        )
    return number


def _qc_rows(rows: list, provinces: dict) -> list:
    return [(item, run, when) for item, run, when in rows if _is_qc(item, provinces)]


def _paid_text(records: list) -> str:
    return "; ".join(", ".join(filter(None, [f"${float(p.get('amount') or 0):,.2f}", p.get("paidDate"),
                                              p.get("confirmationNumber")])) for p in records) or NOT_RECORDED


def rq_return_sections(rows: list, provinces: dict, payments: list, year: int, month: int) -> dict:
    """Revenu Québec source deductions and employer contributions for one month (by pay date): the components per
    pay date, the month's total, the due date (15th of the next month) and the payments recorded for it."""
    qc = _qc_rows(rows, provinces)
    by_date: dict = {}
    for item, _run, when in qc:
        by_date.setdefault(when, []).append(item)
    dates = sorted(by_date)
    columns = [["component", "Component", "text"]] + [[f"d{n}", d.isoformat(), "currency"] for n, d in enumerate(dates)] \
        + [["total", "Total", "currency"]]
    all_items = [i for i, _r, _w in qc]
    table = []
    for key, label, amount in RQ_COMPONENTS:
        row = {"component": label, "key": key, "total": amount(all_items)}
        for n, d in enumerate(dates):
            row[f"d{n}"] = amount(by_date[d])
        table.append(row)
    total_due = round(sum(r["total"] for r in table), 2)
    total_row = {"component": "Total", "total": total_due}
    for n in range(len(dates)):
        total_row[f"d{n}"] = round(sum(r[f"d{n}"] for r in table), 2)
    table.append(total_row)

    recorded = _payments_by_month(payments).get(f"{year}-{month:02d}") or []
    paid = round(sum(float(p.get("amount") or 0) for p in recorded), 2) if recorded else None
    due_date = remittance_due_date(year, month)
    summary = [
        {"key": "due", "label": "Amount due to Revenu Québec", "value": total_due, "type": "currency"},
        {"key": "dueDate", "label": "Due date", "value": due_date.isoformat()},
        {"key": "paid", "label": "Paid (recorded)", "value": paid if paid is not None else NOT_RECORDED, "type": "currency"},
        {"key": "balance", "label": "Balance (due – paid)",
         "value": round(total_due - paid, 2) if paid is not None else NOT_RECORDED, "type": "currency"},
    ]
    warnings = []
    if not qc:
        warnings.append({"level": "INFO", "code": "NO_QC_PAY",
                         "message": f"No Québec employee was paid in {date(year, month, 1):%B %Y}: nothing is due to "
                                    "Revenu Québec for this month (a nil remittance may still be required)."})
    elif paid is None and total_due:
        warnings.append({"level": "WARNING", "code": "RQ_PAYMENT_NOT_RECORDED",
                         "message": f"No Revenu Québec payment is recorded for {year}-{month:02d}. Record it under "
                                    f"{RQ_PAYMENT_FIX} once paid."})
    return {
        "totalDue": total_due, "employeeCount": len({i.employee_id for i in all_items}), "warnings": warnings,
        "formDetails": [
            {"key": "remitterType", "label": "Remitter type", "value": "Regular (monthly)"},
            {"key": "period", "label": "Remittance period", "value": date(year, month, 1).strftime("%B %Y")},
            {"key": "dueDate", "label": "Due date", "value": due_date.isoformat()},
            {"key": "paidDetail", "label": "Payments recorded", "value": _paid_text(recorded)},
        ],
        "formSections": [
            {"key": "components", "title": "Source deductions and employer contributions (per pay date)",
             "kind": "table", "columns": columns, "rows": table,
             "note": "Québec employees only. Their federal income tax (and EI) is remitted to the CRA on the PD7A."},
            {"key": "summary", "title": "Remittance summary", "kind": "rows", "rows": summary},
        ],
    }


def rl1_summary(rows: list, provinces: dict, payments: list, year: int) -> dict:
    """RL-1 Summary for a calendar year: the totals of the year's RL-1 slips (Québec employees), the employer's QPP,
    QPIP, HSF and CNT contributions, and the reconciliation with the Revenu Québec payments recorded for the year."""
    qc = _qc_rows(rows, provinces)
    items = [i for i, _r, _w in qc]
    by_employee: dict = {}
    for item in items:
        by_employee.setdefault(item.employee_id, []).append(item)
    slips = []
    for _eid, mine in sorted(by_employee.items(), key=lambda kv: (kv[1][0].employee_name or "").lower()):
        slips.append({"employee": mine[0].employee_name, "boxA": _income_tax_money(mine),
                      "boxB": round(_money(mine, "social_security") + _money(mine, "cpp2"), 2),
                      "boxE": _money(mine, "state_income_tax"), "boxH": _money(mine, "esi")})
    totals = {k: round(sum(s[k] for s in slips), 2) for k in ("boxA", "boxB", "boxE", "boxH")}
    slips.append({"employee": "Total", **totals})
    amounts = {key: amount(items) for key, _label, amount in RQ_COMPONENTS}
    total_contributions = round(sum(amounts.values()), 2)
    year_payments = [p for p in payments if p.period_key.startswith(f"{year}-")]
    paid = round(sum(float((p.data or {}).get("amount") or 0) for p in year_payments), 2) if year_payments else None
    lines = [
        ("slips", "Number of RL-1 slips", len(by_employee), None),
        ("boxA", "Employment income (box A)", totals["boxA"], "currency"),
        ("boxB", "QPP contributions – employees (box B)", totals["boxB"], "currency"),
        ("boxC", "Employment insurance premiums (box C)", NOT_RECORDED, "currency"),
        ("boxE", "Québec income tax withheld (box E)", totals["boxE"], "currency"),
        ("boxH", "QPIP premiums – employees (box H)", totals["boxH"], "currency"),
        ("qppEmployer", "QPP contributions – employer", amounts["qppEmployer"], "currency"),
        ("qpipEmployer", "QPIP premiums – employer", amounts["qpipEmployer"], "currency"),
        ("hsf", "Health Services Fund contribution", amounts["hsf"], "currency"),
        ("cnt", "Labour standards contribution (CNT)", amounts["cnt"], "currency"),
        ("total", "Total source deductions and contributions", total_contributions, "currency"),
        ("paid", "Remittances recorded for the year", paid if paid is not None else NOT_RECORDED, "currency"),
        ("balance", "Balance due (+) / overpayment (–)",
         round(total_contributions - paid, 2) if paid is not None else NOT_RECORDED, "currency"),
    ]
    warnings = [QC_EI_WARNING] if items else []
    if paid is None and total_contributions:
        warnings.append({"level": "WARNING", "code": "RQ_PAYMENTS_NOT_RECORDED",
                         "message": f"No Revenu Québec payments are recorded for {year}, so the balance can't be "
                                    f"worked out. Record them under {RQ_PAYMENT_FIX}."})
    return {
        "totals": {k: v for k, _l, v, _t in lines}, "warnings": warnings,
        "formSections": [
            {"key": "summary", "title": "RL-1 Summary", "kind": "rows",
             "rows": [{"key": k, "label": l, "value": v, **({"type": t} if t else {})} for k, l, v, t in lines]},
            {"key": "slips", "title": "RL-1 slips", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["boxA", "Box A", "currency"], ["boxB", "Box B QPP", "currency"],
                         ["boxE", "Box E tax", "currency"], ["boxH", "Box H QPIP", "currency"]],
             "rows": slips},
        ],
    }


# ── P3 (2026-12-22): CPP / QPP, CPP2 and EI / QPIP reconciliation (specimen Category B) ─────────────────────────────
# Per employee for the year (or a payroll period): what payroll deducted and the employer matched, the yearly maximum
# from the Active Canada pack (same keys the calculation uses), and checks. Report only - nothing is recalculated.

_CENT = 0.01


def _max_status(total: float, maximum, dated: list, label: str) -> str:
    """Under / at / over the yearly maximum; `dated` is [(pay date, amount)] in date order."""
    if maximum is None:
        return f"{label} maximum not configured"
    maximum = float(maximum)
    if total > maximum + _CENT:
        return f"Over maximum by ${total - maximum:,.2f}: refund on the employee's return / adjust before year end"
    if abs(total - maximum) <= _CENT:
        running = 0.0
        for when, amount in dated:
            running += amount
            if running >= maximum - _CENT:
                return f"Reached maximum on {when.isoformat()}"
    return "Under maximum"


def cpp_ei_reconciliation(rows: list, provinces: dict, maximums: dict) -> dict:
    """`maximums`: {"cpp", "cpp2", "ei", "qpp", "qpip"} -> yearly employee maximum (None when not configured)."""
    by_employee: dict = {}
    for item, _run, when in sorted(rows, key=lambda r: r[2]):
        by_employee.setdefault(item.employee_id, []).append((item, when))
    pension_rows, insurance_rows, warnings = [], [], []
    flagged = False
    for employee_id, mine in sorted(by_employee.items(), key=lambda kv: (kv[1][0][0].employee_name or "").lower()):
        items = [i for i, _w in mine]
        qc = _is_qc(items[0], provinces)
        name = items[0].employee_name
        pension, employer_pension = _money(items, "social_security"), _money(items, "employer_social_security")
        cpp2, employer_cpp2 = _money(items, "cpp2"), _money(items, "employer_cpp2")
        premium, employer_premium = _money(items, "esi"), _money(items, "employer_esi")
        tolerance = _CENT * len(items)
        pension_ok = abs(pension - employer_pension) <= tolerance and abs(cpp2 - employer_cpp2) <= tolerance
        premium_ok = abs(employer_premium - round(premium * 1.4, 2)) <= tolerance
        pension_status = _max_status(pension, maximums.get("qpp" if qc else "cpp"),
                                     [(w, float(i.social_security or 0)) for i, w in mine], "QPP" if qc else "CPP")
        cpp2_status = _max_status(cpp2, maximums.get("cpp2"), [(w, float(i.cpp2 or 0)) for i, w in mine],
                                  "QPP2" if qc else "CPP2")
        premium_status = _max_status(premium, maximums.get("qpip" if qc else "ei"),
                                     [(w, float(i.esi or 0)) for i, w in mine], "QPIP" if qc else "EI")
        flagged = flagged or not (pension_ok and premium_ok) or any(
            s.startswith("Over") for s in (pension_status, cpp2_status, premium_status))
        pension_rows.append({
            "employee": name, "plan": "QPP" if qc else "CPP",
            "pensionable": _recorded_total(items, ("qpp", "cpp") if qc else ("cpp",)),
            "employee1": pension, "employer1": employer_pension, "employee2": cpp2, "employer2": employer_cpp2,
            "check": "OK – employer matches" if pension_ok else "Mismatch – employer should equal employee",
            "maximum": pension_status if cpp2_status == "Under maximum" else f"{pension_status}; second tier: {cpp2_status}",
        })
        insurance_rows.append({
            "employee": name, "plan": "QPIP" if qc else "EI",
            "insurable": _recorded_total(items, ("qpip", "ei") if qc else ("ei",)),
            "employeePremium": premium, "employerPremium": employer_premium,
            "check": "OK – employer is 1.4 × employee" if premium_ok else "Mismatch – employer should be 1.4 × employee",
            "maximum": premium_status,
            "ei": "Not deducted (payroll deducts QPIP only)" if qc else "Deducted",
        })
    totals = lambda rows_, keys: {k: round(sum(r[k] for r in rows_), 2) for k in keys}
    pension_rows.append({"employee": "Total", "plan": None, "pensionable": None,
                         **totals(pension_rows, ("employee1", "employer1", "employee2", "employer2"))})
    insurance_rows.append({"employee": "Total", "plan": None, "insurable": None,
                           **totals(insurance_rows, ("employeePremium", "employerPremium"))})
    if any(_is_qc(i, provinces) for i, _r, _w in rows):
        warnings.append(QC_EI_WARNING)
    missing = [k.upper() for k, v in maximums.items() if v is None]
    if missing:
        warnings.append({"level": "WARNING", "code": "MAXIMUM_NOT_CONFIGURED",
                         "message": f"The yearly maximum for {', '.join(missing)} can't be worked out because its rate "
                                    "isn't configured in the Active Canada pack (Super Admin → Jurisdictions → Canada). "
                                    "Those employees show \"maximum not configured\"."})
    if flagged:
        warnings.append({"level": "WARNING", "code": "RECONCILIATION_DIFFERENCES",
                         "message": "Some lines don't reconcile (see the Check and Maximum columns). Review those "
                                    "employees' payslips before filing the T4 / RL-1."})
    max_rows = [{"item": label, "amount": float(maximums[key]) if maximums.get(key) is not None else NOT_RECORDED}
                for key, label in (("cpp", "CPP – employee maximum"), ("cpp2", "CPP2 / QPP2 – employee maximum"),
                                   ("ei", "EI – employee maximum"), ("qpp", "QPP – employee maximum"),
                                   ("qpip", "QPIP – employee maximum"))]
    return {
        "warnings": warnings, "employeeCount": len(by_employee),
        "totals": {"pensionEmployee": pension_rows[-1]["employee1"], "pensionEmployer": pension_rows[-1]["employer1"],
                   "cpp2Employee": pension_rows[-1]["employee2"], "cpp2Employer": pension_rows[-1]["employer2"],
                   "premiumEmployee": insurance_rows[-1]["employeePremium"],
                   "premiumEmployer": insurance_rows[-1]["employerPremium"]},
        "formSections": [
            {"key": "pension", "title": "CPP / QPP and CPP2 / QPP2", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["plan", "Plan", "text"],
                         ["pensionable", "Pensionable earnings", "currency"], ["employee1", "Employee", "currency"],
                         ["employer1", "Employer", "currency"], ["employee2", "Employee (2nd tier)", "currency"],
                         ["employer2", "Employer (2nd tier)", "currency"], ["check", "Check", "text"],
                         ["maximum", "Maximum", "text"]],
             "rows": pension_rows},
            {"key": "insurance", "title": "EI / QPIP", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["plan", "Plan", "text"],
                         ["insurable", "Insurable earnings", "currency"], ["employeePremium", "Employee", "currency"],
                         ["employerPremium", "Employer", "currency"], ["check", "Check", "text"],
                         ["maximum", "Maximum", "text"], ["ei", "EI", "text"]],
             "rows": insurance_rows},
            {"key": "maximums", "title": "Yearly maximums (Active Canada pack)", "kind": "table",
             "columns": [["item", "Item", "text"], ["amount", "Amount", "currency"]], "rows": max_rows},
        ],
    }


# ── P4 (2026-12-22): T4A slips and T4A Summary from the "Contractor payment (T4A)" records (specimen Category A) ─────
# Contractors aren't paid through payroll, so every figure comes from CA_T4A_PAYMENT records typed in by the payer.

T4A_FIX = "Reports → Canada → Statutory records → Contractor payment (T4A)"
T4A_REPORTING_THRESHOLD = 500.0      # CRA: fees for services of $500 or less are reportable only if tax was deducted
_T4A_BOX_ORDER = ("048", "020", "028", "022")
T4A_BOX_LABEL_SHORT = {"048": "fees", "020": "commissions", "028": "other income", "022": "tax deducted"}


def _recipient_number_shown(number: Optional[str]) -> Optional[str]:
    """A 9-digit SIN is masked as on the T4 (XXX-XXX-123); a business number with its program account is shown."""
    from app.modules.payroll.service import _sin_masked
    if not number:
        return None
    return _sin_masked(number) if len(number) == 9 else number


def t4a_slips(records: list, year: int) -> dict:
    """One T4A slip per recipient for the year (boxes 048 / 020 / 028 / 022) and the T4A Summary totals."""
    from app.modules.payroll.statutory_records import T4A_BOXES

    slips, warnings = [], []
    for record in sorted(records, key=lambda r: ((r.data or {}).get("recipientName") or "").lower()):
        data = record.data or {}
        row = {"recipient": data.get("recipientName"), "recipientId": record.id,
               "number": _recipient_number_shown(data.get("recipientNumber")) or NOT_RECORDED,
               "province": data.get("province") or NOT_RECORDED, "address": data.get("address") or NOT_RECORDED}
        for box in _T4A_BOX_ORDER:
            row[f"box{box}"] = float(data.get(f"box{box}") or 0)
        slips.append(row)
        paid = row["box048"] + row["box020"] + row["box028"]
        if paid <= T4A_REPORTING_THRESHOLD and not row["box022"]:
            warnings.append({"level": "INFO", "code": "T4A_UNDER_THRESHOLD",
                             "message": f"{row['recipient']}: ${paid:,.2f} paid and no tax deducted. Amounts of $500 "
                                        "or less don't need a T4A unless tax was deducted; you may leave this slip out."})
        if data.get("province") == "QC":
            warnings.append({"level": "INFO", "code": "T4A_QC_RECIPIENT",
                             "message": f"{row['recipient']} is in Québec: Revenu Québec may also need an RL-1 slip "
                                        "for these payments."})
        if not data.get("recipientNumber"):
            warnings.append({"level": "WARNING", "code": "T4A_NUMBER_MISSING",
                             "message": f"{row['recipient']} has no SIN or business number. Add it by reversing the "
                                        f"record and recording it again under {T4A_FIX}."})
    totals = {f"box{b}": round(sum(s[f"box{b}"] for s in slips), 2) for b in _T4A_BOX_ORDER}
    columns = [["recipient", "Recipient", "text"], ["number", "SIN / business number", "text"],
               ["province", "Province", "text"]] + [[f"box{b}", f"Box {b} {T4A_BOX_LABEL_SHORT[b]}", "currency"]
                                                    for b in _T4A_BOX_ORDER]
    summary_rows = [{"key": "slips", "label": "Total number of T4A slips filed (box 088)", "value": len(slips)}] + [
        {"key": f"box{b}", "label": f"{T4A_BOXES[b]} (box {b})", "value": totals[f"box{b}"], "type": "currency"}
        for b in _T4A_BOX_ORDER]
    return {
        "slips": slips, "totals": totals, "count": len(slips), "warnings": warnings,
        "slipSection": {"key": "slips", "title": f"T4A slips {year}", "kind": "table", "columns": columns,
                        "rows": slips + [{"recipient": "Total", **totals}],
                        "note": "Contractor payments as recorded under Statutory records; payroll doesn't pay "
                                "contractors."},
        "summarySection": {"key": "summary", "title": "T4A Summary", "kind": "rows", "rows": summary_rows},
    }

