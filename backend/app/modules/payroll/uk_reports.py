"""UK P45 / P60: the year, the employer references and the checks each
certificate needs (UK/CA reports Phase 1, 2026-12-18).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips, and nothing
here changes how PAYE or NI is worked out. A missing reference refuses the
certificate with what is missing, why and where to add it; it never blocks
payroll.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from app.core.exceptions import BadRequestException
from app.modules.payroll.overtime_service import income_tax_pay

UK_PAYSLIP_COUNTRY_CODES = ("UK", "GB")

PAYE_REFERENCE_FIX = ("My Organization → Edit organization → Tax & registration → Employer PAYE Reference "
                      "(or Company Compliance → Tax identifiers)")


def uk_tax_year(on: date) -> tuple:
    """(6 April, 5 April, "2026-27") of the UK tax year containing `on`."""
    start_year = on.year if (on.month, on.day) >= (4, 6) else on.year - 1
    return date(start_year, 4, 6), date(start_year + 1, 4, 5), f"{start_year}-{str(start_year + 1)[-2:]}"


def certificate_context(report_type: str, employee, as_of_date: Optional[date], employer_ids: dict) -> dict:
    """Year bounds, employer references, warnings and the employee values a
    P45 / P60 shows. Raises BadRequestException when the certificate can't be
    produced (no PAYE reference)."""
    from app.modules.payroll.service import employer_reference_value
    from app.modules.payroll.employee_validation import mask_identifier

    leaving = getattr(employee, "date_of_leaving", None)
    on = as_of_date or (leaving if report_type == "P45" else None) or date.today()
    start, year_end, label = uk_tax_year(on)
    end = on if report_type == "P45" else year_end

    paye_reference = employer_reference_value("paye_reference", employer_ids)
    if not paye_reference:
        raise BadRequestException(
            f"{report_type} can't be produced: your employer PAYE reference isn't set. HMRC requires it on every "
            f"{report_type}. Add it under {PAYE_REFERENCE_FIX}, then generate again. Payroll is not affected."
        )
    warnings = []
    nino = ((getattr(employee, "compliance_fields", None) or {}).get("nino") or "").strip()
    if not nino:
        warnings.append({"level": "WARNING", "code": "NINO_MISSING",
                         "message": f"{employee.name} has no National Insurance number, so it is left blank. "
                                    "Add it under Employees → edit employee → National Insurance number."})
    if report_type == "P45" and not leaving:
        warnings.append({"level": "WARNING", "code": "LEAVING_DATE_MISSING",
                         "message": f"{employee.name} has no leaving date, so the P45 uses {on.isoformat()}. "
                                    "Record it under Employees → edit employee → Date of leaving."})
    return {
        "periodStart": start, "periodEnd": end, "yearLabel": label,
        "countryCodes": UK_PAYSLIP_COUNTRY_CODES,
        # P60 / P45 certify the pay of the year: refuse when there is none.
        "requirePay": report_type == "P60",
        "noPayFix": "Approve this tax year's payroll run(s) under Payroll → Runs, then generate again.",
        "periodText": f"tax year {label} ({start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')})",
        "employerReferences": {
            "paye_reference": paye_reference,
            "accounts_office_reference": employer_reference_value("accounts_office_reference", employer_ids),
        },
        "fieldOverrides": {
            "employer_paye_reference": paye_reference,
            "employer_accounts_office_reference": employer_reference_value("accounts_office_reference",
                                                                           employer_ids),
        },
        "employeeOverrides": {"nino": mask_identifier(nino) if nino else None},
        "warnings": warnings,
        "extra": {"leavingDate": on.isoformat()} if report_type == "P45" else {},
    }


# ── Phase 2: the sample's sections, from stored payroll / employee data ──────
NOT_RECORDED = "Not recorded"


def _money(items, column) -> float:
    return round(sum(float(getattr(i, column, 0) or 0) for i in items), 2)


def _split_name(name: str) -> tuple:
    parts = (name or "").strip().split()
    return (parts[-1], " ".join(parts[:-1])) if len(parts) > 1 else ((parts[0] if parts else ""), "")


def _loan_plan(employee) -> Optional[str]:
    plan = (getattr(employee, "study_loan_plan", None) or "").strip()
    return None if not plan or plan.upper() in ("NONE", "NO", "0") else plan


def _is_postgrad(plan: Optional[str]) -> bool:
    return bool(plan) and "POSTGRAD" in plan.upper()


def loan_plan_name(plan: Optional[str]) -> Optional[str]:
    """The plan as HMRC names it ("Plan 2", "Postgraduate loan"), never the stored code (UK_PLAN2 / PLAN_2 / UK_POSTGRAD)
    (Bug 31, 2027-01-01)."""
    if not plan:
        return None
    if _is_postgrad(plan):
        return "Postgraduate loan"
    code = plan.upper().replace("UK_", "").replace("_", "").replace(" ", "")
    return f"Plan {code[4:]}" if code.startswith("PLAN") and code[4:] else plan


def _loan_amounts(items, plan: Optional[str]) -> tuple:
    """(student loan, postgraduate loan) deducted. An employee whose only loan is the Postgraduate Loan has it deducted
    through the single loan field (engine: study_loan_plan == "UK_POSTGRAD"), so it is a postgraduate amount."""
    student, postgrad = _money(items, "study_loan_deduction"), _money(items, "postgrad_loan_deduction")
    return (0.0, round(student + postgrad, 2)) if _is_postgrad(plan) else (student, postgrad)


def _previous(records: list) -> tuple:
    """(pay, tax) from the recorded previous employment(s) of the tax year; None when nothing is recorded."""
    if not records:
        return None, None
    return (round(sum(float(r.get("pay") or 0) for r in records), 2),
            round(sum(float(r.get("tax") or 0) for r in records), 2))


def form_sections(report_type: str, employee, rows: list, ctx: dict, employer: dict, employer_ids: dict,
                  records: Optional[list] = None, ni_bands: Optional[dict] = None, statutory_pay=None) -> dict:
    """formDetails / formSections in the sample's order (P60 page 4, P45 page 5).
    Every figure is a total of finalized payslips or a value already on the
    employee record; anything not stored says "Not recorded", never 0."""
    from app.modules.payroll.caribbean_reports import EMPLOYEE_FIX, warning

    items = [item for item, _run, _when in rows]
    surname, forenames = _split_name(employee.name)
    tax_code = getattr(employee, "tax_code", None) or None
    ni_letter = (getattr(employee, "ni_category", None) or "").strip().upper() or None
    form_warnings = []
    if report_type == "P60" and not ni_letter:
        # Payroll works out NI for an employee with no category at the standard (category A) rates, so that is the
        # letter this employment's contributions were worked out under (Bug 31, 2027-01-01).
        ni_letter = "A"
        form_warnings.append(warning(
            "WARNING", "NI_LETTER_NOT_SET",
            f"{employee.name} has no NI category letter saved, so payroll used the standard category A rates and the "
            f"P60 shows A. If another letter applies, set it under {EMPLOYEE_FIX} and generate again.",
            [{"employeeId": employee.id, "employeeName": employee.name}]))
    gross, tax = round(float(sum((income_tax_pay(i) for i in items), Decimal("0"))), 2), _money(items, "tds")
    prev_pay, prev_tax = _previous(records or [])
    refs = ctx["employerReferences"]
    details = [
        {"key": "surname", "label": "Surname", "value": surname},
        {"key": "forenames", "label": "Forenames" if report_type == "P60" else "First names", "value": forenames},
        {"key": "nino", "label": "National Insurance number", "value": ctx["employeeOverrides"].get("nino")},
        {"key": "worksNumber", "label": "Works number", "value": getattr(employee, "employee_code", None)},
        {"key": "payeReference", "label": "Employer's PAYE reference", "value": refs.get("paye_reference")},
        {"key": "employer", "label": "Employer", "value": ", ".join(v for v in (employer.get("name"), employer.get("address")) if v) or None},
    ]
    sections = []
    if report_type == "P60":
        details.append({"key": "taxYear", "label": "Tax year to", "value": ctx["periodEnd"].strftime("%d %B %Y")})
        sections.append({
            "key": "payAndTax", "title": "Pay and Income Tax details", "kind": "table",
            "columns": [["item", "", "text"], ["pay", "Pay", "currency"], ["tax", "Tax deducted", "currency"]],
            "rows": [
                {"item": "In previous employment(s)", "pay": NOT_RECORDED if prev_pay is None else prev_pay,
                 "tax": NOT_RECORDED if prev_tax is None else prev_tax},
                {"item": "In this employment", "pay": gross, "tax": tax},
                {"item": "Total for year" if prev_pay is not None else "Total for year (this employment only)",
                 "pay": round(gross + (prev_pay or 0), 2), "tax": round(tax + (prev_tax or 0), 2)},
            ],
        })
        sections.append({
            "key": "niContributions", "title": "National Insurance contributions in this employment", "kind": "table",
            "columns": [["niLetter", "NI letter", "text"], ["atLel", "Earnings at the LEL", "currency"],
                        ["lelToPt", "Earnings above LEL up to PT", "currency"],
                        ["ptToUel", "Earnings above PT up to UEL", "currency"],
                        ["contributions", "Employee's contributions", "currency"]],
            # Earnings bands: each payslip's pay against that period's LEL / PT / UEL (ni_earnings_bands); "Not recorded"
            # only when the caller could not work them out.
            "rows": [{"niLetter": ni_letter,
                      **({"atLel": ni_bands["atLel"], "lelToPt": ni_bands["lelToPt"], "ptToUel": ni_bands["ptToUel"]} if ni_bands
                         else {"atLel": NOT_RECORDED, "lelToPt": NOT_RECORDED, "ptToUel": NOT_RECORDED}),
                      "contributions": _money(items, "ni_employee")}],
            "note": "LEL = Lower Earnings Limit, PT = Primary Threshold, UEL = Upper Earnings Limit. The amounts are totals "
                    "for the year: each payslip's pay measured against that pay period's limits.",
        })
        plan = _loan_plan(employee)
        student_loan, postgrad_loan = _loan_amounts(items, plan)
        plan_name = None if _is_postgrad(plan) else loan_plan_name(plan)
        sections.append({
            "key": "otherDetails", "title": "Other details", "kind": "rows",
            "rows": [
                {"key": "finalTaxCode", "label": "Final tax code", "value": tax_code},
                {"key": "statutoryPayments", "label": "Statutory payments included in pay above",
                 **({"type": "currency", "value": round(float(statutory_pay), 2)} if statutory_pay else
                    {"value": "Nil" if statutory_pay is not None else NOT_RECORDED})},
                {"key": "studentLoan", "label": f"Student loan deductions{f' ({plan_name})' if plan_name else ''}",
                 "type": "currency", "value": student_loan},
                {"key": "postgradLoan", "label": "Postgraduate loan deductions", "type": "currency",
                 "value": postgrad_loan},
                {"key": "employeePension", "label": "Employee pension contributions", "type": "currency",
                 "value": _money(items, "employee_pension")},
                {"key": "employerNi", "label": "Employer National Insurance (for your records)", "type": "currency",
                 "value": _money(items, "employer_ni")},
            ],
        })
    else:
        dob = getattr(employee, "date_of_birth", None)
        details.append({"key": "dateOfBirth", "label": "Date of birth", "value": dob.isoformat() if dob else None})
        details.append({"key": "leavingDate", "label": "Leaving date", "value": ctx["periodEnd"].isoformat()})
        last = rows[-1] if rows else None
        last_pay = (f"{last[2].isoformat()} / Month {last[0].tax_month}" if last and last[0].tax_month
                    else (last[2].isoformat() if last else None))
        code = (tax_code or "").upper().replace(" ", "")
        week1 = None if not code else ("Yes" if code.endswith(("W1", "M1", "X")) else "No (cumulative)")
        sections.append({
            "key": "taxDetails", "title": "Tax details at leaving date", "kind": "rows",
            "rows": [
                {"key": "taxCode", "label": "Tax code at leaving date", "value": tax_code},
                {"key": "week1Month1", "label": "Week 1 / Month 1 basis applies", "value": week1},
                {"key": "lastPay", "label": "Last pay date / tax month in this employment", "value": last_pay},
                {"key": "totalPay", "label": "Total pay to date in this employment", "type": "currency", "value": gross},
                {"key": "totalTax", "label": "Total tax to date in this employment", "type": "currency", "value": tax},
                {"key": "previous", "label": "Pay and tax in previous employment this tax year",
                 "value": NOT_RECORDED if prev_pay is None
                 else ("Nil" if not (prev_pay or prev_tax) else f"Pay £{prev_pay:,.2f} / tax £{prev_tax:,.2f}")},
                {"key": "studentLoan", "label": "Student loan deductions to continue",
                 "value": (f"Yes ({loan_plan_name(_loan_plan(employee))})"
                           if _loan_plan(employee) and not _is_postgrad(_loan_plan(employee)) else "No")},
                {"key": "postgradLoan", "label": "Postgraduate loan deductions to continue",
                 "value": "Yes" if getattr(employee, "has_postgrad_loan", False) or _is_postgrad(_loan_plan(employee))
                 else "No"},
            ],
        })
        sections.append({
            "key": "employeeGuidance", "title": "What the employee should do", "kind": "text",
            "text": "Give Parts 2 and 3 to your new employer. If you do not have a new job straight away, keep the form safe and "
                    "use Part 1A if you claim Jobseeker's Allowance or tax back. If you cannot provide a P45 to a new employer, "
                    "they will ask you to complete a starter checklist instead.",
        })
        signatory = ", ".join(v for v in (employer_ids.get("signatory_name"), employer_ids.get("signatory_title")) if v)
        sections.append({
            "key": "declaration", "title": "Employer's declaration", "kind": "rows",
            "rows": [
                {"key": "signatory", "label": "Employer", "value": signatory or None},
                {"key": "date", "label": "Date", "value": date.today().isoformat()},
            ],
        })
    return {"formDetails": details, "formSections": sections, "formWarnings": form_warnings}


# ── Phase 4: employer-wide P32 and P11D / P11D(b) (UK/CA reports, 2026-12-18) ─
def require_paye_reference(form_name: str, employer_ids: dict) -> str:
    """The employer PAYE reference a P32 / P11D(b) is filed under; refuses that
    report (never payroll) with where to add it when it isn't set."""
    from app.modules.payroll.service import employer_reference_value

    reference = employer_reference_value("paye_reference", employer_ids)
    if not reference:
        raise BadRequestException(
            f"{form_name} can't be produced: your employer PAYE reference isn't set. HMRC identifies the employer by "
            f"it on every {form_name}. Add it under {PAYE_REFERENCE_FIX}, then generate again. Payroll is not affected."
        )
    return reference


