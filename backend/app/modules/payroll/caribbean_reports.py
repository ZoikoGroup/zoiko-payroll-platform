"""Dominican Republic, Barbados, The Bahamas and Cayman Islands statutory reports
(Categories A and B of the 2026 specimen packs; Caribbean reports P2-P5,
2026-12-27): the sections, checks and warnings each report shows.

Pure functions: the generators in service.py read finalized payroll
(Approved / Authorized / Paid / Closed runs), the employee records and the
statutory records typed in under Payroll -> Reports -> <country> -> Statutory
records, and pass plain rows here. Nothing here changes how a tax or
contribution is worked out, and a missing number never blocks payroll: the
report says what is missing and where to add it.

Identity numbers (cedula, NSS, TIN, NIS, NIB, pension member number) are masked
on screen and in Excel / CSV; the form PDF prints the full number.
"""
from datetime import date

NOT_RECORDED = "Not recorded"

EMPLOYEE_FIX = "Payroll -> Employees -> the employee -> Statutory details"
EMPLOYER_FIX = "My Organization -> Edit organization -> Tax & registration"


def money(value) -> float:
    return round(float(value or 0), 2)


def mask_id(value) -> str:
    """An identity number as shown on screen: only its last four characters (XXX-XXXX567-8 for a cedula)."""
    text = str(value or "").strip()
    if not text:
        return NOT_RECORDED
    keep, seen, out = 4, 0, []
    for ch in reversed(text):
        if ch.isalnum():
            seen += 1
            out.append(ch if seen <= keep else "X")
        else:
            out.append(ch)
    return "".join(reversed(out))


def names(rows: list, limit: int = 5) -> str:
    listed = [r.get("employeeName") or "an employee" for r in rows[:limit]]
    more = len(rows) - len(listed)
    return ", ".join(listed) + (f" and {more} more" if more > 0 else "")


def _fix_target(message: str):
    """Which screen a warning sends the administrator to, from the menu path its text names (None = nothing to enter)."""
    if "-> Statutory records" in message:
        return "records"
    # Belgium forms (2026-12-31): the employer registration and the filings live in the Belgium Compliance Centre.
    if "Compliance Centre -> Filings & settlement" in message:
        return "filings"
    if "Compliance Centre -> Employer registration" in message:
        return "compliance"
    # NZ / IE / HK / AE forms (2027-01-01): New Zealand and Hong Kong keep employer and employee registrations in
    # their own Compliance Centre ("Payroll -> Compliance Centre -> New Zealand -> Employer profile").
    if "Payroll -> Compliance Centre -> " in message:
        return "compliance"
    if EMPLOYER_FIX in message:
        return "organization"
    if EMPLOYEE_FIX in message:
        return "employee"
    return None


def warning(level: str, code: str, message: str, who: list = ()) -> dict:
    """One check on a report. `who`: the employees it is about ({employeeId, employeeName}). A WARNING whose text names
    where to enter the value also carries `fix` (employee / organization / records / compliance / filings): the report preview turns it into
    "Action needed" with a button to that screen (2026-12-30)."""
    out = {"level": level, "code": code, "message": message}
    target = _fix_target(message) if level == "WARNING" else None
    if target:
        out["fix"] = target
        people = [{"id": r["employeeId"], "name": r.get("employeeName") or "Employee"} for r in who if r.get("employeeId")]
        if target == "employee" and people:
            out["employees"] = list({p["id"]: p for p in people}.values())
    return out


# UK / Canada / US / Australia ("Action needed", 2027-01-01). Their warnings name the screen in their own words
# ("Employees → edit employee → SIN", "My Organization → Edit organization → Tax & registration → EIN",
# "Reports → Canada → Statutory records → CRA remittance payment"); read those the same way. Only these countries.
ACTION_COUNTRIES = ("UK", "GB", "CA", "US", "AU")


def _loose_fix_target(message: str):
    text = (message or "").replace("→", "->").lower()
    if "statutory records" in text and "->" in text:
        return "records"
    if "edit organization" in text or "edit organisation" in text:
        return "organization"
    if "edit employee" in text or "employees -> " in text or "the employees import" in text:
        return "employee"
    return None


def _named_people(data: dict) -> list:
    """Every {employeeId, employeeName} the report itself lists: its employees block and its form-section rows."""
    people = {}
    for e in data.get("employees") or []:
        if isinstance(e, dict) and e.get("employeeId") and e.get("employeeName"):
            people[e["employeeId"]] = e["employeeName"]
    for section in data.get("formSections") or []:
        for row in (section.get("rows") if isinstance(section, dict) else None) or []:
            if not isinstance(row, dict) or not row.get("employeeId"):
                continue
            name = row.get("employeeName") or row.get("employee") or row.get("payee") or row.get("name")
            if isinstance(name, str) and name:
                people.setdefault(row["employeeId"], name)
    return [{"id": i, "name": n} for i, n in people.items()]


def annotate_actions(country: str, data: dict):
    """A copy of `data` whose WARNINGs name their fix (employee / organization / records), with the employees a warning
    names by name, or None when nothing changes. Warnings already carrying `fix` are kept as they are."""
    if (country or "").upper() not in ACTION_COUNTRIES or not isinstance(data, dict):
        return None
    validation = data.get("validation")
    if not isinstance(validation, list):
        return None
    people, changed, out = None, False, []
    for w in validation:
        if isinstance(w, dict) and w.get("level") == "WARNING" and not w.get("fix"):
            target = _loose_fix_target(w.get("message"))
            if target:
                w = {**w, "fix": target}
                if target == "employee":
                    people = _named_people(data) if people is None else people
                    named = [p for p in people if p["name"] in (w.get("message") or "")]
                    if named:
                        w["employees"] = named
                changed = True
        out.append(w)
    return {**data, "validation": out} if changed else None


def is_incomplete(validation: list) -> bool:
    """True when a value the form itself needs (on the employee or the organization) is missing. A payment not recorded
    yet does not count: the form is complete before it is paid."""
    return any(isinstance(w, dict) and w.get("fix") in ("employee", "organization", "compliance")
               for w in validation or [])


def payment_rows(payments: list) -> list:
    """Active payment statutory records as table rows (date, amount, reference)."""
    rows = []
    for p in payments:
        d = p.data or {}
        rows.append({"paidDate": d.get("paidDate"), "amount": d.get("amount"),
                     "reference": d.get("reference") or d.get("notificationNumber") or d.get("acknowledgement")})
    return sorted(rows, key=lambda r: r["paidDate"] or "")


PAYMENT_COLUMNS = [["paidDate", "Paid on", "date"], ["amount", "Amount", "currency"], ["reference", "Reference", "text"]]


def payment_check(label: str, due: float, payments: list, payee: str, fix: str, period_label: str) -> tuple:
    """(paid or None, balance or "Not recorded", result text, warnings) for an amount due and the payments recorded."""
    if not payments:
        warnings = [] if not due else [warning(
            "WARNING", "PAYMENT_NOT_RECORDED",
            f"No payment to {payee} is recorded for {period_label}. Record it under {fix} once it is paid.")]
        return None, NOT_RECORDED, "No payment recorded" if due else "Nothing due", warnings
    paid = money(sum(float((p.data or {}).get("amount") or 0) for p in payments))
    balance = money(due - paid)
    if abs(balance) < 0.01:
        return paid, 0.0, "Paid in full", []
    if balance > 0:
        return paid, balance, "Underpaid", [warning(
            "WARNING", "PAYMENT_SHORT",
            f"{label}: {payee} was paid {paid:,.2f}, {balance:,.2f} less than the {due:,.2f} due for {period_label}.")]
    return paid, balance, "Overpaid", [warning(
        "WARNING", "PAYMENT_OVER",
        f"{label}: {payee} was paid {paid:,.2f}, {-balance:,.2f} more than the {due:,.2f} due for {period_label}.")]


def payment_missing(payee: str, period_label: str, fix: str) -> dict:
    return warning("WARNING", "PAYMENT_NOT_RECORDED",
                   f"No payment to {payee} is recorded for {period_label}. Record it under {fix} once it is paid.")


def employee_details(employer_name, ids: list) -> list:
    """formDetails: the employer and its numbers (label, value) - None shows as "Not recorded"."""
    details = [{"key": "employer", "label": "Employer", "value": employer_name or NOT_RECORDED}]
    for key, label, value in ids:
        details.append({"key": key, "label": label, "value": value or NOT_RECORDED})
    return details


# ── Dominican Republic (Caribbean reports P2) ──────────────────────────────────────────────────────────────────────
DO_RECORDS_FIX = "Payroll -> Reports -> Dominican Republic -> Statutory records"


def do_missing_employer_ids(rnc, tss_number=None, need_tss=False) -> list:
    out = []
    if not rnc:
        out.append(warning("WARNING", "RNC_MISSING",
                           f"Your RNC isn't set. DGII needs it on every return. Add it under {EMPLOYER_FIX} -> RNC."))
    if need_tss and not tss_number:
        out.append(warning("INFO", "TSS_EMPLOYER_MISSING",
                           f"Your TSS employer registration number isn't set; the RNC is used. Add it under "
                           f"{EMPLOYER_FIX} -> TSS employer registration number."))
    return out


def do_missing_cedulas(rows: list) -> list:
    missing = list({r["employeeId"]: r for r in rows if not r.get("cedula")}.values())
    if not missing:
        return []
    return [warning("WARNING", "CEDULA_MISSING",
                    f"No cedula is recorded for {names(missing)}. TSS identifies workers by it. Add it under "
                    f"{EMPLOYEE_FIX}.", who=missing)]


def do_ir4_sections(rows: list, months_in_year: int = 12) -> dict:
    """IR-4 (specimen: employee withholding detail): per employee the cedula, gross, TSS deducted, taxable salary,
    annualised taxable salary and ISR withheld, with totals. Taxable = gross - employee SFS - employee AFP (the payroll
    engine's own ISR base)."""
    out_rows, warnings = [], []
    for r in rows:
        tss = money(r["sfsEmployee"] + r["pensionEmployee"])
        taxable = money(r["grossPay"] - tss)
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"],
                         "cedula": mask_id(r.get("cedula")), "gross": money(r["grossPay"]), "tss": tss,
                         "taxable": taxable, "annualTaxable": money(taxable * months_in_year),
                         "isr": money(r["isrWithheld"])})
    totals = {k: money(sum(r[k] for r in out_rows)) for k in ("gross", "tss", "taxable", "annualTaxable", "isr")}
    if out_rows:
        out_rows.append({"employee": "Total", "cedula": "", **totals, "total": True})
    no_id = [r for r in rows if not r.get("cedula")]
    if no_id:
        warnings.append(warning("WARNING", "CEDULA_MISSING",
                                f"No cedula is recorded for {names(no_id)}. DGII matches IR-4 lines by cedula. Add it "
                                f"under {EMPLOYEE_FIX}.", who=no_id))
    if not rows:
        warnings.append(warning("INFO", "NO_DO_PAY", "No finalized Dominican Republic pay in this month: IR-4 is nil."))
    sections = [{
        "key": "ir4", "title": "IR-4 employee withholding detail", "kind": "table",
        "columns": [["employee", "Employee", "text"], ["cedula", "Cedula", "text"], ["gross", "Gross salary", "currency"],
                    ["tss", "TSS deducted (SFS + AFP)", "currency"], ["taxable", "Taxable salary", "currency"],
                    ["annualTaxable", "Annualised taxable", "currency"], ["isr", "ISR withheld", "currency"]],
        "rows": out_rows,
        "note": "From finalized Dominican Republic payslips paid in the month. The IR-3 return declares the ISR total.",
    }]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def do_ir3_sections(totals: dict, ir4_totals, payments: list, period_label: str) -> dict:
    """IR-3 (specimen: monthly withholding return): the month's salaries and ISR withheld, checked against the IR-4
    generated for the same month and the DGII payment recorded."""
    warnings = []
    isr = money(totals["isr"])
    if ir4_totals is None:
        ir4_isr, ir4_result = NOT_RECORDED, "No IR-4 generated"
        if totals["employees"]:
            warnings.append(warning("WARNING", "IR4_NOT_GENERATED",
                                    f"No IR-4 has been generated for {period_label}. IR-3 must equal the IR-4 detail; "
                                    "generate it under Payroll -> Reports -> Dominican Republic -> IR-4."))
    else:
        ir4_isr = money(ir4_totals.get("total_isr_withheld"))
        if abs(ir4_isr - isr) < 0.01:
            ir4_result = "Matches"
        else:
            ir4_result = "Differs - generate IR-4 again"
            warnings.append(warning("WARNING", "IR4_DIFFERS",
                                    f"The IR-4 for {period_label} shows ISR {ir4_isr:,.2f}, but finalized payroll now "
                                    f"shows {isr:,.2f} (the payroll changed after IR-4 was generated). Generate IR-4 again."))
    paid, balance, paid_result, pay_warnings = payment_check("IR-3", isr, payments, "DGII", DO_RECORDS_FIX, period_label)
    warnings += pay_warnings
    summary = [
        {"key": "employees", "label": "Employees paid", "value": totals["employees"]},
        {"key": "gross", "label": "Salaries paid", "value": money(totals["gross"]), "type": "currency"},
        {"key": "tss", "label": "TSS deducted (SFS + AFP, employee)", "value": money(totals["tss"]), "type": "currency"},
        {"key": "taxable", "label": "Taxable salaries", "value": money(totals["taxable"]), "type": "currency"},
        {"key": "isr", "label": "ISR withheld from salaries", "value": isr, "type": "currency"},
        {"key": "paid", "label": "Paid to DGII (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance (ISR - paid)", "value": balance, "type": "currency"},
    ]
    checks = [
        {"check": "IR-3 ISR equals the IR-4 total", "ir3": isr, "other": ir4_isr, "result": ir4_result},
        {"check": "ISR withheld paid to DGII", "ir3": isr, "other": paid if paid is not None else NOT_RECORDED,
         "result": paid_result},
    ]
    sections = [
        {"key": "summary", "title": "IR-3 withholding return", "kind": "rows", "rows": summary,
         "note": "From finalized Dominican Republic payslips paid in the month."},
        {"key": "checks", "title": "Reconciliation", "kind": "table",
         "columns": [["check", "Check", "text"], ["ir3", "IR-3", "currency"], ["other", "Compared with", "currency"],
                     ["result", "Result", "text"]], "rows": checks},
        {"key": "payments", "title": "DGII payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {DO_RECORDS_FIX} -> DGII payment (IR-3)."},
    ]
    return {"formSections": sections, "warnings": warnings, "paid": paid}


