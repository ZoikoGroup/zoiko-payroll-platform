"""New Zealand, Ireland, Hong Kong and United Arab Emirates statutory forms (Categories A and B of the 2026
specimen packs; NZ / IE / HK / AE forms P2-P5, 2027-01-01): the sections, checks and warnings each form shows.

Pure functions, the same way as caribbean_reports.py (whose helpers they reuse): the generators in service.py read
finalized payroll (Approved / Authorized / Paid / Closed runs), the employee records and the statutory records typed
in under Payroll -> Reports -> <country> -> Statutory records, and pass plain rows here. Nothing here changes how a
tax or contribution is worked out, and a missing number never blocks payroll: the form says what is missing and where
to add it. Identity numbers are masked on screen and in Excel / CSV; the form PDF prints the full number.
"""
from app.modules.payroll.caribbean_reports import (
    EMPLOYEE_FIX, EMPLOYER_FIX, NOT_RECORDED, PAYMENT_COLUMNS, mask_id, money, names, payment_check, payment_rows,
    warning,
)


def _total_row(rows: list, keys: tuple, label_key: str = "employee", label: str = "Total", blanks: tuple = ()) -> dict:
    total = {label_key: label, "total": True, **{k: "" for k in blanks}}
    for key in keys:
        total[key] = money(sum(float(r.get(key) or 0) for r in rows))
    return total


def _missing(rows: list, key: str, code: str, message: str) -> list:
    """One employee-fix warning naming everyone whose `key` is blank."""
    gaps = [r for r in rows if not r.get(key)]
    if not gaps:
        return []
    return [warning("WARNING", code, f"{message} for {names(gaps)}. Add it under {EMPLOYEE_FIX}.", gaps)]


def no_pay(country_name: str, period_label: str) -> dict:
    return warning("INFO", "NO_PAY", f"No finalized {country_name} pay in {period_label}.")


# ── Ireland (NZ / IE / HK / AE forms P2) ───────────────────────────────────────────────────────────────────────────
IE_RECORDS_FIX = "Payroll -> Reports -> Ireland -> Statutory records"
IE_HEADS = (("paye", "PAYE"), ("usc", "USC"), ("prsiEmployee", "PRSI - employee"), ("prsiEmployer", "PRSI - employer"),
            ("lpt", "LPT"))


def ie_missing_registration(paye_registration) -> list:
    if paye_registration:
        return []
    return [warning("WARNING", "IE_PAYE_REGISTRATION_MISSING",
                    f"Your Revenue PAYE registration number isn't set. Add it under {EMPLOYER_FIX} -> Revenue PAYE "
                    "Registration Number.")]


def _ie_identity_warnings(rows: list) -> list:
    out = _missing(rows, "ppsn", "IE_PPSN_MISSING", "The PPSN isn't recorded")
    out += _missing(rows, "employmentId", "IE_EMPLOYMENT_ID_MISSING",
                    "The Revenue employment ID (shown on the RPN) isn't recorded")
    emergency = [r for r in rows if str(r.get("basis") or "").upper().startswith("EMERGENCY")]
    if emergency:
        out.append(warning("INFO", "IE_EMERGENCY_BASIS",
                           f"{names(emergency)} were taxed on the emergency basis (no RPN from Revenue yet). Revenue "
                           "refunds any overpayment once the RPN is issued and applied."))
    return out


PSR_COLUMNS = [["employee", "Employee", "text"], ["ppsn", "PPSN", "text"], ["employmentId", "Employment ID", "text"],
               ["rpn", "RPN applied", "text"], ["basis", "Basis", "text"], ["gross", "Gross pay", "currency"],
               ["paye", "PAYE", "currency"], ["usc", "USC", "currency"], ["prsiClass", "PRSI class", "text"],
               ["prsiEmployee", "PRSI - employee", "currency"], ["prsiEmployer", "PRSI - employer", "currency"],
               ["lpt", "LPT", "currency"]]