def _round(value) -> float:
    return round(float(value or 0), 2)


def p32_sections(rows: list, tax_year: str, tax_month_of, due_date_of, *, ea_cap: Optional[Decimal] = None,
                 ea_note: Optional[str] = None, payments: Optional[dict] = None, today: Optional[date] = None) -> dict:
    """The employer payment record for a tax year: one line per tax month
    (6th - 5th) with PAYE, student / postgraduate loans and Class 1 NIC from
    finalized payslips paid in it, the amount due and its due date. EPS
    offsets (Employment Allowance, recovered statutory pay, CIS) are declared
    on the EPS and are not taken off here."""
    months = {m: {"paye": 0.0, "loans": 0.0, "niEmployee": 0.0, "niEmployer": 0.0, "employees": set(), "runs": {}}
              for m in range(1, 13)}
    for item, run, when in rows:
        bucket = months[tax_month_of(when)]
        if run is not None:
            # Bug 30 (2027-01-01): name the runs paid in the month, so an August run paid on 15 September is found in M06.
            label = (getattr(run, "period_label", None) or "").strip() or (
                run.period_start.strftime("%b %Y") if getattr(run, "period_start", None) else f"Run #{run.id}")
            bucket["runs"].setdefault(run.id, f"{label} (paid {when.day} {when.strftime('%b')})")
        bucket["paye"] += float(item.tds or 0)
        bucket["loans"] += float(item.study_loan_deduction or 0) + float(item.postgrad_loan_deduction or 0)
        bucket["niEmployee"] += float(item.ni_employee or 0)
        bucket["niEmployer"] += float(item.employer_ni or 0)
        bucket["employees"].add(item.employee_id)
    names = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr"]
    today = today or date.today()
    payments = payments or {}
    allowance_left = float(ea_cap) if ea_cap is not None else 0.0
    table, totals = [], {"paye": 0.0, "loans": 0.0, "niEmployee": 0.0, "niEmployer": 0.0, "nic": 0.0, "due": 0.0,
                         "employmentAllowance": 0.0, "netDue": 0.0, "paid": 0.0}
    for m in range(1, 13):
        b = months[m]
        nic = b["niEmployee"] + b["niEmployer"]
        due = b["paye"] + b["loans"] + nic
        # Employment Allowance comes off employer (secondary) NI, month by month, until the year's cap is used.
        allowance = min(allowance_left, b["niEmployer"])
        allowance_left -= allowance
        net = due - allowance
        paid = sum(float(p.get("amount") or 0) for p in payments.get(m, []))
        due_date = due_date_of(tax_year, m)
        status = ("Nil" if _round(net) == 0 and not paid else "Paid" if paid >= _round(net) - 0.005
                  else "Part paid" if paid > 0 else "Overdue" if due_date < today else "Due")
        row = {"taxMonth": f"M{m:02d} (6 {names[m - 1]} – 5 {names[m]})",
               "runs": "; ".join(b["runs"].values()) or None, "employees": len(b["employees"]),
               "paye": _round(b["paye"]), "loans": _round(b["loans"]), "niEmployee": _round(b["niEmployee"]),
               "niEmployer": _round(b["niEmployer"]), "nic": _round(nic), "due": _round(due),
               "employmentAllowance": _round(allowance), "netDue": _round(net), "paid": _round(paid),
               "dueDate": due_date.isoformat(), "status": status,
               "paidOn": max((p.get("paidDate") for p in payments.get(m, []) if p.get("paidDate")), default=None),
               "reference": ", ".join(p["reference"] for p in payments.get(m, []) if p.get("reference")) or None}
        for key in totals:
            totals[key] += row[key]
        table.append(row)
    totals = {k: _round(v) for k, v in totals.items()}
    table.append({"taxMonth": "Total for the year", "runs": None, "employees": None, **totals, "dueDate": None,
                  "status": None})
    money = lambda key, label: [key, label, "currency"]
    return {
        "totals": totals,
        "formSections": [{
            "key": "months", "title": "Employer payment record (P32)", "kind": "table",
            "columns": [["taxMonth", "Tax month", "text"], ["runs", "Payroll runs included", "text"],
                        ["employees", "Employees paid", "number"],
                        money("paye", "PAYE tax"), money("loans", "Student / postgraduate loans"),
                        money("niEmployee", "Employee NI"), money("niEmployer", "Employer NI"),
                        money("nic", "Total Class 1 NIC"), money("due", "Amount due"),
                        money("employmentAllowance", "Employment Allowance"), money("netDue", "Net due"),
                        ["dueDate", "Due (electronic)", "date"], money("paid", "Paid"), ["status", "Status", "text"]],
            "rows": table,
            "note": " ".join(filter(None, [
                "Each payment counts in the tax month (6th to 5th) of its pay date: a run for August paid on "
                "15 September is in M06, and a run paid in the previous tax year is on that year's P32.",
                ea_note, "Paid comes from the HMRC payments recorded under Reports → UK statutory records.",
                "Recovered statutory pay and CIS deductions are claimed on the EPS and are not taken off here."])),
        }],
    }