def do_ir13_sections(rows: list, annual_tax, year_closed: bool, year: int) -> dict:
    """IR-13 (specimen: annual declaration): per employee for the calendar year, remuneration, TSS, taxable salary,
    ISR withheld over the year and the ISR the annual scale gives on the year's taxable salary, with the difference.

    rows: per employee {employeeId, employeeName, cedula, grossPay, sfsEmployee, pensionEmployee, isrWithheld, months}.
    annual_tax: taxable -> ISR on the annual scale, or None when the scale isn't configured."""
    warnings, out_rows, differs = [], [], []
    for r in rows:
        tss = money(r["sfsEmployee"] + r["pensionEmployee"])
        taxable = money(r["grossPay"] - tss)
        withheld = money(r["isrWithheld"])
        scale = money(annual_tax(taxable)) if annual_tax is not None else None
        diff = money(withheld - scale) if scale is not None else None
        if diff is not None and abs(diff) >= 1:
            differs.append(r)
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "cedula": mask_id(r.get("cedula")),
                         "months": r.get("months"), "gross": money(r["grossPay"]), "tss": tss, "taxable": taxable,
                         "isr": withheld, "scaleIsr": scale if scale is not None else NOT_RECORDED,
                         "difference": diff if diff is not None else NOT_RECORDED})
    keys = ("gross", "tss", "taxable", "isr")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        scale_total = (money(sum(r["scaleIsr"] for r in out_rows)) if annual_tax is not None else NOT_RECORDED)
        out_rows.append({"employee": "Total", "cedula": "", "months": "", **totals, "scaleIsr": scale_total,
                         "difference": money(totals["isr"] - scale_total) if annual_tax is not None else NOT_RECORDED,
                         "total": True})
    if not year_closed:
        warnings.append(warning("INFO", "YEAR_NOT_CLOSED",
                                f"{year} is not closed: December {year} has no finalized Dominican Republic payroll yet, "
                                "so these are the figures so far. Generate IR-13 again after December is finalized."))
    if annual_tax is None:
        warnings.append(warning("WARNING", "ANNUAL_SCALE_NOT_CONFIGURED",
                                "The ISR annual scale isn't configured for the Dominican Republic, so the year-end ISR "
                                "can't be compared. The ISR withheld is still shown."))
    if differs:
        warnings.append(warning("INFO", "ISR_YEAR_DIFFERENCE",
                                f"ISR withheld over the year differs from the annual scale for {names(differs)} (pay "
                                "changed during the year, or the employee joined or left mid-year). Review before "
                                "filing; payroll is not changed."))
    no_id = [r for r in rows if not r.get("cedula")]
    if no_id:
        warnings.append(warning("WARNING", "CEDULA_MISSING",
                                f"No cedula is recorded for {names(no_id)}. Add it under {EMPLOYEE_FIX}.", who=no_id))
    if not rows:
        warnings.append(warning("INFO", "NO_DO_PAY", f"No finalized Dominican Republic pay in {year}."))
    sections = [{
        "key": "ir13", "title": f"IR-13 annual declaration {year}", "kind": "table",
        "columns": [["employee", "Employee", "text"], ["cedula", "Cedula", "text"], ["months", "Months paid", "text"],
                    ["gross", "Remuneration", "currency"], ["tss", "TSS (employee)", "currency"],
                    ["taxable", "Taxable salary", "currency"], ["isr", "ISR withheld", "currency"],
                    ["scaleIsr", "ISR per annual scale", "currency"], ["difference", "Difference", "currency"]],
        "rows": out_rows,
        "note": "From every finalized Dominican Republic payslip paid in the calendar year.",
    }]
    return {"formSections": sections, "warnings": warnings, "totals": {**totals, "employees": len(rows)}}


def do_ir17_sections(items: list, period_label: str) -> dict:
    """IR-17 (specimen: other withholdings / supplementary pay): the month's items typed in as IR-17 records, each with
    its value, rate and tax. No item means IR-17 isn't required this month."""
    rows, warnings = [], []
    for rec in items:
        d = rec.data or {}
        rows.append({"employeeId": rec.employee_id, "employee": rec.employee_name, "item": d.get("description"),
                     "value": money(d.get("value")), "rate": f"{float(d.get('ratePct') or 0):g}%",
                     "tax": money(d.get("tax"))})
    rows.sort(key=lambda r: (r["employee"] or "", r["item"] or ""))
    totals = {"value": money(sum(r["value"] for r in rows)), "tax": money(sum(r["tax"] for r in rows))}
    if rows:
        rows.append({"employee": "Total", "item": "", "rate": "", **totals, "total": True})
    else:
        warnings.append(warning("INFO", "IR17_NOT_REQUIRED",
                                f"No IR-17 item is recorded for {period_label}: IR-17 is not required this month. "
                                f"Payments outside salary (for example a company vehicle) are recorded under "
                                f"{DO_RECORDS_FIX} -> IR-17 supplementary payment."))
    sections = [{
        "key": "ir17", "title": "IR-17 other withholdings", "kind": "table",
        "columns": [["employee", "Beneficiary", "text"], ["item", "Payment or benefit", "text"],
                    ["value", "Value", "currency"], ["rate", "Rate", "text"], ["tax", "Tax withheld", "currency"]],
        "rows": rows, "note": f"Typed in under {DO_RECORDS_FIX}. Payroll does not calculate these.",
    }]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "itemCount": len(items)}


