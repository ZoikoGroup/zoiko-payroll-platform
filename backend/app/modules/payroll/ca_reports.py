"""Canada T4 / RL-1 / ROE: the year, the employer numbers and the checks each
slip needs (UK/CA reports Phase 1, 2026-12-18).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips, and nothing
here changes how CPP, EI, QPP or tax is worked out. A missing employer number
refuses that slip with what is missing, why and where to add it; it never
blocks payroll.
"""
from datetime import date, timedelta
from typing import Optional

from app.core.exceptions import BadRequestException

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
# Block 16 wording: the same list the ROE record is checked against.
from app.modules.payroll.statutory_records import ROE_REASON_CODES as ROE_REASON_TEXT  # noqa: E402


def _money(items, column) -> float:
    return round(sum(float(getattr(i, column, 0) or 0) for i in items), 2)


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
            box("14", "Employment income", _money(items, "gross_pay")),
            box(*pension_box, _money(items, "social_security")),
            box("16A" if not is_qc else "17A", "Employee's second CPP/QPP contributions", _money(items, "cpp2")),
            box("18", "Employee's EI premiums", None if is_qc else _money(items, "esi")),
            box("20", "RPP contributions", _money(items, "employee_pension")),
            box("22", "Income tax deducted", _money(items, "tds")),
            box("24", "EI insurable earnings", None if is_qc else insurable),
            box("26", "CPP/QPP pensionable earnings", pensionable),
            box("44", "Union dues", None), box("46", "Charitable donations", None),
            box("52", "Pension adjustment", None),
        ]
        if is_qc:
            boxes.insert(4, box("55", "Employee's PPIP premiums", _money(items, "esi")))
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
        boxes = [
            box("A", "Employment income", _money(items, "gross_pay")),
            box("B", "QPP contributions", round(_money(items, "social_security") + _money(items, "cpp2"), 2)),
            box("E", "Québec income tax withheld",
                _money(items, "state_income_tax") if any(v is not None for v in state_tax) else None),
            box("G", "Pensionable salary under the QPP", _recorded_total(items, ("qpp", "cpp"))),
            box("H", "QPIP premium", _money(items, "esi")),
            box("I", "Eligible salary under the QPIP", _recorded_total(items, ("qpip", "ei"))),
        ]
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
                    "earnings": round(float(item.gross_pay or 0), 2)}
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
    return {"formDetails": details, "formSections": sections}