def p11d_sections(benefits: list, employees: dict, class_1a: dict) -> dict:
    """P11D lines per employee and the P11D(b) totals. `benefits` are active
    UK_P11D_BENEFIT records (typed-in cash equivalents; nothing here values a
    benefit); `class_1a` is the configured Class 1A charge on their total."""
    from app.modules.payroll.employee_validation import mask_identifier
    from app.modules.payroll.statutory_records import P11D_SECTIONS

    lines, per_employee = [], {}
    for record in benefits:
        employee = employees.get(record.employee_id)
        nino = ((getattr(employee, "compliance_fields", None) or {}).get("nino") or "").strip() if employee else ""
        amount = _round((record.data or {}).get("cashEquivalent"))
        section = (record.data or {}).get("section")
        lines.append({
            "employeeId": record.employee_id,
            "employee": employee.name if employee else f"Employee #{record.employee_id}",
            "employeeCode": getattr(employee, "employee_code", None), "nino": mask_identifier(nino) if nino else None,
            "section": f"{section} – {P11D_SECTIONS.get(section, '')}".strip(" –"),
            "description": (record.data or {}).get("description"), "cashEquivalent": amount,
        })
        per_employee[record.employee_id] = per_employee.get(record.employee_id, 0.0) + amount
    lines.sort(key=lambda r: (r["employee"] or "", r["section"]))
    total = _round(sum(per_employee.values()))
    charge = class_1a.get("charge_amount") if class_1a.get("eligible") else None
    by_employee = sorted(
        ({"employee": (employees.get(eid).name if employees.get(eid) else f"Employee #{eid}"),
          "employeeCode": getattr(employees.get(eid), "employee_code", None), "total": _round(v)}
         for eid, v in per_employee.items()), key=lambda r: r["employee"])
    p11db = [
        {"key": "forms", "label": "Number of P11D forms", "value": len(per_employee)},
        {"key": "totalBenefits", "label": "Total benefits liable to Class 1A NICs", "type": "currency", "value": total},
        ({"key": "class1a", "label": "Class 1A NICs payable", "type": "currency", "value": float(charge)}
         if charge is not None else
         {"key": "class1a", "label": "Class 1A NICs payable", "value": f"Not available ({class_1a.get('reason')})"}),
    ]
    return {
        "total": total, "employees": len(per_employee), "class1a": float(charge) if charge is not None else None,
        "formSections": [
            {"key": "benefits", "title": "P11D — benefits and expenses per employee", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["employeeCode", "Code", "text"], ["nino", "NI number", "text"],
                         ["section", "Section", "text"], ["description", "Description", "text"],
                         ["cashEquivalent", "Cash equivalent", "currency"]],
             "rows": lines,
             "note": "Cash equivalents are the values entered under Reports → UK → Statutory records → P11D benefit; "
                     "this report does not value benefits."},
            {"key": "byEmployee", "title": "Totals per employee", "kind": "table",
             "columns": [["employee", "Employee", "text"], ["employeeCode", "Code", "text"],
                         ["total", "Total cash equivalent", "currency"]],
             "rows": by_employee},
            {"key": "p11db", "title": "P11D(b) — employer return of Class 1A NICs", "kind": "rows",
             "rows": p11db},
        ],
    }