def do_tss_suir_sections(rows: list, ceilings: dict, novelties: list) -> dict:
    """TSS SUIR payroll (specimen): per employee the NSS (the cedula when no NSS is recorded), salary, and the SFS, AFP
    and SRL bases each capped at its own ceiling, with the contributions; plus the month's novelties (hires and exits).

    ceilings: {"sfs", "afp", "srl"} monthly ceilings the payroll engine used."""
    out_rows, warnings = [], []
    for r in rows:
        salary = money(r["contributionPay"])
        nss = r.get("nss") or r.get("cedula")
        out_rows.append({
            "employeeId": r["employeeId"], "employee": r["employeeName"], "nss": mask_id(nss),
            "salary": salary, "sfsBase": money(min(salary, ceilings["sfs"])),
            "afpBase": money(min(salary, ceilings["afp"])), "srlBase": money(min(salary, ceilings["srl"])),
            "sfs": money(r["sfsEmployee"] + r["sfsEmployer"]), "afp": money(r["pensionEmployee"] + r["pensionEmployer"]),
            "srl": money(r["srlEmployer"]),
        })
    keys = ("salary", "sfsBase", "afpBase", "srlBase", "sfs", "afp", "srl")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", "nss": "", **totals, "total": True})
    no_nss = [r for r in rows if not (r.get("nss") or r.get("cedula"))]
    if no_nss:
        warnings.append(warning("WARNING", "NSS_MISSING",
                                f"No NSS or cedula is recorded for {names(no_nss)}. TSS identifies workers by NSS. Add "
                                f"it under {EMPLOYEE_FIX}.", who=no_nss))
    capped = [r for r in out_rows[:-1] if r["salary"] > min(ceilings.values())] if out_rows else []
    if not rows:
        warnings.append(warning("INFO", "NO_DO_PAY", "No finalized Dominican Republic pay in this month: TSS SUIR is nil."))
    sections = [
        {"key": "suir", "title": "TSS SUIR payroll", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["nss", "NSS", "text"], ["salary", "Salary", "currency"],
                     ["sfsBase", "SFS base", "currency"], ["afpBase", "AFP base", "currency"],
                     ["srlBase", "SRL base", "currency"], ["sfs", "SFS (employee + employer)", "currency"],
                     ["afp", "AFP (employee + employer)", "currency"], ["srl", "SRL (employer)", "currency"]],
         "rows": out_rows,
         "note": (f"Each base is the salary up to its monthly ceiling: SFS {ceilings['sfs']:,.2f}, AFP "
                  f"{ceilings['afp']:,.2f}, SRL {ceilings['srl']:,.2f}."
                  + (f" {len(capped)} employee(s) earn above at least one ceiling." if capped else ""))},
        {"key": "novelties", "title": "Novelties (hires and exits)", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["event", "Novelty", "text"], ["eventDate", "Date", "date"],
                     ["reportBy", "Report to TSS by", "date"]],
         "rows": [{"employeeId": n["employeeId"], "employee": n["employeeName"],
                   "event": "Hire" if n["event"] == "HIRE" else "Exit", "eventDate": n["eventDate"],
                   "reportBy": n["reportBy"]} for n in novelties],
         "note": "From each employee's joining and leaving date. Other novelties (salary changes, leave) are entered "
                 "in SUIR directly."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def do_tss_payment_sections(due: dict, payments: list, tss_totals, period_label: str) -> dict:
    """TSS notification and payment (specimen): the month's TSS by fund, employee and employer share, the total due,
    and the payment recorded; checked against the TSS SUIR generated for the month."""
    funds = [
        {"fund": "AFP (pension)", "employee": due["pensionEmployee"], "employer": due["pensionEmployer"]},
        {"fund": "SFS (health)", "employee": due["sfsEmployee"], "employer": due["sfsEmployer"]},
        {"fund": "SRL (occupational risk)", "employee": 0.0, "employer": due["srlEmployer"]},
        {"fund": "INFOTEP", "employee": 0.0, "employer": due["infotepEmployer"]},
    ]
    for f in funds:
        f["total"] = money(f["employee"] + f["employer"])
    funds.append({"fund": "Total", "employee": money(sum(f["employee"] for f in funds)),
                  "employer": money(sum(f["employer"] for f in funds)), "total": money(due["total"])})
    paid, balance, result, warnings = payment_check("TSS", money(due["total"]), payments, "TSS", DO_RECORDS_FIX,
                                                    period_label)
    if tss_totals is None and due["total"]:
        warnings.append(warning("INFO", "TSS_SUIR_NOT_GENERATED",
                                f"No TSS SUIR payroll has been generated for {period_label} yet."))
    elif tss_totals is not None:
        suir = money(sum(money(tss_totals.get(k)) for k in (
            "total_sfs_employee", "total_sfs_employer", "total_pension_employee", "total_pension_employer",
            "total_srl_employer")))
        own = money(due["total"] - due["infotepEmployer"])
        if abs(suir - own) >= 0.01:
            warnings.append(warning("WARNING", "TSS_SUIR_DIFFERS",
                                    f"The TSS SUIR for {period_label} totals {suir:,.2f} but finalized payroll now shows "
                                    f"{own:,.2f} (before INFOTEP). Generate TSS SUIR again."))
    summary = [
        {"key": "due", "label": "Total due to TSS", "value": money(due["total"]), "type": "currency"},
        {"key": "paid", "label": "Paid (recorded)", "value": paid if paid is not None else NOT_RECORDED, "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "funds", "title": "TSS notification by fund", "kind": "table",
         "columns": [["fund", "Fund", "text"], ["employee", "Employee share", "currency"],
                     ["employer", "Employer share", "currency"], ["total", "Total", "currency"]], "rows": funds},
        {"key": "payment", "title": "Payment", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "TSS payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {DO_RECORDS_FIX} -> TSS payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "paid": paid}


def year_closed(last_pay_date, year: int, today=None) -> bool:
    """A calendar year counts as closed once December has finalized pay or the year is over."""
    today = today or date.today()
    return bool(last_pay_date and last_pay_date.month == 12 and last_pay_date.year == year) or today > date(year, 12, 31)


# ── Barbados (Caribbean reports P3) ────────────────────────────────────────────────────────────────────────────────
BB_RECORDS_FIX = "Payroll -> Reports -> Barbados -> Statutory records"


def bb_missing_employer_ids(tin, nis=None, need_tin=True, need_nis=False) -> list:
    out = []
    if need_tin and not tin:
        out.append(warning("WARNING", "TIN_MISSING",
                           f"Your TAMIS TIN isn't set. The BRA needs it on every PAYE return. Add it under {EMPLOYER_FIX} "
                           "-> TAMIS TIN."))
    if need_nis and not nis:
        out.append(warning("WARNING", "NIS_EMPLOYER_MISSING",
                           f"Your NIS employer number isn't set. Add it under {EMPLOYER_FIX} -> NIS Number."))
    return out


def bb_a47_001_sections(employee: dict, fields: dict) -> dict:
    """A47:001 Employee Declaration (specimen): the employee's identity and the allowances and claims declared, from
    the A47 fields on the employee record. Payroll does not read them."""
    warnings = []
    rows = [
        {"key": "name", "label": "Employee", "value": employee["name"]},
        {"key": "tin", "label": "TAMIS TIN", "value": mask_id(fields.get("tamis_tin"))},
        {"key": "nis", "label": "NIS number", "value": mask_id(fields.get("nis_number"))},
        {"key": "start", "label": "Employment start date", "value": employee.get("startDate") or NOT_RECORDED},
    ]
    claims = [
        {"key": "personal", "label": "Personal allowance claimed", "value": _amount_or_nr(fields.get("a47_personal_allowance")),
         "type": "currency"},
        {"key": "other", "label": "Other claims", "value": _amount_or_nr(fields.get("a47_other_claims")), "type": "currency"},
        {"key": "previous", "label": "Pay from previous employment this year",
         "value": _amount_or_nr(fields.get("a47_previous_employment")), "type": "currency"},
        {"key": "signed", "label": "Declaration signed on", "value": fields.get("a47_signed_date") or NOT_RECORDED},
    ]
    if not fields.get("a47_signed_date"):
        warnings.append(warning("WARNING", "A47_NOT_SIGNED",
                                f"{employee['name']} has no signed A47:001 date. Ask the employee to sign the declaration "
                                f"and record the date under {EMPLOYEE_FIX} -> A47 declaration signed on."))
    if not fields.get("tamis_tin"):
        warnings.append(warning("WARNING", "TIN_MISSING_EMPLOYEE",
                                f"{employee['name']} has no TAMIS TIN. Add it under {EMPLOYEE_FIX}."))
    if not any(fields.get(k) for k in ("a47_personal_allowance", "a47_other_claims", "a47_previous_employment")):
        warnings.append(warning("INFO", "A47_NO_CLAIMS", "No allowance or claim is recorded on the A47 fields."))
    sections = [
        {"key": "employee", "title": "Employee", "kind": "rows", "rows": rows},
        {"key": "claims", "title": "Allowances and claims declared", "kind": "rows", "rows": claims,
         "note": "From the A47 fields on the employee record. Payroll does not use them to work out PAYE; each change "
                 "is a new version of this declaration when it is generated again."},
    ]
    return {"formSections": sections, "warnings": warnings}


def _amount_or_nr(value):
    if value in (None, ""):
        return NOT_RECORDED
    try:
        return money(value)
    except (TypeError, ValueError):
        return NOT_RECORDED


def bb_a47_004_sections(rows: list, payments: list, period_label: str) -> dict:
    """A47:004 PAYE remittance (specimen): per employee the TIN, remuneration, basic salary, allowances and PAYE, with
    totals, matched to the BRA payment recorded."""
    out_rows, warnings = [], []
    for r in rows:
        remuneration, basic = money(r["totalRemuneration"]), money(r["basicSalary"])
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "tin": mask_id(r.get("tamisTin")),
                         "remuneration": remuneration, "basic": basic,
                         "allowances": money(max(remuneration - basic, 0)), "paye": money(r["payeTaxDeducted"])})
    keys = ("remuneration", "basic", "allowances", "paye")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", "tin": "", **totals, "total": True})
    paid, balance, result, pay_warnings = payment_check("A47:004", totals["paye"], payments, "the BRA", BB_RECORDS_FIX,
                                                        period_label)
    warnings += pay_warnings
    no_tin = [r for r in rows if not r.get("tamisTin")]
    if no_tin:
        warnings.append(warning("WARNING", "TIN_MISSING_EMPLOYEE",
                                f"No TAMIS TIN is recorded for {names(no_tin)}. Add it under {EMPLOYEE_FIX}.", who=no_tin))
    if not rows:
        warnings.append(warning("INFO", "NO_BB_PAY", "No finalized Barbados pay in this month: the A47:004 is nil."))
    summary = [
        {"key": "paye", "label": "PAYE withheld", "value": totals["paye"], "type": "currency"},
        {"key": "paid", "label": "Paid to the BRA (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "A47:004 PAYE remittance", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["tin", "TAMIS TIN", "text"],
                     ["remuneration", "Remuneration", "currency"], ["basic", "Basic salary", "currency"],
                     ["allowances", "Allowances", "currency"], ["paye", "PAYE", "currency"]],
         "rows": out_rows, "note": "From finalized Barbados payslips paid in the month. Allowances = remuneration - basic."},
        {"key": "payment", "title": "Remittance", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "BRA payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {BB_RECORDS_FIX} -> BRA PAYE payment (A47:004)."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def bb_paye_annual_sections(rows: list, monthly: list, payments_by_month: dict, year: int) -> dict:
    """PAYE annual reconciliation (specimen): per employee the year's remuneration and PAYE withheld, and month by
    month the PAYE withheld against the PAYE remitted to the BRA (payment records), with the difference.

    monthly: [(month 1-12, PAYE withheld)]. payments_by_month: month -> [BB_PAYE_PAYMENT records]."""
    warnings, emp_rows = [], []
    for r in rows:
        emp_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "tin": mask_id(r.get("tamisTin")),
                         "remuneration": money(r["totalRemuneration"]), "paye": money(r["payeTaxDeducted"]),
                         "nis": money(r["nisEmployee"])})
    totals = {k: money(sum(r[k] for r in emp_rows)) for k in ("remuneration", "paye", "nis")}
    if emp_rows:
        emp_rows.append({"employee": "Total", "tin": "", **totals, "total": True})
    month_rows, short = [], []
    withheld_by_month = dict(monthly)
    for m in range(1, 13):
        withheld = money(withheld_by_month.get(m))
        recs = payments_by_month.get(m) or []
        remitted = money(sum(float((p.data or {}).get("amount") or 0) for p in recs)) if recs else None
        diff = money(withheld - remitted) if remitted is not None else (withheld if withheld else 0.0)
        if withheld and abs(diff) >= 0.01:
            short.append(f"{date(year, m, 1):%B}")
        month_rows.append({"month": f"{date(year, m, 1):%B}", "withheld": withheld,
                           "remitted": remitted if remitted is not None else NOT_RECORDED, "difference": diff})
    month_rows.append({"month": "Total", "withheld": money(sum(r["withheld"] for r in month_rows)),
                       "remitted": money(sum(r["remitted"] for r in month_rows if isinstance(r["remitted"], float))),
                       "difference": money(sum(r["difference"] for r in month_rows)), "total": True})
    if short:
        warnings.append(warning("WARNING", "PAYE_NOT_FULLY_REMITTED",
                                f"PAYE withheld isn't matched by a BRA payment for {', '.join(short)}. Record the payments "
                                f"under {BB_RECORDS_FIX} -> BRA PAYE payment (A47:004)."))
    if not rows:
        warnings.append(warning("INFO", "NO_BB_PAY", f"No finalized Barbados pay in {year}."))
    sections = [
        {"key": "employees", "title": f"PAYE by employee, {year}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["tin", "TAMIS TIN", "text"],
                     ["remuneration", "Remuneration", "currency"], ["paye", "PAYE withheld", "currency"],
                     ["nis", "NIS (employee)", "currency"]], "rows": emp_rows},
        {"key": "months", "title": "PAYE withheld and remitted by month", "kind": "table",
         "columns": [["month", "Month", "text"], ["withheld", "Withheld", "currency"], ["remitted", "Remitted", "currency"],
                     ["difference", "Difference", "currency"]], "rows": month_rows,
         "note": f"Remitted = the BRA payments recorded under {BB_RECORDS_FIX}."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def bb_nis_schedule_sections(rows: list, ceiling: float, payments: list, period_label: str) -> dict:
    """NIS contribution schedule (specimen): per employee the NIS number, gross, insurable earnings (capped at the
    monthly ceiling), NIS employee 11% / employer 12.75%, and the Resilience and Regeneration levy on both sides
    (uncapped), with totals, matched to the NIS payment recorded."""
    out_rows, warnings = [], []
    for r in rows:
        gross = money(r["totalRemuneration"])
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "nis": mask_id(r.get("nisNumber")),
                         "gross": gross, "insurable": money(min(gross, ceiling)),
                         "nisEmployee": money(r["nisEmployee"]), "nisEmployer": money(r["nisEmployer"]),
                         "rrEmployee": money(r["rrLevyEmployee"]), "rrEmployer": money(r["rrLevyEmployer"])})
    keys = ("gross", "insurable", "nisEmployee", "nisEmployer", "rrEmployee", "rrEmployer")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    totals["due"] = money(totals["nisEmployee"] + totals["nisEmployer"] + totals["rrEmployee"] + totals["rrEmployer"])
    if out_rows:
        out_rows.append({"employee": "Total", "nis": "", **{k: totals[k] for k in keys}, "total": True})
    paid, balance, result, pay_warnings = payment_check("NIS schedule", totals["due"], payments, "the NIS",
                                                        BB_RECORDS_FIX, period_label)
    warnings += pay_warnings
    no_nis = [r for r in rows if not r.get("nisNumber")]
    if no_nis:
        warnings.append(warning("WARNING", "NIS_MISSING",
                                f"No NIS number is recorded for {names(no_nis)}. Add it under {EMPLOYEE_FIX}.", who=no_nis))
    warnings.append(warning("INFO", "NIS_FORM_NUMBER",
                            "No NIS form number is assumed: this is the contribution schedule in the specimen's layout. "
                            "File it in the format the National Insurance and Social Security Service asks for."))
    if not rows:
        warnings.append(warning("INFO", "NO_BB_PAY", "No finalized Barbados pay in this month: the NIS schedule is nil."))
    summary = [
        {"key": "due", "label": "NIS and R&R due (employee + employer)", "value": totals["due"], "type": "currency"},
        {"key": "paid", "label": "Paid to the NIS (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "NIS contribution schedule", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["nis", "NIS number", "text"], ["gross", "Gross", "currency"],
                     ["insurable", "Insurable earnings", "currency"], ["nisEmployee", "NIS employee", "currency"],
                     ["nisEmployer", "NIS employer", "currency"], ["rrEmployee", "R&R employee", "currency"],
                     ["rrEmployer", "R&R employer", "currency"]],
         "rows": out_rows,
         "note": f"Insurable earnings are capped at {ceiling:,.2f} a month; the Resilience and Regeneration levy is on "
                 "all earnings (never capped)."},
        {"key": "payment", "title": "Payment", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "NIS payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {BB_RECORDS_FIX} -> NIS payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


# ── The Bahamas (Caribbean reports P4) ─────────────────────────────────────────────────────────────────────────────
BS_RECORDS_FIX = "Payroll -> Reports -> The Bahamas -> Statutory records"


def bs_missing_employer_ids(nib_employer) -> list:
    if nib_employer:
        return []
    return [warning("WARNING", "NIB_EMPLOYER_MISSING",
                    f"Your NIB employer number isn't set. NIB needs it on every return. Add it under {EMPLOYER_FIX} -> "
                    "NIB Employer Number.")]


def bs_c10_sections(rows: list, ceiling: float, payments: list, period_label: str) -> dict:
    """NIB employer return / C10 schedule (specimen): per employee the NIB number, gross, insurable wages (capped at
    the ceiling the payroll engine used), employee 4.65% and employer 6.65% contributions and the total, matched to
    the NIB payment recorded."""
    out_rows, warnings = [], []
    for r in rows:
        gross = money(r["insurableEarnings"])
        ee, er = money(r["nibEmployee"]), money(r["nibEmployer"])
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "nib": mask_id(r.get("nibNumber")),
                         "gross": gross, "insurable": money(min(gross, ceiling)), "nibEmployee": ee,
                         "nibEmployer": er, "totalNib": money(ee + er)})
    keys = ("gross", "insurable", "nibEmployee", "nibEmployer", "totalNib")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", "nib": "", **totals, "total": True})
    paid, balance, result, pay_warnings = payment_check("C10", totals["totalNib"], payments, "the NIB", BS_RECORDS_FIX,
                                                        period_label)
    warnings += pay_warnings
    no_nib = [r for r in rows if not r.get("nibNumber")]
    if no_nib:
        warnings.append(warning("WARNING", "NIB_MISSING",
                                f"No NIB number is recorded for {names(no_nib)}. Add it under {EMPLOYEE_FIX}.", who=no_nib))
    if not rows:
        warnings.append(warning("INFO", "NO_BS_PAY", "No finalized Bahamas pay in this month: the C10 is nil."))
    summary = [
        {"key": "due", "label": "NIB due (employee + employer)", "value": totals["totalNib"], "type": "currency"},
        {"key": "paid", "label": "Paid to the NIB (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "NIB contribution schedule (C10)", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["nib", "NIB number", "text"], ["gross", "Gross wages", "currency"],
                     ["insurable", "Insurable wages", "currency"], ["nibEmployee", "Employee", "currency"],
                     ["nibEmployer", "Employer", "currency"], ["totalNib", "Total", "currency"]],
         "rows": out_rows,
         "note": f"Insurable wages are capped at {ceiling:,.2f} a month (the ceiling payroll used for the month)."},
        {"key": "payment", "title": "Payment", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "NIB payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {BS_RECORDS_FIX} -> NIB payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def bs_wage_register_sections(rows: list, leavers: list, ceiling: float, period_label: str) -> dict:
    """Payroll wage register and final pay report (2026-12-17 catalogue, Bahamas D; 2026-12-30). rows: one per
    employee paid in the month (basic, overtime, other pay, gross, the pay NIB was charged on before the ceiling, NIB
    employee / employer, deductions, net). leavers: employees whose leaving date falls in the month, with their
    final pay. The NIB contribution wage is shown apart from gross, capped at the monthly ceiling payroll used."""
    out_rows, warnings = [], []
    for r in rows:
        gross = money(r["gross"])
        nib_wage = money(min(money(r["nibWage"]), ceiling))
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "code": r.get("employeeCode") or "",
                         "basic": money(r["basic"]), "overtime": money(r["overtime"]), "other": money(r["other"]),
                         "gross": gross, "nibWage": nib_wage, "notNib": money(max(gross - nib_wage, 0)),
                         "nibEmployee": money(r["nibEmployee"]), "nibEmployer": money(r["nibEmployer"]),
                         "deductions": money(r["deductions"]), "net": money(r["net"])})
    keys = ("basic", "overtime", "other", "gross", "nibWage", "notNib", "nibEmployee", "nibEmployer", "deductions", "net")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", "code": "", **totals, "total": True})

    final_rows = []
    for lv in leavers:
        paid = lv.get("finalPayDate") is not None
        final_rows.append({"employeeId": lv["employeeId"], "employee": lv["employeeName"],
                           "leftOn": lv["dateOfLeaving"], "finalPayDate": lv.get("finalPayDate") or NOT_RECORDED,
                           "gross": money(lv.get("gross")), "nibWage": money(min(money(lv.get("nibWage")), ceiling)),
                           "nibEmployee": money(lv.get("nibEmployee")), "net": money(lv.get("net"))})
        if not paid:
            warnings.append(warning("WARNING", "FINAL_PAY_MISSING",
                                    f"{lv['employeeName']} left on {lv['dateOfLeaving']} but has no finalized pay in "
                                    f"{period_label}. Run their final pay, or check the leaving date."))
    if not rows:
        warnings.append(warning("INFO", "NO_BS_PAY", f"No finalized Bahamas pay in {period_label}: the register is empty."))
    warnings.append(warning("INFO", "BS_WAGE_ELEMENTS",
                            "Tips / gratuities and severance are not separate pay elements in payroll (their NIB "
                            "treatment, BS-013, is not confirmed). Any paid are inside gross pay and the NIB wage as "
                            "payroll charged them."))
    sections = [
        {"key": "register", "title": f"Wage register: {period_label}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["code", "Code", "text"], ["basic", "Basic pay", "currency"],
                     ["overtime", "Overtime", "currency"], ["other", "Other pay", "currency"],
                     ["gross", "Gross wages", "currency"], ["nibWage", "NIB contribution wage", "currency"],
                     ["notNib", "Not subject to NIB", "currency"], ["nibEmployee", "NIB employee", "currency"],
                     ["nibEmployer", "NIB employer", "currency"], ["deductions", "Deductions", "currency"],
                     ["net", "Net pay", "currency"]],
         "rows": out_rows,
         "note": (f"NIB contribution wage = pay NIB was charged on, capped at {ceiling:,.2f} a month. "
                  "Not subject to NIB = gross above that (the ceiling, and policy overtime left out of NIB). "
                  "Keep this register for at least 3 years.")},
        {"key": "final_pay", "title": "Final pay (employees who left this month)", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["leftOn", "Left on", "text"],
                     ["finalPayDate", "Final pay date", "text"], ["gross", "Final gross", "currency"],
                     ["nibWage", "NIB contribution wage", "currency"], ["nibEmployee", "NIB employee", "currency"],
                     ["net", "Final net pay", "currency"]],
         "rows": final_rows,
         "note": "No employee left this month." if not final_rows else
                 "Final pay is the finalized pay dated in this month for an employee whose leaving date is in it."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "leavers": len(final_rows)}


