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


# ── New Zealand (NZ / IE / HK / AE forms P3) ───────────────────────────────────────────────────────────────────────
NZ_EMPLOYER_FIX = "Payroll -> Compliance Centre -> New Zealand -> Employer profile"
NZ_EMPLOYEE_FIX = "Payroll -> Compliance Centre -> New Zealand -> the employee's tax profile"
NZ_KIWISAVER_FIX = "Payroll -> Compliance Centre -> New Zealand -> the employee's KiwiSaver election"
NZ_DEDUCTIONS = (("payeIncludingAcc", "PAYE (incl. ACC earners' levy)"), ("childSupport", "Child support"),
                 ("studentLoan", "Student loan"), ("ksEmployee", "KiwiSaver - employee"),
                 ("ksEmployerNet", "KiwiSaver - employer (net of ESCT)"), ("esct", "ESCT"))
NZ_SUMS = ("grossEarnings", "lumpSum", "payeIncludingAcc", "childSupport", "studentLoan", "ksEmployee",
           "ksEmployerNet", "esct")
NZ_EI_COLUMNS = [["employee", "Employee", "text"], ["ird", "IRD number", "text"], ["taxCode", "Tax code", "text"],
                 ["grossEarnings", "Gross earnings", "currency"], ["lumpSum", "of which lump sum", "currency"],
                 ["payeIncludingAcc", "PAYE incl. ACC", "currency"], ["childSupport", "Child support", "currency"],
                 ["studentLoan", "Student loan", "currency"], ["ksEmployee", "KiwiSaver - employee", "currency"],
                 ["ksEmployerNet", "KiwiSaver - employer net", "currency"], ["esct", "ESCT", "currency"]]


def nz_employer_checks(employer: dict) -> list:
    out = []
    if not employer.get("profile"):
        out.append(warning("WARNING", "NZ_EMPLOYER_PROFILE_MISSING",
                           f"No active New Zealand employer profile is held. Add it under {NZ_EMPLOYER_FIX}."))
    elif not employer.get("irdOnFile"):
        out.append(warning("WARNING", "NZ_EMPLOYER_IRD_MISSING",
                           f"Your employer IRD number isn't on file. Add it under {NZ_EMPLOYER_FIX}."))
    return out


def _nz_line(r: dict) -> dict:
    return {"employeeId": r.get("employeeId"), "employee": r["employeeName"],
            "ird": r.get("irdMasked") or NOT_RECORDED, "taxCode": r.get("taxCode") or NOT_RECORDED,
            **{k: money(r.get(k)) for k in NZ_SUMS}}


def _nz_employee_checks(rows: list) -> list:
    out = []
    no_ird = [r for r in rows if not r.get("irdMasked")]
    if no_ird:
        out.append(warning("WARNING", "NZ_IRD_MISSING", f"No IRD number is on file for {names(no_ird)}. Add it under "
                           f"{NZ_EMPLOYEE_FIX}.", no_ird))
    nd = [r for r in rows if str(r.get("taxCode") or "").upper() == "ND"]
    if nd:
        out.append(warning("INFO", "NZ_NON_DECLARATION", f"{names(nd)} are taxed at the non-declaration rate (ND) until "
                           "they give you an IR330."))
    return out