# ── Specimen pack (2026-12-22): NI earnings bands, FPS and pension schedule pages ──
def ni_earnings_bands(pays_and_limits: list) -> dict:
    """The P60's NI earnings bands for a year: for each payslip, its pay against that period's limits (report_period_limits),
    summed. At the LEL: the LEL itself once pay reaches it; LEL to PT and PT to UEL: the pay inside each band."""
    at_lel = lel_pt = pt_uel = Decimal("0")
    for pay, limits in pays_and_limits:
        pay = Decimal(str(pay or 0))
        if pay < limits["lel"]:
            continue
        at_lel += limits["lel"]
        lel_pt += max(Decimal("0"), min(pay, limits["pt"]) - limits["lel"])
        pt_uel += max(Decimal("0"), min(pay, limits["uel"]) - limits["pt"])
    return {"atLel": _round(at_lel), "lelToPt": _round(lel_pt), "ptToUel": _round(pt_uel)}


def qualifying_earnings(pay, limits: dict) -> Decimal:
    """Auto-enrolment qualifying earnings for one pay period: pay inside the qualifying-earnings band."""
    pay = Decimal(str(pay or 0))
    return max(Decimal("0"), min(pay, limits["qeUpper"]) - limits["qeLower"]).quantize(Decimal("0.01"))