def bs_annual_statement_sections(employee: dict, quarters: list, year: int) -> dict:
    """Employee annual NIB statement (specimen): by quarter the weeks credited, insurable wages and the employee and
    employer contributions, with the year's totals.

    quarters: [{quarter 1-4, weeks, insurable, nibEmployee, nibEmployer}]."""
    warnings, rows = [], []
    for q in quarters:
        rows.append({"quarter": f"Q{q['quarter']} {year}", "weeks": q["weeks"], "insurable": money(q["insurable"]),
                     "nibEmployee": money(q["nibEmployee"]), "nibEmployer": money(q["nibEmployer"]),
                     "totalNib": money(q["nibEmployee"] + q["nibEmployer"])})
    rows.append({"quarter": "Total", "weeks": sum(r["weeks"] for r in rows),
                 **{k: money(sum(r[k] for r in rows)) for k in ("insurable", "nibEmployee", "nibEmployer", "totalNib")},
                 "total": True})
    if not employee.get("nib"):
        warnings.append(warning("WARNING", "NIB_MISSING",
                                f"{employee['name']} has no NIB number. Add it under {EMPLOYEE_FIX}."))
    if not any(q["weeks"] for q in quarters):
        warnings.append(warning("INFO", "NO_BS_PAY", f"{employee['name']} has no finalized Bahamas pay in {year}."))
    sections = [
        {"key": "employee", "title": "Employee", "kind": "rows", "rows": [
            {"key": "name", "label": "Employee", "value": employee["name"]},
            {"key": "nib", "label": "NIB number", "value": mask_id(employee.get("nib"))}]},
        {"key": "quarters", "title": f"Contributions in {year}", "kind": "table",
         "columns": [["quarter", "Quarter", "text"], ["weeks", "Weeks credited", "text"],
                     ["insurable", "Insurable wages", "currency"], ["nibEmployee", "Employee", "currency"],
                     ["nibEmployer", "Employer", "currency"], ["totalNib", "Total", "currency"]],
         "rows": rows,
         "note": "Weeks credited = the contribution weeks (Mondays) in each month with NIB paid on finalized payroll."},
    ]
    return {"formSections": sections, "warnings": warnings}


def bs_arrears_sections(rows: list, arrears: list, payments: list, period_label: str) -> dict:
    """NIB payment and arrears reconciliation (specimen): per employee the employee share due, deducted, the employer
    share and arrears (an employee share not deducted on time, borne by the employer and never taken back from pay),
    with the total due against the NIB paid.

    rows: the month's C10 rows; arrears: active BS_NIB_ARREARS_ITEM records for the month (employee_name set)."""
    by_employee: dict = {}
    for rec in arrears:
        by_employee.setdefault(rec.employee_id, []).append(rec)
    out_rows, warnings = [], []
    seen = set()
    for r in rows:
        recs = by_employee.get(r["employeeId"]) or []
        seen.add(r["employeeId"])
        arrears_amount = money(sum(float((a.data or {}).get("amount") or 0) for a in recs))
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"],
                         "employeeDue": money(r["nibEmployee"]), "deducted": money(r["nibEmployee"]),
                         "employerShare": money(r["nibEmployer"]), "arrears": arrears_amount,
                         "totalDue": money(r["nibEmployee"] + r["nibEmployer"] + arrears_amount)})
    for employee_id, recs in by_employee.items():
        if employee_id in seen:
            continue
        arrears_amount = money(sum(float((a.data or {}).get("amount") or 0) for a in recs))
        out_rows.append({"employeeId": employee_id, "employee": recs[0].employee_name, "employeeDue": 0.0,
                         "deducted": 0.0, "employerShare": 0.0, "arrears": arrears_amount, "totalDue": arrears_amount})
    keys = ("employeeDue", "deducted", "employerShare", "arrears", "totalDue")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", **totals, "total": True})
    paid, balance, result, pay_warnings = payment_check("NIB and arrears", totals["totalDue"], payments, "the NIB",
                                                        BS_RECORDS_FIX, period_label)
    warnings += pay_warnings
    if totals["arrears"]:
        warnings.append(warning("INFO", "ARREARS_EMPLOYER_BORNE",
                                f"Arrears of {totals['arrears']:,.2f} are borne by the employer: they are never taken "
                                "back from the employee's later pay."))
    summary = [
        {"key": "due", "label": "Total due (contributions + arrears)", "value": totals["totalDue"], "type": "currency"},
        {"key": "paid", "label": "Paid to the NIB (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "NIB payment and arrears", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["employeeDue", "Employee share due", "currency"],
                     ["deducted", "Deducted", "currency"], ["employerShare", "Employer share", "currency"],
                     ["arrears", "Arrears (employer borne)", "currency"], ["totalDue", "Total due", "currency"]],
         "rows": out_rows,
         "note": f"Arrears are typed in under {BS_RECORDS_FIX} -> NIB arrears for the month they belong to."},
        {"key": "payment", "title": "Payment", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "NIB payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments)},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def mondays_in_month(year: int, month: int) -> int:
    first = date(year, month, 1)
    days = (date(year + (month == 12), month % 12 + 1, 1) - first).days
    return sum(1 for d in range(days) if (first.toordinal() + d) % 7 == 1)   # date.toordinal() % 7 == 1 is a Monday


# ── Cayman Islands (Caribbean reports P5) ──────────────────────────────────────────────────────────────────────────
KY_RECORDS_FIX = "Payroll -> Reports -> Cayman Islands -> Statutory records"
KY_NO_INCOME_TAX = {"key": "categoryA", "title": "Income tax withholding", "kind": "text",
                    "text": "Not applicable: the Cayman Islands has no income-tax withholding."}
KY_HEALTH_NOTICE_DAYS = 15


def ky_member_number(fields: dict):
    return fields.get("pension_member_number") or fields.get("nib_member_number")


def ky_pension_schedule_sections(rows: list, monthly_cap: float, period_label: str) -> dict:
    """Pension remittance schedule (specimen): per employee the member number, gross, pensionable earnings (capped at
    the monthly share of the annual cap), employee 5% and employer 5% and the total."""
    out_rows, warnings = [], []
    for r in rows:
        gross = money(r["pensionableEarnings"])
        ee, er = money(r["pensionEmployee"]), money(r["pensionEmployer"])
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"],
                         "member": mask_id(r.get("pensionMemberNumber")), "gross": gross,
                         "pensionable": money(min(gross, monthly_cap)), "employeePension": ee, "employerPension": er,
                         "totalPension": money(ee + er)})
    keys = ("gross", "pensionable", "employeePension", "employerPension", "totalPension")
    totals = {k: money(sum(r[k] for r in out_rows)) for k in keys}
    if out_rows:
        out_rows.append({"employee": "Total", "member": "", **totals, "total": True})
    no_member = [r for r in rows if not r.get("pensionMemberNumber")]
    if no_member:
        warnings.append(warning("WARNING", "PENSION_MEMBER_MISSING",
                                f"No pension member number is recorded for {names(no_member)}. The provider matches "
                                f"contributions by member number. Add it under {EMPLOYEE_FIX}.", who=no_member))
    if not rows:
        warnings.append(warning("INFO", "NO_KY_PAY", f"No finalized Cayman Islands pay in {period_label}."))
    sections = [
        KY_NO_INCOME_TAX,
        {"key": "employees", "title": "Pension remittance schedule", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["member", "Member number", "text"], ["gross", "Gross", "currency"],
                     ["pensionable", "Pensionable earnings", "currency"], ["employeePension", "Employee 5%", "currency"],
                     ["employerPension", "Employer 5%", "currency"], ["totalPension", "Total", "currency"]],
         "rows": out_rows,
         "note": f"Pensionable earnings are capped at {monthly_cap:,.2f} a month (the annual cap / 12)."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def ky_pension_events_sections(events: list, missing_status: list, period_label: str) -> dict:
    """Pension commencement and termination events (specimen): who starts contributing in the month (a Caymanian from
    the joining date, a work-permit holder after the waiting period) and who stops (leaving date)."""
    warnings = []
    if missing_status:
        warnings.append(warning("WARNING", "KY_STATUS_MISSING",
                                f"{names(missing_status)}: Caymanian or work-permit holder isn't recorded, so the "
                                f"pension start date can't be worked out. Add it under {EMPLOYEE_FIX}.", who=missing_status))
    if not events:
        warnings.append(warning("INFO", "NO_PENSION_EVENTS", f"No pension commencement or termination in {period_label}."))
    sections = [
        KY_NO_INCOME_TAX,
        {"key": "events", "title": "Pension commencements and terminations", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["status", "Status", "text"], ["event", "Event", "text"],
                     ["eventDate", "Date", "date"], ["basis", "Basis", "text"]],
         "rows": events,
         "note": "Caymanians join from their first day; work-permit holders after the waiting period in the employer "
                 "settings. Terminations come from the leaving date."},
    ]
    return {"formSections": sections, "warnings": warnings}


def ky_pension_recon_sections(rows: list, rates: tuple, monthly_cap: float, remittances: list, due_date,
                              period_label: str) -> dict:
    """Pension reconciliation (specimen): per employee the contribution required (employee + employer % of pensionable
    earnings), deducted on payroll, and in total against the amount remitted to the provider and the amount it
    allocated; a late or short remittance is listed."""
    ee_rate, er_rate = rates
    out_rows, warnings, differs = [], [], []
    for r in rows:
        pensionable = money(min(r["pensionableEarnings"], monthly_cap))
        required = money(pensionable * ee_rate) + money(pensionable * er_rate)
        deducted = money(r["pensionEmployee"] + r["pensionEmployer"])
        diff = money(deducted - required)
        if abs(diff) >= 0.01:
            differs.append(r)
        out_rows.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "pensionable": pensionable,
                         "required": required, "deducted": deducted, "difference": diff})
    totals = {k: money(sum(r[k] for r in out_rows)) for k in ("pensionable", "required", "deducted", "difference")}
    if out_rows:
        out_rows.append({"employee": "Total", **totals, "total": True})
    if differs:
        warnings.append(warning("INFO", "PENSION_REQUIRED_DIFFERS",
                                f"Pension on payroll differs from the standard rate for {names(differs)} (the annual cap "
                                "was reached, or a work-permit holder is still in the waiting period)."))
    remitted = money(sum(float((p.data or {}).get("amount") or 0) for p in remittances)) if remittances else None
    allocated_values = [(p.data or {}).get("allocatedAmount") for p in remittances]
    allocated = (money(sum(float(a) for a in allocated_values if a is not None))
                 if remittances and any(a is not None for a in allocated_values) else None)
    late = [p for p in remittances if due_date and (p.data or {}).get("paidDate") and
            (p.data or {})["paidDate"] > due_date.isoformat()]
    if remittances is not None and not remittances and totals["deducted"]:
        warnings.append(warning("WARNING", "PAYMENT_NOT_RECORDED",
                                f"No pension remittance is recorded for {period_label}. Record it under "
                                f"{KY_RECORDS_FIX} -> Pension remittance once paid."))
    elif remitted is not None and abs(remitted - totals["deducted"]) >= 0.01:
        warnings.append(warning("WARNING", "REMITTANCE_DIFFERS",
                                f"{remitted:,.2f} was remitted for {period_label}, but payroll deducted "
                                f"{totals['deducted']:,.2f}."))
    if allocated is not None and remitted is not None and abs(allocated - remitted) >= 0.01:
        warnings.append(warning("WARNING", "NOT_FULLY_ALLOCATED",
                                f"The provider allocated {allocated:,.2f} of the {remitted:,.2f} remitted. Ask the "
                                "provider about the difference."))
    if late:
        warnings.append(warning("WARNING", "LATE_REMITTANCE",
                                f"Remitted after the due date ({due_date.isoformat()}): "
                                + ", ".join((p.data or {}).get("paidDate") for p in late) + "."))
    summary = [
        {"key": "deducted", "label": "Deducted on payroll (employee + employer)", "value": totals["deducted"],
         "type": "currency"},
        {"key": "remitted", "label": "Remitted to the provider (recorded)",
         "value": remitted if remitted is not None else NOT_RECORDED, "type": "currency"},
        {"key": "allocated", "label": "Allocated by the provider",
         "value": allocated if allocated is not None else NOT_RECORDED, "type": "currency"},
        {"key": "dueDate", "label": "Due date", "value": due_date.isoformat() if due_date else NOT_RECORDED},
        {"key": "late", "label": "Late remittances", "value": len(late)},
    ]
    sections = [
        KY_NO_INCOME_TAX,
        {"key": "employees", "title": "Required and deducted", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["pensionable", "Pensionable earnings", "currency"],
                     ["required", "Required (employee + employer)", "currency"],
                     ["deducted", "Deducted on payroll", "currency"], ["difference", "Difference", "currency"]],
         "rows": out_rows},
        {"key": "remittance", "title": "Remitted and allocated", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "Pension remittances recorded", "kind": "table",
         "columns": [["paidDate", "Paid on", "date"], ["amount", "Amount", "currency"],
                     ["allocated", "Allocated", "currency"], ["reference", "Acknowledgement", "text"]],
         "rows": [{"paidDate": (p.data or {}).get("paidDate"), "amount": (p.data or {}).get("amount"),
                   "allocated": (p.data or {}).get("allocatedAmount"),
                   "reference": (p.data or {}).get("acknowledgement") or (p.data or {}).get("reference")}
                  for p in remittances],
         "note": f"Typed in under {KY_RECORDS_FIX} -> Pension remittance."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "remitted": remitted}


def _iso(value):
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def ky_health_register_sections(employees: list, as_of) -> dict:
    """Health coverage register (specimen): per employee the insurer, policy, cover start date and the date the
    employee was told; warns when no cover is recorded or the notice came more than 15 days after the cover started.

    employees: [{employeeId, name, fields}] - Cayman Islands employees in employment on `as_of`."""
    rows, warnings, no_cover, late = [], [], [], []
    for e in employees:
        f = e["fields"]
        start, notice = f.get("health_effective_date"), f.get("health_notice_date")
        status = "Covered" if f.get("health_insurer") and f.get("health_policy_number") else "No cover recorded"
        if status != "Covered":
            no_cover.append({"employeeId": e["employeeId"], "employeeName": e["name"]})
        elif _iso(start) and _iso(notice) and (_iso(notice) - _iso(start)).days > KY_HEALTH_NOTICE_DAYS:
            late.append({"employeeName": e["name"]})
            status = "Notice late"
        elif start and not notice:
            status = "Notice not recorded"
        rows.append({"employeeId": e["employeeId"], "employee": e["name"], "insurer": f.get("health_insurer") or NOT_RECORDED,
                     "policy": f.get("health_policy_number") or NOT_RECORDED, "start": start, "notice": notice,
                     "status": status})
    if no_cover:
        warnings.append(warning("WARNING", "HEALTH_COVER_MISSING",
                                f"No health insurance is recorded for {names(no_cover)}. Every employee must be covered "
                                f"by an approved insurer. Add the insurer and policy under {EMPLOYEE_FIX}.", who=no_cover))
    if late:
        warnings.append(warning("WARNING", "HEALTH_NOTICE_LATE",
                                f"The health cover notice was given more than {KY_HEALTH_NOTICE_DAYS} days after cover "
                                f"started for {names(late)}."))
    if not employees:
        warnings.append(warning("INFO", "NO_KY_EMPLOYEES", "No Cayman Islands employees in employment."))
    sections = [
        {"key": "register", "title": f"Health coverage register at {as_of:%d %B %Y}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["insurer", "Insurer", "text"], ["policy", "Policy", "text"],
                     ["start", "Cover start", "date"], ["notice", "Notice given", "date"], ["status", "Status", "text"]],
         "rows": rows, "note": "From the health fields on each employee's record."},
    ]
    return {"formSections": sections, "warnings": warnings}