def nz_ei_sections(paydays: list, period_label: str) -> dict:
    """Employment Information for a month: one table per payday (every employee paid, the gross earnings and each
    deduction), with the payday filing's status. paydays: [{payDate, dueDate, dueSourced, filingStatus, rows}]."""
    sections, everyone = [], []
    for pay in paydays:
        table = [_nz_line(r) for r in pay["rows"]]
        everyone.extend(pay["rows"])
        if table:
            table.append(_total_row(table, NZ_SUMS, blanks=("ird", "taxCode")))
        due_text = pay["dueDate"] + ("" if pay.get("dueSourced") else " (working days counted without public "
                                                                        "holidays - check them)")
        sections.append({"key": f"ei-{pay['payDate']}", "title": f"Employment Information - payday {pay['payDate']}",
                         "kind": "table", "columns": NZ_EI_COLUMNS, "rows": table,
                         "note": f"Filing status: {pay.get('filingStatus') or 'Not prepared'}. File by {due_text}."})
    totals = {k: money(sum(float(r.get(k) or 0) for r in everyone)) for k in NZ_SUMS}
    warnings = _nz_employee_checks(list({r["employeeId"]: r for r in everyone}.values()))
    not_filed = [p for p in paydays if (p.get("filingStatus") or "").upper() not in ("SUBMITTED", "ACCEPTED")]
    if not_filed:
        warnings.append(warning("INFO", "NZ_EI_NOT_FILED", "Payday filing is not yet recorded as submitted for "
                                + ", ".join(p["payDate"] for p in not_filed) + ". File it in myIR and record the "
                                "response under Payroll -> Compliance Centre -> New Zealand -> Payday filing."))
    if not paydays:
        warnings.append(no_pay("New Zealand", period_label))
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def nz_ir348_sections(rows: list, period_label: str) -> dict:
    """IR348 employer monthly schedule: the month's Employment Information per employee, and the employer deductions
    (IR345) total to pay Inland Revenue."""
    table = [_nz_line(r) for r in rows]
    totals = {k: money(sum(float(r.get(k) or 0) for r in rows)) for k in NZ_SUMS}
    if table:
        table.append(_total_row(table, NZ_SUMS, blanks=("ird", "taxCode")))
    deductions = [{"key": k, "label": label, "value": totals[k], "type": "currency"} for k, label in NZ_DEDUCTIONS]
    due = money(sum(totals[k] for k, _label in NZ_DEDUCTIONS))
    deductions.append({"key": "total", "label": "Total employer deductions", "value": due, "type": "currency",
                       "total": True})
    warnings = _nz_employee_checks(rows) + ([] if rows else [no_pay("New Zealand", period_label)])
    totals["deductions"] = due
    return {"formSections": [
        {"key": "employees", "title": f"IR348 employees - {period_label}", "kind": "table", "columns": NZ_EI_COLUMNS,
         "rows": table},
        {"key": "deductions", "title": "Employer deductions (IR345)", "kind": "fields", "rows": deductions,
         "note": "Paid to Inland Revenue by the 20th of the next month (15 January for December); payments are "
                 "recorded under Payroll -> Compliance Centre -> New Zealand -> Remittances."}],
        "warnings": warnings, "totals": totals}


IR349_COLUMNS = [["payDate", "Payday", "text"], ["version", "Amendment", "text"], ["status", "Status", "text"],
                 ["employee", "Employee", "text"], ["field", "Figure", "text"], ["before", "Filed", "currency"],
                 ["after", "Corrected", "currency"], ["change", "Change", "currency"]]
NZ_EI_LABELS = {"grossEarnings": "Gross earnings", "payeIncludingAcc": "PAYE incl. ACC", "studentLoan": "Student loan",
                "ksEmployee": "KiwiSaver - employee", "ksEmployerNet": "KiwiSaver - employer net", "esct": "ESCT",
                "childSupport": "Child support"}


def nz_ir349_sections(amendments: list, period_label: str) -> dict:
    """IR349 amended Employment Information for the month's paydays: each amendment filing compared with the filing it
    corrects, figure by figure. amendments: [{payDate, version, status, changes: [{employee, field, before, after}]}]."""
    rows = []
    for a in amendments:
        for c in a["changes"]:
            rows.append({"payDate": a["payDate"], "version": f"v{a['version']}", "status": a["status"],
                         "employee": c["employee"], "field": NZ_EI_LABELS.get(c["field"], c["field"]),
                         "before": money(c["before"]), "after": money(c["after"]),
                         "change": money(c["after"] - c["before"])})
    warnings = [] if amendments else [warning("INFO", "NZ_NO_AMENDMENTS",
                                              f"No payday filing was amended for {period_label}: no IR349 is needed.")]
    return {"formSections": [{"key": "amendments", "title": f"Amended Employment Information - {period_label}",
                              "kind": "table", "columns": IR349_COLUMNS, "rows": rows,
                              "note": "An amendment replaces the figures filed for that payday; file it in myIR."}],
            "warnings": warnings, "totals": {"amendments": len(amendments), "changes": len(rows)}}