def fps_sections(run, rows: list, employer_ids: dict, tax_year: str, tax_month: Optional[int], frequency: Optional[str]) -> dict:
    """The FPS page (specimen page 7): employer header and one line per employee. `rows` are dicts already worked out by the
    caller: nino (masked), name, dateOfBirth, payThisPeriod, taxablePayYtd, taxYtd, niEmployee, niEmployer, studentLoan, leavingDate.
    Zoiko produces the figures; it does not send the FPS to HMRC."""
    from app.modules.payroll.service import employer_reference_value
    money = lambda key, label: [key, label, "currency"]
    return {
        "formDetails": [
            {"key": "payeReference", "label": "Employer PAYE reference", "value": employer_reference_value("paye_reference", employer_ids)},
            {"key": "accountsOfficeReference", "label": "Accounts Office reference",
             "value": employer_reference_value("accounts_office_reference", employer_ids)},
            {"key": "taxYear", "label": "Tax year", "value": tax_year},
            {"key": "taxMonth", "label": "Tax month", "value": f"Month {tax_month}" if tax_month else None},
            {"key": "payDate", "label": "Pay date", "value": run.pay_date.isoformat() if run.pay_date else None},
            {"key": "frequency", "label": "Payment frequency", "value": frequency},
            {"key": "employees", "label": "Number of employees", "value": len(rows)},
            {"key": "submission", "label": "Submission", "value": "Not sent by Zoiko - submit through your RTI software"},
        ],
        "formSections": [{
            "key": "employees", "title": "Employee payment details", "kind": "table",
            "columns": [["nino", "NI no.", "text"], ["name", "Name", "text"], ["dateOfBirth", "Date of birth", "date"],
                        money("payThisPeriod", "Pay this period"),
                        money("taxablePayYtd", "Taxable pay YTD"), money("taxYtd", "Tax YTD"), money("niEmployee", "Employee NIC"),
                        money("niEmployer", "Employer NIC"), money("studentLoan", "Student loan"), ["leavingDate", "Leaving date", "date"]],
            "rows": rows,
            "note": "Each line also carries the tax code, NI category, pay frequency and starter details held on the employee. "
                    "Taxable pay is the pay income tax was worked out on.",
        }, {
            "key": "declaration", "title": "Declaration", "kind": "text",
            "text": "The employer confirms that the information in this Full Payment Submission is correct and complete to the "
                    "best of their knowledge, and is sent to HMRC on or before each pay date.",
        }],
    }