def ky_health_premium_sections(employees: list, payments: list, period_label: str) -> dict:
    """Health premium and recovery reconciliation (specimen): per employee the monthly premium, the employee's share to
    recover (the recovery % on the premium, 50% when blank), the employer's cost, and in total against the premiums
    paid to the insurer. Report only: payroll does not deduct the premium.

    Bug 56 (2026-12-30): an employee without a premium is listed as "Not recorded"; with none recorded at all the totals
    are None / "Not recorded", never 0, and with some missing the result says how many are included."""
    rows, warnings, no_premium = [], [], []
    for e in employees:
        f = e["fields"]
        row = {"employeeId": e["employeeId"], "employee": e["name"], "insurer": f.get("health_insurer") or NOT_RECORDED}
        if f.get("health_monthly_premium") in (None, ""):
            no_premium.append({"employeeId": e["employeeId"], "employeeName": e["name"]})
            rows.append({**row, "premium": NOT_RECORDED, "recoveryPct": "", "recovered": NOT_RECORDED,
                         "employerCost": NOT_RECORDED})
            continue
        premium = money(f.get("health_monthly_premium"))
        pct_value = f.get("health_recovery_pct")
        pct = 50.0 if pct_value in (None, "") else float(pct_value)
        recovered = money(premium * pct / 100)
        rows.append({**row, "premium": premium, "recoveryPct": f"{pct:g}%", "recovered": recovered,
                     "employerCost": money(premium - recovered)})
    keys = ("premium", "recovered", "employerCost")
    with_premium = len(employees) - len(no_premium)
    totals = {k: money(sum(r[k] for r in rows if r[k] != NOT_RECORDED)) if with_premium or not employees else None
              for k in keys}
    if with_premium:
        rows.append({"employee": "Total" if not no_premium else f"Total ({with_premium} of {len(employees)} employees)",
                     "insurer": "", "recoveryPct": "", **totals, "total": True})
    if no_premium:
        warnings.append(warning("WARNING", "HEALTH_PREMIUM_MISSING",
                                f"No monthly health premium is recorded for {len(no_premium)} of {len(employees)} "
                                f"employees: {names(no_premium)}. The premiums, employee share and employer cost can't "
                                f"be worked out without it. Add it under {EMPLOYEE_FIX}.", who=no_premium))
        # The amount due isn't known yet, so what was paid is shown but not judged as under- or overpaid.
        paid = money(sum(float((p.data or {}).get("amount") or 0) for p in payments)) if payments else None
        balance = NOT_RECORDED
        result = ("Premiums not recorded" if not with_premium
                  else f"Incomplete: {with_premium} of {len(employees)} employees have a premium")
        if with_premium and not payments:
            warnings += payment_check("Health premium", totals["premium"], payments, "the health insurer", KY_RECORDS_FIX,
                                      period_label)[3]
    else:
        paid, balance, result, pay_warnings = payment_check("Health premium", totals["premium"], payments,
                                                            "the health insurer", KY_RECORDS_FIX, period_label)
        warnings += pay_warnings
    if not employees:
        warnings.append(warning("INFO", "NO_KY_EMPLOYEES", "No Cayman Islands employees in employment."))
    warnings.append(warning("INFO", "PREMIUM_NOT_DEDUCTED",
                            "Report only: the employee's share is not deducted by payroll. Recover it as agreed with "
                            "the employee."))
    summary = [
        {"key": "premium", "label": "Premiums for the month",
         "value": totals["premium"] if totals["premium"] is not None else NOT_RECORDED, "type": "currency"},
        {"key": "paid", "label": "Paid to the insurer (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "Health premium and recovery (not deducted by payroll)", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["insurer", "Insurer", "text"], ["premium", "Premium", "currency"],
                     ["recoveryPct", "Employee share %", "text"],
                     ["recovered", "Employee share (to recover)", "currency"],
                     ["employerCost", "Employer cost", "currency"]],
         "rows": rows},
        {"key": "payment", "title": "Paid to the insurer", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "Premium payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {KY_RECORDS_FIX} -> Health insurance premium payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


# ── Puerto Rico (Caribbean reports 2 P2, 2026-12-28) ───────────────────────────────────────────────────────────────
# Rows passed in per employee: {employeeId, employeeName, ssn, wages, prTax, ssTax, ssTaxEmployer, medicare,
# medicareEmployer, sinot, contributionPay, futa}. Hacienda withholding comes from the payslip; nothing is recalculated.
PR_RECORDS_FIX = "Payroll -> Reports -> Puerto Rico -> Statutory records"
PR_FUTA_NET_RATE = 0.006   # Form 940: 6.0% less the 5.4% credit for Puerto Rico unemployment paid on time.
PR_FUTA_GROSS_RATE = 0.06


def pr_missing_ein(ein) -> list:
    if ein:
        return []
    return [warning("WARNING", "EIN_MISSING",
                    f"Your employer identification number isn't set. Hacienda and the IRS need it on every return. "
                    f"Add it under {EMPLOYER_FIX} -> Hacienda Employer Identification Number.")]


def _pr_ssn_warning(rows: list) -> list:
    no_ssn = [r for r in rows if not r.get("ssn")]
    if not no_ssn:
        return []
    return [warning("WARNING", "SSN_MISSING",
                    f"No Social Security number is recorded for {names(no_ssn)}. Hacienda and the SSA match wages by "
                    f"SSN. Add it under {EMPLOYEE_FIX}.", who=no_ssn)]


def pr_499r1a_sections(rows: list, payments: list, period_label: str) -> dict:
    """499R-1A (specimen: monthly deposit): per employee the wages and Puerto Rico income tax withheld in the month,
    with the deposit to Hacienda recorded for it."""
    out_rows = [{"employeeId": r["employeeId"], "employee": r["employeeName"], "ssn": mask_id(r.get("ssn")),
                 "wages": money(r["wages"]), "prTax": money(r["prTax"])} for r in rows]
    totals = {"wages": money(sum(r["wages"] for r in out_rows)), "prTax": money(sum(r["prTax"] for r in out_rows))}
    if out_rows:
        out_rows.append({"employee": "Total", "ssn": "", **totals, "total": True})
    warnings = _pr_ssn_warning(rows)
    if not rows:
        warnings.append(warning("INFO", "NO_PR_PAY", f"No finalized Puerto Rico pay in {period_label}: nothing to deposit."))
    paid, balance, result, pay_warnings = payment_check("499R-1A", totals["prTax"], payments, "Hacienda",
                                                        PR_RECORDS_FIX, period_label)
    warnings += pay_warnings
    summary = [
        {"key": "employees", "label": "Employees paid", "value": len(rows)},
        {"key": "wages", "label": "Wages paid", "value": totals["wages"], "type": "currency"},
        {"key": "prTax", "label": "Puerto Rico income tax withheld", "value": totals["prTax"], "type": "currency"},
        {"key": "paid", "label": "Deposited with Hacienda (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance (withheld - deposited)", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "summary", "title": "Monthly deposit of income tax withheld", "kind": "rows", "rows": summary,
         "note": "From finalized Puerto Rico payslips paid in the month."},
        {"key": "employees", "title": "Tax withheld by employee", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["ssn", "SSN", "text"], ["wages", "Wages", "currency"],
                     ["prTax", "Income tax withheld", "currency"]], "rows": out_rows},
        {"key": "payments", "title": "Hacienda deposits recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {PR_RECORDS_FIX} -> Hacienda deposit (499R-1A)."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def pr_499r1b_sections(months: list, quarter_label: str) -> dict:
    """499R-1B (specimen: quarterly return): the quarter month by month - wages, tax withheld, deposits recorded and
    the 499R-1A generated for the month.

    months: [{label, wages, prTax, deposited (None = nothing recorded), r1a (tax on the generated 499R-1A or None)}]."""
    warnings, rows = [], []
    for m in months:
        deposited = m["deposited"]
        if m["r1a"] is None:
            r1a = "Not generated"
        elif abs(money(m["r1a"]) - money(m["prTax"])) < 0.01:
            r1a = "Matches"
        else:
            r1a = "Differs - generate 499R-1A again"
            warnings.append(warning("WARNING", "R1A_DIFFERS",
                                    f"The 499R-1A for {m['label']} shows {money(m['r1a']):,.2f} withheld, but finalized "
                                    f"payroll now shows {money(m['prTax']):,.2f}. Generate the 499R-1A again."))
        balance = money(m["prTax"] - (deposited or 0)) if deposited is not None else NOT_RECORDED
        rows.append({"month": m["label"], "wages": money(m["wages"]), "prTax": money(m["prTax"]),
                     "deposited": money(deposited) if deposited is not None else NOT_RECORDED, "balance": balance,
                     "r1a": r1a})
    totals = {"wages": money(sum(m["wages"] for m in months)), "prTax": money(sum(m["prTax"] for m in months)),
              "deposited": money(sum(m["deposited"] or 0 for m in months))}
    rows.append({"month": "Quarter total", **totals, "balance": money(totals["prTax"] - totals["deposited"]),
                 "r1a": "", "total": True})
    undeposited = [m["label"] for m in months if m["prTax"] and m["deposited"] is None]
    if undeposited:
        warnings.append(warning("WARNING", "DEPOSIT_NOT_RECORDED",
                                f"No Hacienda deposit is recorded for {', '.join(undeposited)}. Record it under "
                                f"{PR_RECORDS_FIX} -> Hacienda deposit once it is paid."))
    elif abs(totals["prTax"] - totals["deposited"]) >= 0.01:
        warnings.append(warning("WARNING", "DEPOSITS_DIFFER",
                                f"Tax withheld in {quarter_label} is {totals['prTax']:,.2f}; deposits recorded total "
                                f"{totals['deposited']:,.2f}."))
    sections = [{
        "key": "months", "title": f"499R-1B quarterly return - {quarter_label}", "kind": "table",
        "columns": [["month", "Month", "text"], ["wages", "Wages", "currency"], ["prTax", "Tax withheld", "currency"],
                    ["deposited", "Deposited with Hacienda", "currency"], ["balance", "Balance", "currency"],
                    ["r1a", "499R-1A", "text"]],
        "rows": rows, "note": "Wages and tax from finalized Puerto Rico payslips by pay date; deposits from Statutory records.",
    }]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def pr_941_sections(lines: dict, months: list, deposits: float, deposits_recorded: bool, quarter_label: str) -> dict:
    """Form 941 (specimen: Social Security, Medicare and Additional Medicare; no federal income tax for Puerto Rico
    wages). lines: employees, wages, ssWages, ssTax (both shares), medicareWages, medicareTax (both shares).
    months: [{label, liability}] for line 16."""
    total = money(lines["ssTax"] + lines["medicareTax"])
    balance = money(total - deposits)
    warnings = []
    if not deposits_recorded and total:
        warnings.append(warning("WARNING", "DEPOSIT_NOT_RECORDED",
                                f"No IRS deposit for Form 941 is recorded in {quarter_label}. Record it under "
                                f"{PR_RECORDS_FIX} -> IRS deposit (Form 941 / 940)."))
    elif abs(balance) >= 0.01 and total:
        warnings.append(warning("WARNING", "DEPOSITS_DIFFER",
                                f"Form 941 taxes for {quarter_label} are {total:,.2f}; IRS deposits recorded total "
                                f"{deposits:,.2f} ({'balance due' if balance > 0 else 'overpaid'} {abs(balance):,.2f})."))
    rows = [
        {"key": "line1", "label": "1  Employees paid", "value": lines["employees"]},
        {"key": "line2", "label": "2  Wages, tips and other compensation", "value": money(lines["wages"]), "type": "currency"},
        {"key": "line3", "label": "3  Federal income tax withheld", "value": 0.0, "type": "currency"},
        {"key": "line5a", "label": "5a Taxable Social Security wages", "value": money(lines["ssWages"]), "type": "currency"},
        {"key": "line5aTax", "label": "5a Social Security tax (12.4%)", "value": money(lines["ssTax"]), "type": "currency"},
        {"key": "line5c", "label": "5c Taxable Medicare wages", "value": money(lines["medicareWages"]), "type": "currency"},
        {"key": "line5cTax", "label": "5c-5d Medicare tax (2.9%, with any Additional Medicare)",
         "value": money(lines["medicareTax"]), "type": "currency"},
        {"key": "line6", "label": "6  Total taxes", "value": total, "type": "currency"},
        {"key": "line13", "label": "13 Total deposits for the quarter (recorded)",
         "value": money(deposits) if deposits_recorded else NOT_RECORDED, "type": "currency"},
        {"key": "line14", "label": "14 Balance due" if balance >= 0 else "15 Overpayment",
         "value": abs(balance), "type": "currency"},
    ]
    liability = [{"month": m["label"], "liability": money(m["liability"])} for m in months]
    liability.append({"month": "Total (line 16)", "liability": money(sum(m["liability"] for m in months)), "total": True})
    sections = [
        {"key": "lines", "title": f"Form 941 - {quarter_label}", "kind": "rows", "rows": rows,
         "note": "Puerto Rico wages carry no federal income tax withholding (line 3 is nil); Hacienda withholding is "
                 "reported on the 499R-1B."},
        {"key": "liability", "title": "16 Monthly tax liability", "kind": "table",
         "columns": [["month", "Month", "text"], ["liability", "Tax liability", "currency"]], "rows": liability},
    ]
    return {"formSections": sections, "warnings": warnings, "total": total}


def pr_940_sections(rows: list, wage_base: float, charged_futa: float, quarters: list, deposits: float,
                    deposits_recorded: bool, year: int) -> dict:
    """Form 940 (specimen: FUTA 0.6% of the first $7,000 a year per employee, after the 5.4% credit).
    rows: per employee {employeeName, payments}. quarters: [{label, taxable}] FUTA wages paid in each quarter."""
    out_rows = []
    for r in rows:
        payments = money(r["payments"])
        taxable = money(min(payments, wage_base))
        out_rows.append({"employee": r["employeeName"], "payments": payments, "excess": money(payments - taxable),
                         "taxable": taxable})
    totals = {k: money(sum(r[k] for r in out_rows)) for k in ("payments", "excess", "taxable")}
    if out_rows:
        out_rows.append({"employee": "Total", **totals, "total": True})
    tax = money(totals["taxable"] * PR_FUTA_NET_RATE)
    balance = money(tax - deposits)
    warnings = []
    if abs(money(charged_futa) - tax) >= 0.01 and charged_futa:
        warnings.append(warning("INFO", "FUTA_CHARGED_GROSS",
                                f"Payroll charged {money(charged_futa):,.2f} FUTA as an employer cost (the gross rate). "
                                f"Form 940 takes the 5.4% credit for Puerto Rico unemployment paid on time, so FUTA due "
                                f"is {tax:,.2f}. Pay will not change."))
    if tax > 500 and not deposits_recorded:
        warnings.append(warning("WARNING", "DEPOSIT_NOT_RECORDED",
                                f"FUTA for {year} is over $500 but no IRS deposit for Form 940 is recorded. Record it "
                                f"under {PR_RECORDS_FIX} -> IRS deposit (Form 941 / 940)."))
    lines = [
        {"key": "line3", "label": "3  Total payments to employees", "value": totals["payments"], "type": "currency"},
        {"key": "line5", "label": f"5  Payments over ${wage_base:,.0f} per employee", "value": totals["excess"],
         "type": "currency"},
        {"key": "line7", "label": "7  Taxable FUTA wages", "value": totals["taxable"], "type": "currency"},
        {"key": "line8", "label": "8  FUTA tax before adjustments (0.6%)", "value": tax, "type": "currency"},
        {"key": "line13", "label": "13 FUTA tax deposited for the year (recorded)",
         "value": money(deposits) if deposits_recorded else NOT_RECORDED, "type": "currency"},
        {"key": "line14", "label": "14 Balance due" if balance >= 0 else "15 Overpayment", "value": abs(balance),
         "type": "currency"},
    ]
    liability = [{"quarter": q["label"], "liability": money(q["taxable"] * PR_FUTA_NET_RATE)} for q in quarters]
    liability.append({"quarter": "Total (line 17)", "liability": money(sum(q["liability"] for q in liability)),
                      "total": True})
    sections = [
        {"key": "lines", "title": f"Form 940 - {year}", "kind": "rows", "rows": lines},
        {"key": "employees", "title": "FUTA wages by employee", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["payments", "Payments", "currency"],
                     ["excess", f"Over ${wage_base:,.0f}", "currency"], ["taxable", "Taxable FUTA wages", "currency"]],
         "rows": out_rows},
        {"key": "liability", "title": "16 FUTA liability by quarter", "kind": "table",
         "columns": [["quarter", "Quarter", "text"], ["liability", "FUTA liability", "currency"]], "rows": liability},
    ]
    return {"formSections": sections, "warnings": warnings, "tax": tax}


def pr_w2pr_sections(employee_name: str, ssn, boxes: dict, year: int) -> dict:
    """499R-2 / W-2PR (specimen: per employee, wages, Hacienda tax, Social Security and Medicare, SINOT)."""
    rows = [
        {"key": "employee", "label": "Employee", "value": employee_name},
        {"key": "ssn", "label": "Social Security number", "value": mask_id(ssn)},
        {"key": "wages", "label": "Wages paid", "value": money(boxes["box_wages"]), "type": "currency"},
        {"key": "prTax", "label": "Puerto Rico income tax withheld", "value": money(boxes["box_pr_tax_withheld"]),
         "type": "currency"},
        {"key": "ssWages", "label": "Social Security wages", "value": money(boxes["box_ss_wages"]), "type": "currency"},
        {"key": "ssTax", "label": "Social Security tax withheld", "value": money(boxes["box_ss_tax"]), "type": "currency"},
        {"key": "medicareWages", "label": "Medicare wages", "value": money(boxes["box_medicare_wages"]),
         "type": "currency"},
        {"key": "medicareTax", "label": "Medicare tax withheld", "value": money(boxes["box_medicare_tax"]),
         "type": "currency"},
        {"key": "sinot", "label": "SINOT (disability insurance) withheld", "value": money(boxes["box_sinot"]),
         "type": "currency"},
    ]
    warnings = [] if ssn else [warning("WARNING", "SSN_MISSING",
                                       f"No Social Security number is recorded for {employee_name}. Hacienda and the "
                                       f"SSA match the W-2PR by SSN. Add it under {EMPLOYEE_FIX}.")]
    if not boxes["box_wages"]:
        warnings.append(warning("INFO", "NO_PR_PAY", f"No finalized Puerto Rico pay for {employee_name} in {year}."))
    sections = [{"key": "boxes", "title": f"499R-2 / W-2PR - {year}", "kind": "rows", "rows": rows,
                 "note": "Year totals from finalized Puerto Rico payslips paid in the calendar year."}]
    return {"formSections": sections, "warnings": warnings}


def pr_499r3_sections(quarters: list, w2pr_total, deposits: float, deposits_recorded: bool, year: int) -> dict:
    """499R-3 (specimen: annual reconciliation): Q1-Q4 tax withheld against the 499R-1B returns, the W-2PR total and
    the deposits recorded. quarters: the existing generator's rows {quarter, wages, prTaxWithheld, r1bTaxWithheld, status}."""
    status_text = {"MATCHED": "Matches", "MISMATCH": "Differs - generate 499R-1B again",
                   "R1B_MISSING": "499R-1B not generated", "NO_PAYROLL": "No payroll"}
    rows = [{"quarter": f"Q{q['quarter']}", "wages": money(q["wages"]), "prTax": money(q["prTaxWithheld"]),
             "r1b": money(q["r1bTaxWithheld"]) if q["r1bTaxWithheld"] is not None else NOT_RECORDED,
             "result": status_text.get(q["status"], q["status"])} for q in quarters]
    withheld = money(sum(q["prTaxWithheld"] for q in quarters))
    rows.append({"quarter": "Year", "wages": money(sum(q["wages"] for q in quarters)), "prTax": withheld, "r1b": "",
                 "result": "", "total": True})
    warnings = []
    missing = [f"Q{q['quarter']}" for q in quarters if q["status"] == "R1B_MISSING"]
    if missing:
        warnings.append(warning("WARNING", "R1B_NOT_GENERATED",
                                f"No 499R-1B is generated for {', '.join(missing)} {year}. Generate it under "
                                "Payroll -> Reports -> Puerto Rico -> 499R-1B."))
    differs = [f"Q{q['quarter']}" for q in quarters if q["status"] == "MISMATCH"]
    if differs:
        warnings.append(warning("WARNING", "R1B_DIFFERS",
                                f"The 499R-1B for {', '.join(differs)} no longer matches finalized payroll. Generate it again."))
    if w2pr_total is not None and abs(money(w2pr_total) - withheld) >= 0.01:
        warnings.append(warning("WARNING", "W2PR_DIFFERS",
                                f"W-2PR statements show {money(w2pr_total):,.2f} withheld; the quarters show "
                                f"{withheld:,.2f}. Generate the W-2PR statements again."))
    if not deposits_recorded and withheld:
        warnings.append(warning("WARNING", "DEPOSIT_NOT_RECORDED",
                                f"No Hacienda deposit is recorded for {year}. Record them under {PR_RECORDS_FIX} -> "
                                "Hacienda deposit."))
    elif abs(withheld - deposits) >= 0.01 and withheld:
        warnings.append(warning("WARNING", "DEPOSITS_DIFFER",
                                f"Tax withheld in {year} is {withheld:,.2f}; Hacienda deposits recorded total "
                                f"{deposits:,.2f}."))
    summary = [
        {"key": "withheld", "label": "Tax withheld (Q1-Q4)", "value": withheld, "type": "currency"},
        {"key": "w2pr", "label": "Tax on W-2PR statements", "value": money(w2pr_total) if w2pr_total is not None
         else NOT_RECORDED, "type": "currency"},
        {"key": "deposited", "label": "Deposited with Hacienda (recorded)",
         "value": money(deposits) if deposits_recorded else NOT_RECORDED, "type": "currency"},
        {"key": "balance", "label": "Balance (withheld - deposited)",
         "value": money(withheld - deposits) if deposits_recorded or not withheld else NOT_RECORDED, "type": "currency"},
    ]
    sections = [
        {"key": "quarters", "title": f"499R-3 annual reconciliation - {year}", "kind": "table",
         "columns": [["quarter", "Quarter", "text"], ["wages", "Wages", "currency"], ["prTax", "Tax withheld", "currency"],
                     ["r1b", "499R-1B", "currency"], ["result", "Result", "text"]], "rows": rows},
        {"key": "summary", "title": "Withheld, reported and deposited", "kind": "rows", "rows": summary},
    ]
    return {"formSections": sections, "warnings": warnings}


# ── Trinidad and Tobago (Caribbean reports 2 P3, 2026-12-28) ───────────────────────────────────────────────────────
# Rows passed in per employee: {employeeId, employeeName, birFileNumber, nibttNumber, salaryWages, contributionPay,
# payeTaxDeducted, healthSurcharge, nisEmployee, nisEmployer} (service._tt_employee_rows).
TT_RECORDS_FIX = "Payroll -> Reports -> Trinidad and Tobago -> Statutory records"
TT_NIS_RELIEF = 0.70   # 70% of the employee's NIS comes off chargeable income (specimen); payroll does not apply it.


def tt_missing_employer_ids(bir, nibtt=None, need_nibtt=False) -> list:
    out = []
    if not bir:
        out.append(warning("WARNING", "BIR_NUMBER_MISSING",
                           f"Your BIR file number isn't set. The BIR needs it on every return. Add it under "
                           f"{EMPLOYER_FIX} -> BIR File Number."))
    if need_nibtt and not nibtt:
        out.append(warning("WARNING", "NIBTT_EMPLOYER_MISSING",
                           f"Your NIBTT employer number isn't set. Add it under {EMPLOYER_FIX} -> NIBTT Employer Number."))
    return out


def tt_relief(nis_employee) -> float:
    return money(float(nis_employee or 0) * TT_NIS_RELIEF)


def tt_relief_warning(rows: list) -> list:
    if not any(r.get("nisEmployee") for r in rows):
        return []
    return [warning("INFO", "NIS_RELIEF_NOT_APPLIED",
                    "PAYE is worked out by payroll without the 70% NIS relief: 70% of the employee's NIS comes off "
                    "chargeable income. The relief column shows the amount; the employee can claim it from the BIR on "
                    "assessment. Pay is not changed.")]


def _tt_rows(rows: list, id_key: str, id_label: str) -> tuple:
    out = []
    for r in rows:
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "id": mask_id(r.get(id_key)),
                    "emoluments": money(r["salaryWages"]), "paye": money(r["payeTaxDeducted"]),
                    "hs": money(r["healthSurcharge"]), "nis": money(r["nisEmployee"]),
                    "relief": tt_relief(r["nisEmployee"])})
    totals = {k: money(sum(r[k] for r in out)) for k in ("emoluments", "paye", "hs", "nis", "relief")}
    if out:
        out.append({"employee": "Total", "id": "", **totals, "total": True})
    columns = [["employee", "Employee", "text"], ["id", id_label, "text"], ["emoluments", "Emoluments", "currency"],
               ["paye", "PAYE", "currency"], ["hs", "Health Surcharge", "currency"], ["nis", "NIS (employee)", "currency"],
               ["relief", "70% NIS relief (not applied)", "currency"]]
    return out, totals, columns