def nz_ir346k_sections(employee: dict, tax: dict, kiwisaver: dict) -> dict:
    """IR346K new employee details and KiwiSaver: start date, tax code and the KiwiSaver position on the first pay."""
    rows = [
        {"key": "employee", "label": "Employee", "value": employee["name"]},
        {"key": "ird", "label": "IRD number", "value": tax.get("irdMasked") or NOT_RECORDED},
        {"key": "started", "label": "Start date", "value": employee.get("started") or NOT_RECORDED},
        {"key": "taxCode", "label": "Tax code", "value": tax.get("taxCode") or NOT_RECORDED},
        {"key": "declaration", "label": "IR330 received", "value": tax.get("declaredOn") or NOT_RECORDED},
    ]
    ks_rows = [
        {"key": "membership", "label": "KiwiSaver status", "value": kiwisaver.get("membership") or NOT_RECORDED},
        {"key": "route", "label": "How they joined", "value": kiwisaver.get("route") or NOT_RECORDED},
        {"key": "employeeRate", "label": "Employee rate %", "value": kiwisaver.get("employeeRate") or NOT_RECORDED},
        {"key": "employerRate", "label": "Employer rate %", "value": kiwisaver.get("employerRate") or NOT_RECORDED},
        {"key": "optOut", "label": "Opt-out window", "value": kiwisaver.get("optOutWindow") or "Not applicable"},
    ]
    who = [{"employeeId": employee.get("id"), "employeeName": employee["name"]}]
    warnings = []
    if not tax.get("taxCode"):
        warnings.append(warning("WARNING", "NZ_TAX_PROFILE_MISSING", f"No tax profile (tax code) is held for "
                                f"{employee['name']}. Add it under {NZ_EMPLOYEE_FIX}.", who))
    elif not tax.get("irdMasked"):
        warnings.append(warning("WARNING", "NZ_IRD_MISSING", f"No IRD number is on file for {employee['name']}. Add it "
                                f"under {NZ_EMPLOYEE_FIX}.", who))
    if not kiwisaver.get("membership"):
        warnings.append(warning("WARNING", "NZ_KIWISAVER_MISSING", f"No KiwiSaver election is held for "
                                f"{employee['name']}. Add it under {NZ_KIWISAVER_FIX}.", who))
    return {"formSections": [
        {"key": "employee", "title": "New employee", "kind": "fields", "rows": rows,
         "note": "Reported to Inland Revenue in the Employee Details filed with the first payday."},
        {"key": "kiwisaver", "title": "KiwiSaver", "kind": "fields", "rows": ks_rows,
         "note": "An automatically enrolled employee may opt out from day 14 to day 56 of employment (IR: KS10)."}],
        "warnings": warnings}


KS_COLUMNS = [["employee", "Employee", "text"], ["status", "Status", "text"], ["ksBase", "KiwiSaver pay", "currency"],
              ["employeeRate", "Employee %", "text"], ["ksEmployee", "Employee", "currency"],
              ["employerRate", "Employer %", "text"], ["ksEmployerGross", "Employer gross", "currency"],
              ["esctRate", "ESCT %", "text"], ["esct", "ESCT", "currency"], ["ksEmployerNet", "Employer net", "currency"]]
_KS_SUMS = ("ksBase", "ksEmployee", "ksEmployerGross", "esct", "ksEmployerNet")