def pension_sections(run, rows: list, skipped: list) -> dict:
    """The auto-enrolment contribution schedule page (specimen page 10). `rows`: nino (masked), name, grossPay,
    qualifyingEarnings, employeePct, employerPct, employee, employer, total. `skipped`: names with no contribution."""
    money = lambda key, label: [key, label, "currency"]
    total = lambda key: _round(sum(Decimal(str(r[key] or 0)) for r in rows))
    table = rows + [{"nino": None, "name": "Total", "grossPay": None, "qualifyingEarnings": None, "employeePct": None,
                     "employerPct": None, "employee": total("employee"), "employer": total("employer"), "total": total("total")}]
    note = "Contributions must reach the provider by the 22nd of the month after deduction (electronic payment)."
    if skipped:
        note += " Not shown (no pension contribution this period - opted out or not enrolled): " + ", ".join(skipped) + "."
    return {
        "formDetails": [{"key": "payDate", "label": "Pay date", "value": run.pay_date.isoformat() if run.pay_date else None},
                        {"key": "period", "label": "Pay period", "value": run.period_label}],
        "formSections": [{
            "key": "contributions", "title": "Auto-enrolment contribution schedule", "kind": "table",
            "columns": [["nino", "NI no.", "text"], ["name", "Name", "text"], money("grossPay", "Gross pay"),
                        money("qualifyingEarnings", "Qualifying earnings"), ["employeePct", "Employee %", "number"],
                        ["employerPct", "Employer %", "number"], money("employee", "Employee"), money("employer", "Employer"),
                        money("total", "Total")],
            "rows": table, "note": note,
        }],
    }