def _tt_missing(rows: list, key: str, code: str, label: str, why: str) -> list:
    missing = [r for r in rows if not r.get(key)]
    if not missing:
        return []
    return [warning("WARNING", code, f"No {label} is recorded for {names(missing)}. {why} Add it under {EMPLOYEE_FIX}.", who=missing)]


def tt_monthly_return_sections(rows: list, payments: list, period_label: str) -> dict:
    """Monthly PAYE and Health Surcharge return (specimen): per employee emoluments, PAYE, Health Surcharge and NIS,
    with the payment to the BIR recorded for the month."""
    out, totals, columns = _tt_rows(rows, "birFileNumber", "BIR file no.")
    due = money(totals["paye"] + totals["hs"])
    warnings = _tt_missing(rows, "birFileNumber", "BIR_FILE_MISSING", "BIR file number",
                           "The BIR matches PAYE to the employee by it.") + tt_relief_warning(rows)
    if not rows:
        warnings.append(warning("INFO", "NO_TT_PAY", f"No finalized Trinidad and Tobago pay in {period_label}: the return is nil."))
    paid, balance, result, pay_warnings = payment_check("Monthly return", due, payments, "the BIR", TT_RECORDS_FIX,
                                                        period_label)
    warnings += pay_warnings
    summary = [
        {"key": "employees", "label": "Employees paid", "value": len(rows)},
        {"key": "paye", "label": "PAYE deducted", "value": totals["paye"], "type": "currency"},
        {"key": "hs", "label": "Health Surcharge deducted", "value": totals["hs"], "type": "currency"},
        {"key": "due", "label": "Due to the BIR (PAYE + Health Surcharge)", "value": due, "type": "currency"},
        {"key": "paid", "label": "Paid to the BIR (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "Monthly PAYE and Health Surcharge return", "kind": "table", "columns": columns,
         "rows": out, "note": "From finalized Trinidad and Tobago payslips paid in the month."},
        {"key": "summary", "title": "Paid to the BIR", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "BIR payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {TT_RECORDS_FIX} -> BIR payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def tt_td4_summary_sections(rows: list, remitted: float, remitted_recorded: bool, year: int, closed: bool) -> dict:
    """TD4 Summary / PAYE annual return (specimen): each employee's TD4 figures for the year, the totals, and what was
    remitted to the BIR (the year's BIR payments recorded)."""
    out, totals, columns = _tt_rows(rows, "birFileNumber", "BIR file no.")
    withheld = money(totals["paye"] + totals["hs"])
    warnings = _tt_missing(rows, "birFileNumber", "BIR_FILE_MISSING", "BIR file number",
                           "Every TD4 needs it.") + tt_relief_warning(rows)
    if not closed:
        warnings.append(warning("INFO", "YEAR_NOT_CLOSED",
                                f"{year} isn't finished yet: the summary shows the year so far. Generate it again after "
                                "December's payroll is finalized."))
    if not remitted_recorded and withheld:
        warnings.append(warning("WARNING", "PAYMENT_NOT_RECORDED",
                                f"No BIR payment is recorded for {year}. Record each month's payment under "
                                f"{TT_RECORDS_FIX} -> BIR payment."))
    elif abs(withheld - remitted) >= 0.01 and withheld:
        warnings.append(warning("WARNING", "REMITTED_DIFFERS",
                                f"PAYE and Health Surcharge withheld in {year} total {withheld:,.2f}; BIR payments "
                                f"recorded total {money(remitted):,.2f}."))
    summary = [
        {"key": "employees", "label": "TD4 certificates (employees)", "value": len(rows)},
        {"key": "emoluments", "label": "Total emoluments", "value": totals["emoluments"], "type": "currency"},
        {"key": "withheld", "label": "PAYE and Health Surcharge withheld", "value": withheld, "type": "currency"},
        {"key": "remitted", "label": "Remitted to the BIR (recorded)",
         "value": money(remitted) if remitted_recorded else NOT_RECORDED, "type": "currency"},
        {"key": "difference", "label": "Difference (withheld - remitted)",
         "value": money(withheld - remitted) if remitted_recorded or not withheld else NOT_RECORDED, "type": "currency"},
    ]
    sections = [
        {"key": "employees", "title": f"TD4 Summary - {year}", "kind": "table", "columns": columns, "rows": out,
         "note": "Each row is the employee's TD4 figures from finalized Trinidad and Tobago payslips paid in the year."},
        {"key": "summary", "title": "Withheld and remitted", "kind": "rows", "rows": summary},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


def tt_td4_sections(employee: dict, totals: dict, year: int) -> dict:
    """TD4 certificate (specimen): one employee's emoluments, PAYE, Health Surcharge and NIS for the year."""
    rows = [
        {"key": "employee", "label": "Employee", "value": employee["name"]},
        {"key": "bir", "label": "BIR file number", "value": mask_id(employee.get("bir"))},
        {"key": "nis", "label": "NIS number", "value": mask_id(employee.get("nis"))},
        {"key": "emoluments", "label": "Emoluments", "value": money(totals["emoluments"]), "type": "currency"},
        {"key": "paye", "label": "PAYE deducted", "value": money(totals["paye"]), "type": "currency"},
        {"key": "hs", "label": "Health Surcharge deducted", "value": money(totals["hs"]), "type": "currency"},
        {"key": "nisEmployee", "label": "NIS deducted (employee)", "value": money(totals["nis"]), "type": "currency"},
        {"key": "relief", "label": "70% NIS relief (not applied by payroll)", "value": tt_relief(totals["nis"]),
         "type": "currency"},
    ]
    warnings = []
    if not employee.get("bir"):
        warnings.append(warning("WARNING", "BIR_FILE_MISSING",
                                f"No BIR file number is recorded for {employee['name']}. Add it under {EMPLOYEE_FIX}."))
    if not totals["emoluments"]:
        warnings.append(warning("INFO", "NO_TT_PAY", f"No finalized Trinidad and Tobago pay for {employee['name']} in {year}."))
    warnings += tt_relief_warning([{"nisEmployee": totals["nis"]}])
    sections = [{"key": "td4", "title": f"TD4 certificate - {year}", "kind": "rows", "rows": rows,
                 "note": "Year totals from finalized Trinidad and Tobago payslips paid in the calendar year."}]
    return {"formSections": sections, "warnings": warnings}


def tt_nib_schedule_sections(rows: list, weeks: dict, payments: list, period_label: str) -> dict:
    """NIB contribution schedule (specimen): per employee the NIS number, insurable earnings, weeks contributed and the
    employee and employer NIS, with the payment to the NIBTT recorded. weeks: employeeId -> weeks paid in the month."""
    out = []
    for r in rows:
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "nis": mask_id(r.get("nibttNumber")),
                    "earnings": money(r["contributionPay"]), "weeks": weeks.get(r["employeeId"], 0),
                    "employeeShare": money(r["nisEmployee"]), "employerShare": money(r["nisEmployer"]),
                    "totalNis": money(r["nisEmployee"] + r["nisEmployer"])})
    totals = {k: money(sum(r[k] for r in out)) for k in ("earnings", "employeeShare", "employerShare", "totalNis")}
    if out:
        out.append({"employee": "Total", "nis": "", "weeks": "", **totals, "total": True})
    warnings = _tt_missing(rows, "nibttNumber", "NIS_NUMBER_MISSING", "NIS number",
                           "The NIBTT credits contributions by it.")
    paid, balance, result, pay_warnings = payment_check("NIB schedule", totals["totalNis"], payments, "the NIBTT",
                                                        TT_RECORDS_FIX, period_label)
    warnings += pay_warnings
    summary = [
        {"key": "due", "label": "NIS due (employee + employer)", "value": totals["totalNis"], "type": "currency"},
        {"key": "paid", "label": "Paid to the NIBTT (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "NIB contribution schedule", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["nis", "NIS no.", "text"], ["earnings", "Insurable earnings", "currency"],
                     ["weeks", "Weeks", "number"], ["employeeShare", "Employee NIS", "currency"],
                     ["employerShare", "Employer NIS", "currency"], ["totalNis", "Total NIS", "currency"]],
         "rows": out, "note": "NIS as payroll worked it out from the NIBTT earnings classes; weeks are the Mondays in "
                              "the month for weekly-paid staff, as NIBTT counts them."},
        {"key": "summary", "title": "Paid to the NIBTT", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "NIBTT payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {TT_RECORDS_FIX} -> NIBTT payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


# ── Jamaica (Caribbean reports 2 P4, 2026-12-28) ───────────────────────────────────────────────────────────────────
# Rows passed in per employee (service._jm_employee_rows plus nis / nht numbers): {employeeId, employeeName, trn,
# nisNumber, nhtNumber, salaryWages, contributionPay, payeTaxDeducted, nisEmployee, nisEmployer, nhtEmployee,
# nhtEmployer, educationTaxEmployee, educationTaxEmployer}.
JM_RECORDS_FIX = "Payroll -> Reports -> Jamaica -> Statutory records"
JM_NIS_ANNUAL_CEILING = 5_000_000.0   # specimen: NIS on the first J$5,000,000 a year; payroll does not cap it.
JM_NIS_RATE = 0.03


def jm_missing_trn(trn) -> list:
    if trn:
        return []
    return [warning("WARNING", "TRN_MISSING",
                    f"Your TRN isn't set. TAJ needs it on every return. Add it under {EMPLOYER_FIX} -> TRN.")]


def _jm_trn_missing(rows: list) -> list:
    missing = [r for r in rows if not r.get("trn")]
    if not missing:
        return []
    return [warning("WARNING", "EMPLOYEE_TRN_MISSING",
                    f"No TRN is recorded for {names(missing)}. TAJ matches every line by TRN. Add it under {EMPLOYEE_FIX}.", who=missing)]


def jm_so1_sections(rows: list, heart: float, payments: list, period_label: str) -> dict:
    """SO1 monthly return (specimen: PAYE, NIS, NHT, Education Tax and HEART each separate)."""
    out = []
    for r in rows:
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "trn": mask_id(r.get("trn")),
                    "gross": money(r["salaryWages"]), "paye": money(r["payeTaxDeducted"]),
                    "nis": money(r["nisEmployee"]), "nht": money(r["nhtEmployee"]),
                    "edTax": money(r["educationTaxEmployee"]), "nisEr": money(r["nisEmployer"]),
                    "nhtEr": money(r["nhtEmployer"]), "edTaxEr": money(r["educationTaxEmployer"])})
    keys = ("gross", "paye", "nis", "nht", "edTax", "nisEr", "nhtEr", "edTaxEr")
    totals = {k: money(sum(r[k] for r in out)) for k in keys}
    if out:
        out.append({"employee": "Total", "trn": "", **totals, "total": True})
    heart = money(heart)
    due = money(sum(totals[k] for k in keys if k != "gross") + heart)
    warnings = _jm_trn_missing(rows)
    if not rows:
        warnings.append(warning("INFO", "NO_JM_PAY", f"No finalized Jamaica pay in {period_label}: the SO1 is nil."))
    paid, balance, result, pay_warnings = payment_check("SO1", due, payments, "TAJ", JM_RECORDS_FIX, period_label)
    warnings += pay_warnings
    by_tax = [
        {"tax": "PAYE (income tax)", "employee": totals["paye"], "employer": 0.0, "amount": totals["paye"]},
        {"tax": "NIS", "employee": totals["nis"], "employer": totals["nisEr"], "amount": money(totals["nis"] + totals["nisEr"])},
        {"tax": "NHT", "employee": totals["nht"], "employer": totals["nhtEr"], "amount": money(totals["nht"] + totals["nhtEr"])},
        {"tax": "Education Tax", "employee": totals["edTax"], "employer": totals["edTaxEr"],
         "amount": money(totals["edTax"] + totals["edTaxEr"])},
        {"tax": "HEART/NSTA Trust (employer)", "employee": 0.0, "employer": heart, "amount": heart},
        {"tax": "Total due to TAJ", "employee": money(totals["paye"] + totals["nis"] + totals["nht"] + totals["edTax"]),
         "employer": money(totals["nisEr"] + totals["nhtEr"] + totals["edTaxEr"] + heart), "amount": due, "total": True},
    ]
    summary = [
        {"key": "due", "label": "Total due to TAJ", "value": due, "type": "currency"},
        {"key": "paid", "label": "Paid to TAJ (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "SO1 employee detail", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["trn", "TRN", "text"], ["gross", "Gross pay", "currency"],
                     ["paye", "PAYE", "currency"], ["nis", "NIS", "currency"], ["nht", "NHT", "currency"],
                     ["edTax", "Education Tax", "currency"], ["nisEr", "NIS (employer)", "currency"],
                     ["nhtEr", "NHT (employer)", "currency"], ["edTaxEr", "Ed. Tax (employer)", "currency"]],
         "rows": out, "note": "From finalized Jamaica payslips paid in the month."},
        {"key": "byTax", "title": "SO1 totals by tax", "kind": "table",
         "columns": [["tax", "Tax / contribution", "text"], ["employee", "Employee", "currency"],
                     ["employer", "Employer", "currency"], ["amount", "Total", "currency"]], "rows": by_tax,
         "note": "HEART is the employer's whole-payroll liability; it is not split by employee."},
        {"key": "summary", "title": "Paid to TAJ", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "SO1 payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {JM_RECORDS_FIX} -> SO1 payment to TAJ."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": {**totals, "heart": heart, "due": due},
            "paid": paid}