def nz_kiwisaver_sections(rows: list, period_label: str) -> dict:
    """KiwiSaver deduction, employer contribution and ESCT reconciliation for a month: employer gross = net + ESCT."""
    table, mismatch, no_rate = [], [], []
    for r in rows:
        line = {"employeeId": r["employeeId"], "employee": r["employeeName"], "status": r.get("ksStatus") or NOT_RECORDED,
                "ksBase": money(r.get("ksBase")), "employeeRate": r.get("ksEmployeeRate") or "-",
                "ksEmployee": money(r.get("ksEmployee")), "employerRate": r.get("ksEmployerRate") or "-",
                "ksEmployerGross": money(r.get("ksEmployerGross")), "esctRate": r.get("esctRate") or "-",
                "esct": money(r.get("esct")), "ksEmployerNet": money(r.get("ksEmployerNet"))}
        table.append(line)
        if abs(line["ksEmployerGross"] - line["ksEmployerNet"] - line["esct"]) > 0.01:
            mismatch.append(r)
        if line["ksEmployerGross"] and not r.get("esctRate"):
            no_rate.append(r)
    totals = {k: money(sum(r[k] for r in table)) for k in _KS_SUMS}
    if table:
        table.append(_total_row(table, _KS_SUMS, blanks=("status", "employeeRate", "employerRate", "esctRate")))
    warnings = []
    if mismatch:
        warnings.append(warning("WARNING", "NZ_KS_GROSS_MISMATCH", f"Employer KiwiSaver gross is not net + ESCT for "
                                f"{names(mismatch)}; check the payslips before filing."))
    if no_rate:
        warnings.append(warning("WARNING", "NZ_ESCT_RATE_MISSING", f"No ESCT rate is recorded for {names(no_rate)}. Add "
                                f"it under {NZ_KIWISAVER_FIX}.", no_rate))
    if not rows:
        warnings.append(no_pay("New Zealand", period_label))
    return {"formSections": [{"key": "employees", "title": f"KiwiSaver and ESCT - {period_label}", "kind": "table",
                              "columns": KS_COLUMNS, "rows": table,
                              "note": "Employee deductions, employer contributions and ESCT are paid to Inland "
                                      "Revenue with the month's employer deductions."}],
            "warnings": warnings, "totals": totals}


ACC_COLUMNS = [["employee", "Employee", "text"], ["ird", "IRD number", "text"],
               ["liable", "Liable earnings", "currency"], ["levy", "Earners' levy deducted", "currency"],
               ["capped", "Reached the maximum", "text"]]


def nz_acc_sections(rows: list, cap: float, year_label: str, classification_unit) -> dict:
    """ACC earners' levy earnings support for the tax year: liable earnings per employee (up to the maximum), the
    levy deducted through PAYE, and the employer's classification unit for the employer levy."""
    table = [{"employeeId": r["employeeId"], "employee": r["employeeName"], "ird": r.get("irdMasked") or NOT_RECORDED,
              "liable": money(r.get("accLiable")), "levy": money(r.get("accLevy")),
              "capped": "Yes" if r.get("accCapped") else "No"} for r in rows]
    totals = {k: money(sum(r[k] for r in table)) for k in ("liable", "levy")}
    if table:
        table.append(_total_row(table, ("liable", "levy"), blanks=("ird", "capped")))
    warnings = [] if classification_unit else [warning(
        "WARNING", "NZ_ACC_CU_MISSING", f"Your ACC classification unit isn't recorded. Add it under {NZ_EMPLOYER_FIX}.")]
    if not rows:
        warnings.append(no_pay("New Zealand", year_label))
    return {"formSections": [
        {"key": "employer", "title": "Employer", "kind": "fields", "rows": [
            {"key": "cu", "label": "ACC classification unit", "value": classification_unit or NOT_RECORDED},
            {"key": "cap", "label": "Maximum liable earnings per employee", "value": money(cap), "type": "currency"},
            {"key": "liable", "label": "Total liable earnings", "value": totals["liable"], "type": "currency"}]},
        {"key": "employees", "title": f"Liable earnings - {year_label}", "kind": "table", "columns": ACC_COLUMNS,
         "rows": table, "note": "Inland Revenue passes these earnings to ACC, which invoices the employer levy; the "
                                "earners' levy is deducted through PAYE."}],
        "warnings": warnings, "totals": totals}