def eps_sections(employer_ids: dict, tax_year: str, period_key: str, declaration: dict, *, submitted_on: date,
                 due_date: Optional[date], eligibility: str, levy: str) -> dict:
    """The EPS page (specimen page 6): the employer's declarations for the tax month. Zoiko prepares it; the employer
    sends it to HMRC through their RTI software."""
    from app.modules.payroll.service import employer_reference_value
    yes_no = lambda v: "Yes" if v else "No"
    money_or = lambda key, empty: ({"type": "currency", "value": declaration[key]} if declaration.get(key) is not None
                                   else {"value": empty})
    return {
        "formDetails": [
            {"key": "payeReference", "label": "Employer PAYE reference", "value": employer_reference_value("paye_reference", employer_ids)},
            {"key": "accountsOfficeReference", "label": "Accounts Office reference",
             "value": employer_reference_value("accounts_office_reference", employer_ids)},
            {"key": "taxYear", "label": "Tax year", "value": tax_year},
            {"key": "taxMonth", "label": "Tax month", "value": period_key},
            {"key": "preparedOn", "label": "Prepared on", "value": submitted_on.isoformat()},
            {"key": "dueDate", "label": "Due to HMRC by", "value": due_date.isoformat() if due_date else None},
        ],
        "formSections": [
            {"key": "declarations", "title": "Employer declarations", "kind": "rows", "rows": [
                {"key": "employmentAllowance", "label": "Employment Allowance indicator", "value": yes_no(declaration.get("employerHasClaimedAllowance"))},
                {"key": "eligibility", "label": "Employment Allowance eligibility", "value": eligibility},
                {"key": "noPayment", "label": "No employees paid in this period", "value": yes_no(declaration.get("noEmployeesPaidThisPeriod"))},
                {"key": "final", "label": "Final submission for the tax year", "value": yes_no(declaration.get("finalSubmissionForTaxYear"))},
            ]},
            {"key": "recoveries", "title": "Amounts to recover or report", "kind": "rows", "rows": [
                {"key": "statutoryPay", "label": "Statutory pay recovered (SMP, SPP, SAP, ShPP, SPBP, SNCP)",
                 **money_or("totalStatutoryPayRecovered", "Nil")},
                {"key": "cis", "label": "CIS deductions suffered", **money_or("cisDeductionsSuffered", "Nil")},
                {"key": "employerNi", "label": "Employer NI to date (before Employment Allowance)", "type": "currency",
                 "value": declaration.get("cumulativeEmployerNi")},
                {"key": "levy", "label": "Apprenticeship Levy", "value": levy},
            ]},
        ],
    }