def jm_so2_sections(rows: list, heart: float, so1_months: list, year: int, closed: bool) -> dict:
    """SO2 annual return (specimen): year totals per employee, checked against the twelve SO1 returns generated.
    so1_months: [{label, due (finalized payroll), so1 (total on the generated SO1, None when not generated)}]."""
    built = jm_so1_sections(rows, heart, [], f"{year}")
    employees = dict(built["formSections"][0], title=f"SO2 annual employee detail - {year}",
                     note="Year totals from finalized Jamaica payslips paid in the calendar year.")
    by_tax = dict(built["formSections"][1], title="SO2 totals by tax")
    warnings = _jm_trn_missing(rows)
    checks, missing, differs = [], [], []
    for m in so1_months:
        if m["so1"] is None:
            result = "No payroll" if not m["due"] else "SO1 not generated"
            if m["due"]:
                missing.append(m["label"])
        elif abs(money(m["so1"]) - money(m["due"])) < 0.01:
            result = "Matches"
        else:
            result = "Differs - generate the SO1 again"
            differs.append(m["label"])
        checks.append({"month": m["label"], "payroll": money(m["due"]),
                       "so1": money(m["so1"]) if m["so1"] is not None else NOT_RECORDED, "result": result})
    if missing:
        warnings.append(warning("WARNING", "SO1_NOT_GENERATED",
                                f"No SO1 is generated for {', '.join(missing)}. The SO2 must equal the twelve SO1s; "
                                "generate them under Payroll -> Reports -> Jamaica -> SO1."))
    if differs:
        warnings.append(warning("WARNING", "SO1_DIFFERS",
                                f"The SO1 for {', '.join(differs)} no longer matches finalized payroll. Generate it again."))
    if not closed:
        warnings.append(warning("INFO", "YEAR_NOT_CLOSED",
                                f"{year} isn't finished yet: the SO2 shows the year so far."))
    sections = [employees, by_tax, {
        "key": "so1Check", "title": "SO2 equals the twelve SO1 returns", "kind": "table",
        "columns": [["month", "Month", "text"], ["payroll", "Due per payroll", "currency"], ["so1", "SO1 generated", "currency"],
                    ["result", "Result", "text"]], "rows": checks}]
    return {"formSections": sections, "warnings": warnings, "totals": built["totals"]}


def jm_c7_sections(employee: dict, totals: dict, year: int) -> dict:
    """C7 certificate (specimen): one employee's pay, PAYE and contributions for the year."""
    rows = [
        {"key": "employee", "label": "Employee", "value": employee["name"]},
        {"key": "trn", "label": "TRN", "value": mask_id(employee.get("trn"))},
        {"key": "nisNumber", "label": "NIS number", "value": mask_id(employee.get("nis") or employee.get("trn"))},
        {"key": "gross", "label": "Gross emoluments", "value": money(totals["gross"]), "type": "currency"},
        {"key": "paye", "label": "PAYE deducted", "value": money(totals["paye"]), "type": "currency"},
        {"key": "nis", "label": "NIS deducted", "value": money(totals["nis"]), "type": "currency"},
        {"key": "nht", "label": "NHT deducted", "value": money(totals["nht"]), "type": "currency"},
        {"key": "edTax", "label": "Education Tax deducted", "value": money(totals["edTax"]), "type": "currency"},
    ]
    warnings = [] if employee.get("trn") else [warning(
        "WARNING", "EMPLOYEE_TRN_MISSING", f"No TRN is recorded for {employee['name']}. Add it under {EMPLOYEE_FIX}.")]
    if not totals["gross"]:
        warnings.append(warning("INFO", "NO_JM_PAY", f"No finalized Jamaica pay for {employee['name']} in {year}."))
    return {"formSections": [{"key": "c7", "title": f"C7 certificate - {year}", "kind": "rows", "rows": rows,
                              "note": "Year totals from finalized Jamaica payslips paid in the calendar year."}],
            "warnings": warnings}


def jm_nht_sections(rows: list, nht_employer_number, period_label: str) -> dict:
    """NHT contribution report (specimen: employee 2%, employer 3% of gross)."""
    out = [{"employeeId": r.get("employeeId"), "employee": r["employeeName"], "nht": mask_id(r.get("nhtNumber") or r.get("trn")),
            "pay": money(r["contributionPay"]), "employeeShare": money(r["nhtEmployee"]),
            "employerShare": money(r["nhtEmployer"]), "totalNht": money(r["nhtEmployee"] + r["nhtEmployer"])} for r in rows]
    totals = {k: money(sum(r[k] for r in out)) for k in ("pay", "employeeShare", "employerShare", "totalNht")}
    if out:
        out.append({"employee": "Total", "nht": "", **totals, "total": True})
    warnings = []
    if not nht_employer_number:
        warnings.append(warning("INFO", "NHT_EMPLOYER_MISSING",
                                f"Your NHT employer number isn't set; the TRN is used. Add it under {EMPLOYER_FIX} -> "
                                "NHT employer number."))
    if not rows:
        warnings.append(warning("INFO", "NO_JM_PAY", f"No finalized Jamaica pay in {period_label}."))
    return {"formSections": [{
        "key": "employees", "title": f"NHT contributions - {period_label}", "kind": "table",
        "columns": [["employee", "Employee", "text"], ["nht", "NHT no. (or TRN)", "text"], ["pay", "Gross pay", "currency"],
                    ["employeeShare", "Employee 2%", "currency"], ["employerShare", "Employer 3%", "currency"],
                    ["totalNht", "Total NHT", "currency"]],
        "rows": out, "note": "NHT as payroll deducted it; paid with the SO1."}], "warnings": warnings, "totals": totals}