_PSR_SUMS = ("gross", "paye", "usc", "prsiEmployee", "prsiEmployer", "lpt")


def _psr_row(r: dict) -> dict:
    return {"employeeId": r.get("employeeId"), "employee": r["employeeName"], "ppsn": mask_id(r.get("ppsn")),
            "employmentId": r.get("employmentId") or NOT_RECORDED, "rpn": r.get("rpn") or "None (emergency)",
            "basis": r.get("basis") or NOT_RECORDED, "gross": money(r["gross"]), "paye": money(r["paye"]),
            "usc": money(r["usc"]), "prsiClass": r.get("prsiClass") or NOT_RECORDED,
            "prsiEmployee": money(r["prsiEmployee"]), "prsiEmployer": money(r["prsiEmployer"]), "lpt": money(r["lpt"])}


def ie_psr_sections(pay_dates: list, period_label: str) -> dict:
    """Payroll submissions (PSR) for a month: one table per pay date, each employee's pay and the PAYE, USC, PRSI and
    LPT reported. pay_dates: [{payDate, rows: [per employee]}]."""
    sections, all_rows = [], []
    for pay in pay_dates:
        table = [_psr_row(r) for r in pay["rows"]]
        all_rows.extend(pay["rows"])
        if table:
            table.append(_total_row(table, _PSR_SUMS, blanks=("ppsn", "employmentId", "rpn", "basis", "prsiClass")))
        sections.append({"key": f"psr-{pay['payDate']}", "title": f"Payroll submission - pay date {pay['payDate']}",
                         "kind": "table", "columns": PSR_COLUMNS, "rows": table,
                         "note": "Submitted to Revenue through ROS on or before the pay date."})
    totals = {k: money(sum(float(r[k]) for r in all_rows)) for k in _PSR_SUMS}
    totals["submissions"] = len(pay_dates)
    warnings = _ie_identity_warnings(list({r["employeeId"]: r for r in all_rows}.values()))
    if not pay_dates:
        warnings.append(no_pay("Ireland", period_label))
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def ie_statement_sections(liabilities: dict, payments: list, period_label: str) -> dict:
    """Revenue monthly statement: the month's liability by tax head (from the payroll submissions), matched to the
    Revenue payments recorded."""
    due = money(liabilities["revenueLiability"])
    rows = [{"key": key, "label": label, "value": money(liabilities[key]), "type": "currency"} for key, label in IE_HEADS]
    rows.append({"key": "total", "label": "Total Revenue liability", "value": due, "type": "currency", "total": True})
    paid, balance, result, pay_warnings = payment_check("Revenue monthly statement", due, payments, "Revenue",
                                                        IE_RECORDS_FIX, period_label)
    return {"formSections": [
        {"key": "liability", "title": f"Liability for {period_label}", "kind": "fields", "rows": rows,
         "note": "Revenue builds its own statement in ROS from the payroll submissions; compare it with these figures "
                 "before accepting it. MyFutureFund is not a Revenue liability and is not included."},
        {"key": "payment", "title": "Payment to Revenue", "kind": "fields", "rows": [
            {"key": "due", "label": "Amount due", "value": due, "type": "currency"},
            {"key": "paid", "label": "Amount paid", "value": paid if paid is not None else NOT_RECORDED,
             "type": "currency" if paid is not None else None},
            {"key": "balance", "label": "Balance", "value": balance,
             "type": "currency" if balance != NOT_RECORDED else None},
            {"key": "result", "label": "Result", "value": result}]},
        {"key": "payments", "title": "Payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments)},
    ], "warnings": pay_warnings + ([] if liabilities.get("employeeCount") else [no_pay("Ireland", period_label)]),
        "totals": {"due": due, "paid": paid}}


def ie_eds_sections(employee: dict, totals: dict, year: int) -> dict:
    """Employment Detail Summary for one employee and tax year: the year's pay and deductions as reported to Revenue
    through the payroll submissions."""
    rows = [
        {"key": "employee", "label": "Employee", "value": employee["name"]},
        {"key": "ppsn", "label": "PPSN", "value": mask_id(employee.get("ppsn"))},
        {"key": "employmentId", "label": "Employment ID", "value": employee.get("employmentId") or NOT_RECORDED},
        {"key": "started", "label": "Employment started", "value": employee.get("started") or NOT_RECORDED},
        {"key": "ended", "label": "Employment ended", "value": employee.get("ended") or "Still employed"},
        {"key": "prsiClass", "label": "PRSI class", "value": totals.get("prsiClass") or NOT_RECORDED},
        {"key": "weeks", "label": "PRSI weeks", "value": totals.get("weeks", 0)},
    ]
    amounts = [("gross", "Gross pay"), ("paye", "PAYE deducted"), ("usc", "USC deducted"),
               ("prsiEmployee", "Employee PRSI"), ("prsiEmployer", "Employer PRSI"), ("lpt", "LPT deducted"),
               ("pension", "Employee pension contributions")]
    money_rows = [{"key": k, "label": label, "value": money(totals.get(k)), "type": "currency"} for k, label in amounts]
    warnings = []
    if not employee.get("ppsn"):
        warnings.append(warning("WARNING", "IE_PPSN_MISSING", f"The PPSN isn't recorded for {employee['name']}. Add it "
                                f"under {EMPLOYEE_FIX}.", [{"employeeId": employee.get("id"),
                                                            "employeeName": employee["name"]}]))
    if not totals.get("payslips"):
        warnings.append(warning("INFO", "NO_PAY", f"No finalized Ireland pay for {employee['name']} in {year}."))
    return {"formSections": [
        {"key": "employment", "title": "Employment", "kind": "fields", "rows": rows},
        {"key": "year", "title": f"Pay and deductions - tax year {year}", "kind": "fields", "rows": money_rows,
         "note": "What the year's payroll submissions reported to Revenue; the employee sees the same figures in "
                 "myAccount."}], "warnings": warnings}


PRSI_COLUMNS = [["employee", "Employee", "text"], ["ppsn", "PPSN", "text"], ["declared", "Class held", "text"],
                ["applied", "Sub-class applied", "text"], ["weeks", "Weeks", "number"],
                ["reckonable", "Reckonable pay", "currency"], ["prsiEmployee", "Employee PRSI", "currency"],
                ["prsiEmployer", "Employer PRSI", "currency"], ["total", "Total PRSI", "currency"]]


def ie_prsi_sections(rows: list, period_label: str) -> dict:
    """PRSI contribution and class reconciliation for a month: per employee the class held, the sub-class the week's
    pay put them in, the weeks, reckonable pay and employee / employer PRSI, with totals by sub-class."""
    table, by_class = [], {}
    for r in rows:
        line = {"employeeId": r["employeeId"], "employee": r["employeeName"], "ppsn": mask_id(r.get("ppsn")),
                "declared": r.get("declaredClass") or NOT_RECORDED, "applied": r.get("prsiClass") or NOT_RECORDED,
                "weeks": r.get("weeks", 0), "reckonable": money(r["reckonable"]),
                "prsiEmployee": money(r["prsiEmployee"]), "prsiEmployer": money(r["prsiEmployer"]),
                "total": money(r["prsiEmployee"] + r["prsiEmployer"])}
        table.append(line)
        cls = by_class.setdefault(line["applied"], {"subclass": line["applied"], "employees": 0, "weeks": 0,
                                                    "reckonable": 0.0, "prsiEmployee": 0.0, "prsiEmployer": 0.0})
        cls["employees"] += 1
        cls["weeks"] += line["weeks"] or 0
        for k in ("reckonable", "prsiEmployee", "prsiEmployer"):
            cls[k] = money(cls[k] + line[k])
    sums = ("reckonable", "prsiEmployee", "prsiEmployer", "total")
    totals = {k: money(sum(r[k] for r in table)) for k in sums}
    if table:
        table.append(_total_row(table, sums, blanks=("ppsn", "declared", "applied", "weeks")))
    warnings = []
    missing = [r for r in rows if not r.get("declaredClass")]
    if missing:
        warnings.append(warning("WARNING", "IE_PRSI_CLASS_MISSING", f"No PRSI class is held for {names(missing)}. "
                                f"Add it under {EMPLOYEE_FIX} -> PRSI class.", missing))
    if not rows:
        warnings.append(no_pay("Ireland", period_label))
    return {"formSections": [
        {"key": "employees", "title": f"PRSI by employee - {period_label}", "kind": "table", "columns": PRSI_COLUMNS,
         "rows": table, "note": "The sub-class follows each week's reckonable pay (A0 / AX / AL / A1); the rate is the "
                                "one in force on the pay date (Class A employee PRSI rose to 4.35% from 1 October "
                                "2026)."},
        {"key": "classes", "title": "Totals by sub-class", "kind": "table",
         "columns": [["subclass", "Sub-class", "text"], ["employees", "Employees", "number"], ["weeks", "Weeks", "number"],
                     ["reckonable", "Reckonable pay", "currency"], ["prsiEmployee", "Employee PRSI", "currency"],
                     ["prsiEmployer", "Employer PRSI", "currency"]],
         "rows": sorted(by_class.values(), key=lambda c: c["subclass"])}],
        "warnings": warnings, "totals": totals}


PENSION_COLUMNS = [["employee", "Employee", "text"], ["scheme", "Scheme reference", "text"],
                   ["pensionEmployee", "Pension - employee", "currency"], ["pensionEmployer", "Pension - employer", "currency"],
                   ["mffStatus", "Auto-enrolment status", "text"], ["mffEmployee", "MyFutureFund - employee", "currency"],
                   ["mffEmployer", "MyFutureFund - employer", "currency"], ["mffState", "State top-up (info)", "currency"]]


def ie_pension_sections(rows: list, period_label: str) -> dict:
    """Workplace pension and auto-enrolment (MyFutureFund) record for a month: per employee the occupational / PRSA
    contributions and the MyFutureFund employee, employer and State shares (the State share is paid by NAERSA, never
    deducted)."""
    table = [{"employeeId": r["employeeId"], "employee": r["employeeName"],
              "scheme": r.get("schemeReference") or ("-" if not (r["pensionEmployee"] or r["pensionEmployer"])
                                                     else NOT_RECORDED),
              "pensionEmployee": money(r["pensionEmployee"]), "pensionEmployer": money(r["pensionEmployer"]),
              "mffStatus": r.get("mffStatus") or "Not enrolled", "mffEmployee": money(r["mffEmployee"]),
              "mffEmployer": money(r["mffEmployer"]), "mffState": money(r["mffState"])} for r in rows]
    sums = ("pensionEmployee", "pensionEmployer", "mffEmployee", "mffEmployer", "mffState")
    totals = {k: money(sum(r[k] for r in table)) for k in sums}
    if table:
        table.append(_total_row(table, sums, blanks=("scheme", "mffStatus")))
    warnings = []
    no_ref = [r for r in rows if (r["pensionEmployee"] or r["pensionEmployer"]) and not r.get("schemeReference")]
    if no_ref:
        warnings.append(warning("WARNING", "IE_PENSION_SCHEME_MISSING",
                                f"Pension was deducted for {names(no_ref)} but no scheme reference is recorded. Add it "
                                f"under {EMPLOYEE_FIX} -> Pension scheme reference.", no_ref))
    if not rows:
        warnings.append(no_pay("Ireland", period_label))
    return {"formSections": [{
        "key": "employees", "title": f"Workplace pension and auto-enrolment - {period_label}", "kind": "table",
        "columns": PENSION_COLUMNS, "rows": table,
        "note": "Auto-enrolment (MyFutureFund) contributions are paid to NAERSA, not to Revenue; the State top-up is "
                "shown for information and is never deducted from pay."}],
        "warnings": warnings, "totals": totals}