def paye_payment_sections(row: dict, tax_year: str, tax_month: int, employer_ids: dict, payments: list) -> dict:
    """The PAYE / NIC liability and payment page (specimen page 2) for one tax month: the month's P32 line plus the
    HMRC payments recorded against it."""
    from app.modules.payroll.service import employer_reference_value
    cur = lambda key, label: {"key": key, "label": label, "type": "currency", "value": row.get(key)}
    return {
        "formDetails": [
            {"key": "payeReference", "label": "Employer PAYE reference", "value": employer_reference_value("paye_reference", employer_ids)},
            {"key": "accountsOfficeReference", "label": "Accounts Office reference",
             "value": employer_reference_value("accounts_office_reference", employer_ids)},
            {"key": "taxYear", "label": "Tax year", "value": tax_year},
            {"key": "taxMonth", "label": "Tax month", "value": row.get("taxMonth") or f"M{tax_month:02d}"},
            {"key": "dueDate", "label": "Due (electronic)", "value": row.get("dueDate")},
            {"key": "status", "label": "Status", "value": row.get("status")},
        ],
        "formSections": [
            {"key": "liability", "title": "Liability for the tax month", "kind": "rows", "rows": [
                cur("paye", "PAYE income tax"), cur("loans", "Student / postgraduate loan deductions"),
                cur("niEmployee", "Employee Class 1 NIC"), cur("niEmployer", "Employer Class 1 NIC"),
                cur("due", "Total before Employment Allowance"), cur("employmentAllowance", "Employment Allowance offset"),
                cur("netDue", "Net amount due to HMRC")]},
            {"key": "payments", "title": "Payments to HMRC", "kind": "table",
             "columns": [["paidDate", "Date paid", "date"], ["amount", "Amount", "currency"], ["reference", "Reference", "text"]],
             "rows": payments or [{"paidDate": None, "amount": None, "reference": "No payment recorded yet"}],
             "note": "Record a payment under Reports → UK statutory records → HMRC PAYE payment."},
        ],
    }