def jm_nis_history_sections(rows: list, year: int) -> dict:
    """NIS contribution history (specimen: 3% employee and 3% employer on insurable pay up to J$5,000,000 a year, weeks
    credited). rows: per employee {employeeName, nisNumber, trn, pay, nisEmployee, nisEmployer, weeks}."""
    out, over = [], []
    for r in rows:
        insurable = money(min(r["pay"], JM_NIS_ANNUAL_CEILING))
        capped = money(insurable * JM_NIS_RATE)
        excess = money(r["nisEmployee"] - capped)
        out.append({"employeeId": r.get("employeeId"), "employee": r["employeeName"],
                    "nis": mask_id(r.get("nisNumber") or r.get("trn")),
                    "pay": money(r["pay"]), "insurable": insurable, "weeks": r["weeks"],
                    "employeeShare": money(r["nisEmployee"]), "employerShare": money(r["nisEmployer"]),
                    "excess": excess if excess > 0.005 else 0.0})
        if excess > 0.005:
            over.append(r)
    totals = {k: money(sum(r[k] for r in out)) for k in ("pay", "insurable", "employeeShare", "employerShare", "excess")}
    if out:
        out.append({"employee": "Total", "nis": "", "weeks": "", **totals, "total": True})
    warnings = []
    if over:
        warnings.append(warning("WARNING", "NIS_OVER_CEILING",
                                f"Payroll deducted NIS on pay above the J${JM_NIS_ANNUAL_CEILING:,.0f} yearly ceiling "
                                f"for {names(over)}; the excess column shows how much. Pay is not changed - refund or "
                                "adjust it as you decide."))
    return {"formSections": [{
        "key": "employees", "title": f"NIS contribution history - {year}", "kind": "table",
        "columns": [["employee", "Employee", "text"], ["nis", "NIS no. (or TRN)", "text"], ["pay", "Gross pay", "currency"],
                    ["insurable", "Insurable (capped)", "currency"], ["weeks", "Weeks credited", "number"],
                    ["employeeShare", "Employee NIS", "currency"], ["employerShare", "Employer NIS", "currency"],
                    ["excess", "Deducted above the ceiling", "currency"]],
        "rows": out, "note": f"Insurable pay is capped at J${JM_NIS_ANNUAL_CEILING:,.0f} a year; a week is credited "
                             "for each Monday in a month the employee paid NIS."}],
        "warnings": warnings, "totals": totals}


def jm_heart_sections(total_pay: float, heart: float, employees: int, period_label: str) -> dict:
    """HEART/NSTA Trust (specimen: employer 3% of the payroll)."""
    rows = [
        {"key": "employees", "label": "Employees paid", "value": employees},
        {"key": "pay", "label": "Total payroll (gross)", "value": money(total_pay), "type": "currency"},
        {"key": "heart", "label": "HEART contribution (employer 3%)", "value": money(heart), "type": "currency"},
    ]
    warnings = [] if employees else [warning("INFO", "NO_JM_PAY", f"No finalized Jamaica pay in {period_label}.")]
    return {"formSections": [{"key": "heart", "title": f"HEART/NSTA Trust - {period_label}", "kind": "rows",
                              "rows": rows, "note": "As payroll worked it out for the whole payroll; paid with the SO1."}],
            "warnings": warnings}


# ── Guyana (Caribbean reports 2 P5, 2026-12-28) ────────────────────────────────────────────────────────────────────
# Rows passed in per employee (service._gy_employee_rows): {employeeId, employeeName, graTin, nisNumber, salaryWages,
# contributionPay, payeTaxDeducted, nisEmployee, nisEmployer}.
GY_RECORDS_FIX = "Payroll -> Reports -> Guyana -> Statutory records"


def gy_missing_employer_ids(tin, nis=None, need_tin=True, need_nis=False) -> list:
    out = []
    if need_tin and not tin:
        out.append(warning("WARNING", "GRA_TIN_MISSING",
                           f"Your GRA TIN isn't set. The GRA needs it on every return. Add it under {EMPLOYER_FIX} -> GRA TIN."))
    if need_nis and not nis:
        out.append(warning("WARNING", "NIS_EMPLOYER_MISSING",
                           f"Your NIS employer number isn't set. Add it under {EMPLOYER_FIX} -> NIS Number."))
    return out


def _gy_missing(rows: list, key: str, code: str, label: str, why: str) -> list:
    missing = [r for r in rows if not r.get(key)]
    if not missing:
        return []
    return [warning("WARNING", code, f"No {label} is recorded for {names(missing)}. {why} Add it under {EMPLOYEE_FIX}.", who=missing)]


def _gy_paye_rows(rows: list, allowance: float, months: int = 1) -> tuple:
    """Per employee gross, the personal allowance (the higher of the fixed allowance or one-third of pay), NIS,
    chargeable income and PAYE as payroll withheld it."""
    out = []
    for r in rows:
        gross = money(r["salaryWages"])
        personal = money(max(allowance * months, gross / 3))
        chargeable = money(max(gross - personal - r["nisEmployee"], 0))
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "tin": mask_id(r.get("graTin")),
                    "gross": gross, "allowance": personal, "nis": money(r["nisEmployee"]), "chargeable": chargeable,
                    "paye": money(r["payeTaxDeducted"])})
    totals = {k: money(sum(r[k] for r in out)) for k in ("gross", "allowance", "nis", "chargeable", "paye")}
    if out:
        out.append({"employee": "Total", "tin": "", **totals, "total": True})
    columns = [["employee", "Employee", "text"], ["tin", "GRA TIN", "text"], ["gross", "Gross pay", "currency"],
               ["allowance", "Personal allowance", "currency"], ["nis", "NIS (employee)", "currency"],
               ["chargeable", "Chargeable income", "currency"], ["paye", "PAYE", "currency"]]
    return out, totals, columns


def gy_form5_sections(rows: list, allowance: float, payments: list, period_label: str) -> dict:
    """GRA Form 5 (specimen: monthly PAYE return): per employee gross, allowance, NIS, chargeable income and PAYE, with
    the payment to the GRA recorded."""
    out, totals, columns = _gy_paye_rows(rows, allowance)
    warnings = _gy_missing(rows, "graTin", "EMPLOYEE_TIN_MISSING", "GRA TIN", "The GRA matches PAYE by it.")
    if not rows:
        warnings.append(warning("INFO", "NO_GY_PAY", f"No finalized Guyana pay in {period_label}: Form 5 is nil."))
    paid, balance, result, pay_warnings = payment_check("Form 5", totals["paye"], payments, "the GRA", GY_RECORDS_FIX,
                                                        period_label)
    warnings += pay_warnings
    summary = [
        {"key": "employees", "label": "Employees paid", "value": len(rows)},
        {"key": "paye", "label": "PAYE deducted", "value": totals["paye"], "type": "currency"},
        {"key": "paid", "label": "Paid to the GRA (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "employees", "title": "Form 5 monthly PAYE return", "kind": "table", "columns": columns, "rows": out,
         "note": f"From finalized Guyana payslips paid in the month. Personal allowance: the higher of "
                 f"G${allowance:,.0f} a month or one-third of pay; chargeable income = gross - allowance - NIS."},
        {"key": "summary", "title": "Paid to the GRA", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "GRA payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {GY_RECORDS_FIX} -> GRA payment (Form 5)."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals, "paid": paid}


def gy_form2_sections(rows: list, allowance: float, months: list, year: int, closed: bool) -> dict:
    """GRA Form 2 (specimen: annual return): each employee's year, checked against the twelve Form 5 returns.
    months: the existing reconciliation rows {month, payslipPaye, form5Paye, status}."""
    out, totals, columns = _gy_paye_rows(rows, allowance, months=12)
    status_text = {"MATCHED": "Matches", "MISMATCH": "Differs - generate Form 5 again", "FORM_5_MISSING": "Form 5 not generated",
                   "NO_PAYROLL": "No payroll"}
    checks = [{"month": date(year, m["month"], 1).strftime("%B %Y"), "payroll": money(m["payslipPaye"]),
               "form5": money(m["form5Paye"]) if m["form5Paye"] is not None else NOT_RECORDED,
               "result": status_text.get(m["status"], m["status"])} for m in months]
    warnings = _gy_missing(rows, "graTin", "EMPLOYEE_TIN_MISSING", "GRA TIN", "Form 2 lists every employee by it.")
    missing = [c["month"] for c, m in zip(checks, months) if m["status"] == "FORM_5_MISSING"]
    differs = [c["month"] for c, m in zip(checks, months) if m["status"] == "MISMATCH"]
    if missing:
        warnings.append(warning("WARNING", "FORM_5_NOT_GENERATED",
                                f"No Form 5 is generated for {', '.join(missing)}. Form 2 must equal the twelve Form 5s."))
    if differs:
        warnings.append(warning("WARNING", "FORM_5_DIFFERS",
                                f"Form 5 for {', '.join(differs)} no longer matches finalized payroll. Generate it again."))
    if not closed:
        warnings.append(warning("INFO", "YEAR_NOT_CLOSED", f"{year} isn't finished yet: Form 2 shows the year so far."))
    sections = [
        {"key": "employees", "title": f"Form 2 annual return - {year}", "kind": "table", "columns": columns, "rows": out,
         "note": "Year totals from finalized Guyana payslips paid in the calendar year (allowance on a yearly basis)."},
        {"key": "form5Check", "title": "Form 2 equals the twelve Form 5 returns", "kind": "table",
         "columns": [["month", "Month", "text"], ["payroll", "PAYE per payroll", "currency"],
                     ["form5", "Form 5 generated", "currency"], ["result", "Result", "text"]], "rows": checks},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


GY_NIS_COLUMNS = [["employee", "Employee", "text"], ["nis", "NIS no.", "text"], ["earnings", "Earnings", "currency"],
                  ["insurable", "Insurable (capped)", "currency"], ["employeeShare", "Employee 5.6%", "currency"],
                  ["employerShare", "Employer 8.4%", "currency"], ["totalNis", "Total NIS", "currency"]]


def _gy_nis_table(entries: list) -> tuple:
    out = [{**e, "nis": mask_id(e.get("nisNumber")), "earnings": money(e["earnings"]), "insurable": money(e["insurable"]),
            "employeeShare": money(e["employeeShare"]), "employerShare": money(e["employerShare"]),
            "totalNis": money(e["employeeShare"] + e["employerShare"])} for e in entries]
    for r in out:
        r.pop("nisNumber", None)
    totals = {k: money(sum(r[k] for r in out)) for k in ("earnings", "insurable", "employeeShare", "employerShare", "totalNis")}
    if out:
        out.append({"employee": "Total", "nis": "", **totals, "total": True})
    return out, totals


def gy_f200f2_sections(entries: list, ceiling: float, period_label: str) -> dict:
    """NIS F200F2 (specimen: monthly schedule for monthly-paid employees, 5.6% / 8.4% on pay up to the monthly ceiling).
    entries: {employee, nisNumber, earnings, insurable, employeeShare, employerShare}."""
    out, totals = _gy_nis_table(entries)
    warnings = _gy_missing([{"employeeName": e["employee"], **e} for e in entries], "nisNumber", "NIS_NUMBER_MISSING",
                           "NIS number", "The NIS credits contributions by it.")
    if not entries:
        warnings.append(warning("INFO", "NO_MONTHLY_PAID", f"No monthly-paid Guyana employees in {period_label}."))
    return {"formSections": [{"key": "employees", "title": f"F200F2 monthly contribution schedule - {period_label}",
                              "kind": "table", "columns": GY_NIS_COLUMNS, "rows": out,
                              "note": f"Monthly-paid employees. Insurable pay is capped at G${ceiling:,.0f} a month; NIS "
                                      "as payroll deducted it."}],
            "warnings": warnings, "totals": totals}


def gy_f200f6_sections(entries: list, ceiling: float, period_label: str) -> dict:
    """NIS F200F6 (specimen: weekly schedule for weekly-paid employees). entries add {week} (the pay date)."""
    out, totals = _gy_nis_table(entries)
    if not entries:
        return {"formSections": [{"key": "notRequired", "title": f"F200F6 weekly contribution schedule - {period_label}",
                                  "kind": "text", "text": "Not required this month: no weekly-paid Guyana employees "
                                                          "were paid."}],
                "warnings": [], "totals": totals}
    warnings = _gy_missing([{"employeeName": e["employee"], **e} for e in entries], "nisNumber", "NIS_NUMBER_MISSING",
                           "NIS number", "The NIS credits contributions by it.")
    return {"formSections": [{"key": "weeks", "title": f"F200F6 weekly contribution schedule - {period_label}",
                              "kind": "table", "columns": [["week", "Week paid", "date"]] + GY_NIS_COLUMNS, "rows": out,
                              "note": f"Weekly-paid employees, one line a week. Insurable pay is capped at "
                                      f"G${ceiling:,.0f} a week."}],
            "warnings": warnings, "totals": totals}


def gy_f200f3_sections(monthly: dict, weekly: dict, counts: tuple, payments: list, period_label: str) -> dict:
    """NIS F200F3 (specimen: summary of F200F2 and F200F6), with the NIS payment recorded."""
    due = money(monthly["totalNis"] + weekly["totalNis"])
    rows = [
        {"schedule": "F200F2 monthly-paid", "employees": counts[0], "insurable": monthly["insurable"],
         "employeeShare": monthly["employeeShare"], "employerShare": monthly["employerShare"], "totalNis": monthly["totalNis"]},
        {"schedule": "F200F6 weekly-paid", "employees": counts[1], "insurable": weekly["insurable"],
         "employeeShare": weekly["employeeShare"], "employerShare": weekly["employerShare"], "totalNis": weekly["totalNis"]},
    ]
    rows.append({"schedule": "Total", "employees": counts[0] + counts[1],
                 **{k: money(rows[0][k] + rows[1][k]) for k in ("insurable", "employeeShare", "employerShare", "totalNis")},
                 "total": True})
    paid, balance, result, warnings = payment_check("F200F3", due, payments, "the NIS", GY_RECORDS_FIX, period_label)
    summary = [
        {"key": "due", "label": "NIS due (employee + employer)", "value": due, "type": "currency"},
        {"key": "paid", "label": "Paid to the NIS (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    sections = [
        {"key": "summary", "title": f"F200F3 contribution summary - {period_label}", "kind": "table",
         "columns": [["schedule", "Schedule", "text"], ["employees", "Employees", "number"],
                     ["insurable", "Insurable pay", "currency"], ["employeeShare", "Employee NIS", "currency"],
                     ["employerShare", "Employer NIS", "currency"], ["totalNis", "Total NIS", "currency"]], "rows": rows},
        {"key": "payment", "title": "Paid to the NIS", "kind": "rows", "rows": summary},
        {"key": "payments", "title": "NIS payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
         "rows": payment_rows(payments), "note": f"Typed in under {GY_RECORDS_FIX} -> NIS payment."},
    ]
    return {"formSections": sections, "warnings": warnings, "paid": paid, "due": due}
