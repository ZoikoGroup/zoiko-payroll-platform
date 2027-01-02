"""UK P45 / P60 / P11D / P32, Canada T4 / T4 Summary / RL-1 / ROE / PD7A, the
Australia, US, Caribbean and South Africa Category A / B reports as form-style PDFs (UK/CA reports Phase 6,
2026-12-18; Australia reports P6, 2026-12-24).

Reads a GeneratedReport's frozen rendered_data only - never recomputes a
figure - so the PDF always matches the preview and the Excel / CSV downloads.
Layout as the India form PDFs: a header band (form, title, year), lettered
sections (identification, the template's fields, the form's boxes / tables),
notes for the preparer, a declaration and an "internal working copy" footer.

NI number / SIN / TFN (decision D3): the employee's full number is printed on this
PDF only; screens, history and Excel / CSV keep the masked value stored in the
report.
"""
from __future__ import annotations

import io
from datetime import date
from xml.sax.saxutils import escape

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException

# report type: (country, form label, title, per employee)
FORMS = {
    "P45": ("UK", "P45", "Details of employee leaving work", True),
    "P60": ("UK", "P60", "End of year certificate", True),
    "UK_P11D": ("UK", "P11D / P11D(b)", "Expenses and benefits, and return of Class 1A NICs", False),
    "UK_P32": ("UK", "P32", "Employer payment record", False),
    "FPS": ("UK", "FPS", "Full Payment Submission (RTI)", False),
    "EPS": ("UK", "EPS", "Employer Payment Summary", False),
    "UK_PAYE_PAYMENT": ("UK", "PAYE / NIC payment", "HMRC liability and payment for the tax month", False),
    "UK_PENSION_AE": ("UK", "Pension", "Auto-enrolment contribution schedule", False),
    "UK_STATUTORY_PAY_RECORDS": ("UK", "Statutory pay", "SMP, SPP, SAP, ShPP, SPBP and SNCP records", False),   # Bug 33
    "T4": ("CA", "T4", "Statement of remuneration paid", True),
    "CA_T4_SUMMARY": ("CA", "T4 Summary", "Summary of remuneration paid", False),
    "RL1": ("CA", "RL-1", "Employment and other income (Relevé 1)", True),
    "ROE": ("CA", "ROE", "Record of employment", True),
    "PD7A": ("CA", "PD7A", "Statement of account for current source deductions", False),
    # Canada specimen pack (2026-12-22).
    "CA_RQ_RETURN": ("CA", "Revenu Québec", "Source deductions and employer contributions return", False),
    "CA_RL1_SUMMARY": ("CA", "RL-1 Summary", "Summary of source deductions and employer contributions (RLZ-1.S)", False),
    "CA_CPP_EI_RECON": ("CA", "CPP / EI", "CPP / QPP, CPP2 and EI / QPIP reconciliation", False),
    "CA_T4A": ("CA", "T4A", "Statement of pension, retirement, annuity, and other income", False),
    "CA_T4A_SUMMARY": ("CA", "T4A Summary", "Summary of pension, retirement, annuity, and other income", False),
    "CA_TD1_COMBINED": ("CA", "TD1", "Personal tax credits returns (federal and provincial)", True),
    # Canada declarations (Bugs 34/35/39/41, 2027-01-01): what is on the employee record, one per employee.
    "CA_TD1": ("CA", "TD1", "Personal tax credits return (federal)", True),
    "CA_TD1_PROVINCIAL": ("CA", "TD1 provincial", "Provincial / territorial personal tax credits return", True),
    "QC_TP1015_3": ("CA", "TP-1015.3-V", "Source deductions return (Québec)", True),
    "CA_TD1X": ("CA", "TD1X", "Statement of commission income and expenses", True),
    "CA_CPT30": ("CA", "CPT30", "Election to stop / revoke CPP contributions", True),
    "CA_ADDITIONAL_TAX": ("CA", "Additional tax", "Request for additional income tax deduction", True),
    # Australia specimen pack, Categories A and B (2026-12-24).
    "STP": ("AU", "STP", "Single Touch Payroll pay event", False),
    "AU_STP_UPDATE": ("AU", "STP update", "Single Touch Payroll update event", False),
    "AU_STP_FINALISATION": ("AU", "STP finalisation", "Single Touch Payroll finalisation", False),
    "AU_BAS": ("AU", "BAS", "PAYG withholding (W1 / W2)", False),
    "AU_PAYROLL_TAX_RETURN": ("AU", "Payroll tax", "State payroll tax return", False),
    "AU_PAYDAY_SUPER": ("AU", "Payday Super", "Super guarantee liability by payday", False),
    "SUPERSTREAM": ("AU", "SuperStream", "Contribution message and fund reconciliation", False),
    "AU_SG_EXCEPTIONS": ("AU", "SG charge", "Super guarantee charge exceptions", False),
    "AU_INCOME_STATEMENT": ("AU", "Income statement", "Payment summary for the financial year", True),
    "AU_TFN_DECLARATION": ("AU", "TFN declaration", "Tax file number declaration record", True),
    # United States specimen pack, Category A (US reports P6, 2026-12-24).
    "941": ("US", "Form 941", "Employer's quarterly federal tax return", False),
    "US_941_SCHEDULE_B": ("US", "Schedule B (Form 941)", "Report of tax liability for semiweekly schedule depositors", False),
    "US_944_943_CHECK": ("US", "Forms 944 / 943", "Annual return applicability", False),
    "940": ("US", "Form 940", "Employer's annual federal unemployment (FUTA) tax return", False),
    "US_STATE_WH_RETURN": ("US", "State withholding", "State income tax withholding return", False),
    "US_STATE_WH_ANNUAL": ("US", "State reconciliation", "Annual state withholding reconciliation", False),
    "US_LOCAL_EIT_RETURN": ("US", "Local EIT / LST", "Pennsylvania local earned income tax and local services tax return", False),
    "US_LOCAL_EIT_ANNUAL": ("US", "Local EIT reconciliation", "Pennsylvania annual local earned income tax reconciliation", False),
    "W2": ("US", "Form W-2", "Wage and tax statement", True),
    "W3": ("US", "Form W-3", "Transmittal of wage and tax statements", False),
    "W2C": ("US", "Form W-2c", "Corrected wage and tax statement", False),
    "W3C": ("US", "Form W-3c", "Transmittal of corrected wage and tax statements", False),
    "W4": ("US", "Form W-4", "Employee's withholding certificate on file", False),
    # Caribbean specimen packs, Categories A and B (2026-12-27).
    "DO_IR4": ("DO", "IR-4", "Monthly salary withholding detail", False),
    "DO_IR3": ("DO", "IR-3", "Monthly salary withholding return", False),
    "IR13": ("DO", "IR-13", "Annual salary withholding declaration", False),
    "DO_IR17": ("DO", "IR-17", "Other withholdings and supplementary payments", False),
    "DO_TSS_SUIR": ("DO", "TSS SUIR", "Social security payroll and novelties", False),
    "DO_TSS_PAYMENT": ("DO", "TSS notification", "TSS notification and payment", False),
    "BB_A47_001": ("BB", "A47:001", "Employee declaration", False),
    "BB_TAMIS_MONTHLY_PAYE": ("BB", "A47:004", "Monthly PAYE remittance", False),
    "BB_ANNUAL_PAYE_RETURN": ("BB", "PAYE annual", "Annual PAYE reconciliation", False),
    "BB_NIS_EARNINGS_SCHEDULE": ("BB", "NIS schedule", "NIS contribution schedule", False),
    "BS_C10": ("BS", "C10", "NIB employer contribution return", False),
    "BS_NIB_ANNUAL_STATEMENT": ("BS", "NIB statement", "Employee annual NIB statement", False),
    "BS_NIB_ARREARS": ("BS", "NIB arrears", "NIB payment and arrears reconciliation", False),
    "BS_WAGE_REGISTER": ("BS", "Wage register", "Payroll wage register and final pay report", False),
    "KY_PENSION_SUBMISSION": ("KY", "Pension schedule", "Pension remittance schedule", False),
    "KY_PENSION_EVENTS": ("KY", "Pension events", "Pension commencements and terminations", False),
    "KY_PENSION_RECON": ("KY", "Pension reconciliation", "Pension required, deducted and remitted", False),
    "KY_HEALTH_REGISTER": ("KY", "Health register", "Health coverage register", False),
    "KY_HEALTH_PREMIUM": ("KY", "Health premium", "Health premium and recovery reconciliation", False),
    # Caribbean reports 2, Categories A and B (2026-12-28).
    "PR_499R1A": ("PR", "499R-1A", "Monthly income tax withholding deposit", False),
    "PR_499R1B": ("PR", "499R-1B", "Quarterly income tax withholding return", False),
    "PR_499R3": ("PR", "499R-3", "Annual reconciliation of income tax withheld", False),
    "PR_941": ("PR", "Form 941", "Employer's quarterly federal tax return", False),
    "PR_940": ("PR", "Form 940", "Employer's annual federal unemployment (FUTA) tax return", False),
    "PR_W2PR": ("PR", "499R-2 / W-2PR", "Withholding statement", True),
    "TT_MONTHLY_RETURN": ("TT", "Monthly return", "Monthly PAYE, Health Surcharge and NIS return", False),
    "TT_PAYE_ANNUAL_RETURN": ("TT", "TD4 Summary", "Annual return of emoluments and deductions", False),
    "TD4": ("TT", "TD4", "Certificate of emoluments paid and tax deducted", True),
    "TT_NIBTT_DATA": ("TT", "NIB schedule", "NIS contribution schedule", False),
    "TT_NIS_REMITTANCE": ("TT", "NIB payment", "NIS remittance and payment", False),
    "JM_S01": ("JM", "SO1", "Monthly remittance of statutory deductions", False),
    "JM_S02": ("JM", "SO2", "Employer's annual return", False),
    "JM_C7": ("JM", "C7", "Annual certificate of pay and deductions", True),
    "JM_NHT": ("JM", "NHT", "NHT contribution report", False),
    "JM_NIS_HISTORY": ("JM", "NIS history", "NIS contribution history", False),
    "JM_HEART": ("JM", "HEART", "HEART/NSTA Trust contribution", False),
    "GY_FORM_5": ("GY", "Form 5", "Monthly PAYE return", False),
    "GY_FORM_2": ("GY", "Form 2", "Annual employer return", False),
    "GY_NIS_SCHEDULE": ("GY", "F200F2", "NIS monthly contribution schedule", False),
    "GY_NIS_F200F6": ("GY", "F200F6", "NIS weekly contribution schedule", False),
    "GY_NIS_F200F3": ("GY", "F200F3", "NIS contribution summary", False),
    # South Africa specimen pack 2026/27, Categories A and B.
    "ZA_EMP201": ("ZA", "EMP201", "Monthly employer declaration (PAYE, UIF, SDL)", False),
    "ZA_EMP501_INTERIM": ("ZA", "EMP501 (interim)", "Employer reconciliation declaration, March - August", False),
    "ZA_EMP501_ANNUAL": ("ZA", "EMP501 (annual)", "Employer reconciliation declaration for the tax year", False),
    "ZA_IRP5": ("ZA", "IRP5 / IT3(a)", "Employee tax certificate", True),
    "ZA_EMP601_701": ("ZA", "EMP601 / EMP701", "Certificate cancellations and declaration changes", False),
    "ZA_UIF_DECLARATION": ("ZA", "UIF declaration", "Monthly UIF contributions declaration (uFiling)", False),
    "ZA_UI19": ("ZA", "UI-19", "Employees who started or left in the month", False),
    # Belgium specimen pack 2026, Categories A and B (2026-12-31).
    "BE_WHT_REGISTER": ("BE", "Withholding register", "Professional withholding tax by employee", False),
    "BE_274": ("BE", "Form 274", "Professional withholding tax return (Finprof)", False),
    "BE_281_10": ("BE", "Form 281.10", "Employee tax certificate (Belcotax)", True),
    "BE_325_10": ("BE", "Form 325.10", "Belcotax summary of 281.10 certificates", False),
    "BE_ONSS_EMPLOYEE": ("BE", "Employee ONSS", "Employee social security contributions", False),
    "BE_ONSS_EMPLOYER": ("BE", "Employer ONSS", "Employer social security contributions", False),
    "BE_DMFA": ("BE", "DmfA", "Quarterly multifunctional declaration (ONSS)", False),
    "BE_ONSS_PAYMENT": ("BE", "ONSS payment", "ONSS liability, provisions and payments", False),
    "BE_HOLIDAY_CONTRIBUTION": ("BE", "Holiday contribution", "Annual holiday contribution, blue-collar workers", False),
    "BE_SPECIAL_CONTRIBUTIONS": ("BE", "Special contributions", "Special social security contributions", False),
    # New Zealand, Ireland, Hong Kong and UAE specimen packs 2026, Categories A and B (2027-01-01).
    "NZ_EMPLOYMENT_INFORMATION": ("NZ", "Employment Information", "Payday filing - employees paid and deductions",
                                  False),
    "NZ_IR348": ("NZ", "IR348", "Employer monthly schedule and employer deductions", False),
    "NZ_IR349": ("NZ", "IR349", "Amended Employment Information", False),
    "NZ_IR346K": ("NZ", "IR346K", "New employee details and KiwiSaver", False),
    "NZ_KIWISAVER_RECON": ("NZ", "KiwiSaver", "KiwiSaver and ESCT reconciliation", False),
    "NZ_ACC_EARNINGS": ("NZ", "ACC earnings", "ACC liable earnings for the tax year", False),
    "IE_PAYROLL_SUBMISSION": ("IE", "PSR", "Payroll submissions for the month", False),
    "IE_REVENUE_STATEMENT_MONTHLY": ("IE", "Monthly statement", "Revenue monthly statement and payment", False),
    "IE_PRSI_SCHEDULE": ("IE", "PRSI", "PRSI reconciliation by class", False),
    "IE_MFF_SCHEDULE": ("IE", "Pension record", "PRSA / pension and MyFutureFund contributions", False),
    "IE_EDS": ("IE", "EDS", "Employment Detail Summary", False),
    "HK_BIR56A": ("HK", "BIR56A", "Employer's Return of Remuneration and Pensions", False),
    "HK_IR56B": ("HK", "IR56B", "Employer's Return of Remuneration and Pensions - employee", True),
    "HK_IR56E": ("HK", "IR56E", "Notification of commencement of employment", True),
    "HK_IR56F": ("HK", "IR56F", "Notification of cessation of employment", True),
    "HK_IR56G": ("HK", "IR56G", "Notification of departure from Hong Kong", True),
    "HK_IR56M": ("HK", "IR56M", "Payments to persons other than employees", False),
    "HK_EMPF_REMITTANCE": ("HK", "MPF remittance", "MPF contributions and payment to the trustee", False),
    "HK_MPF_ENROLMENT": ("HK", "MPF enrolment", "New employees and the 60-day enrolment window", False),
    "HK_MPF_TERMINATION": ("HK", "MPF termination", "Employees who left and the notice to the trustee", False),
    "AE_GPSSA_PENSION": ("AE", "Pension contributions", "GPSSA / ADPF contributions, joiners and leavers", False),
    "AE_HEALTH_REGISTER": ("AE", "Health insurance", "Health insurance register by emirate", False),
}
UK_CA_FORM_TYPES = tuple(FORMS)

FOOTERS = {
    "UK": "Internal working copy - not the HMRC filing or the official form. Generated by Zoiko Payroll.",
    "CA": "Internal working copy - not the CRA / Revenu Québec / Service Canada filing. Generated by Zoiko Payroll.",
    "AU": "Internal working copy - not the ATO, state revenue office or super fund lodgement. Generated by Zoiko Payroll.",
    "US": "Internal working copy - not the IRS, SSA, state or local tax filing. Generated by Zoiko Payroll.",
    "DO": "Internal working copy - not the DGII or TSS filing. Generated by Zoiko Payroll.",
    "BB": "Internal working copy - not the BRA (TAMIS) or NISSS filing. Generated by Zoiko Payroll.",
    "BS": "Internal working copy - not the National Insurance Board filing. Generated by Zoiko Payroll.",
    "KY": "Internal working copy - not the pension provider or health insurer filing. Generated by Zoiko Payroll.",
    "PR": "Internal working copy - not the Hacienda (SURI), IRS or SSA filing. Generated by Zoiko Payroll.",
    "BE": "Internal working copy - not the SPF Finances (Finprof, Belcotax) or ONSS (DmfA) filing. Generated by Zoiko "
          "Payroll.",
    "TT": "Internal working copy - not the BIR or NIBTT filing. Generated by Zoiko Payroll.",
    "JM": "Internal working copy - not the TAJ, NIS, NHT or HEART/NSTA filing. Generated by Zoiko Payroll.",
    "GY": "Internal working copy - not the GRA or NIS filing. Generated by Zoiko Payroll.",
    "ZA": "Internal working copy - not the SARS (e@syFile / eFiling) or uFiling submission. Generated by Zoiko Payroll.",
    "NZ": "Internal working copy - not the Inland Revenue (myIR / payday filing) submission. Generated by Zoiko Payroll.",
    "IE": "Internal working copy - not the Revenue (ROS) submission. Generated by Zoiko Payroll.",
    "HK": "Internal working copy - not the IRD or eMPF filing. Generated by Zoiko Payroll.",
    "AE": "Internal working copy - not the GPSSA / ADPF or health authority filing. Generated by Zoiko Payroll.",
}
_SYMBOLS = {"UK": "£", "DO": "RD$", "BB": "BBD$", "BS": "B$", "KY": "CI$", "TT": "TT$", "JM": "J$", "GY": "G$", "ZA": "R", "BE": "€",
            "NZ": "NZ$", "IE": "€", "HK": "HK$", "AE": "AED "}
# AU, CA, US and PR: $
# Detail / column keys that hold the employee's masked number -> the compliance field(s) with the full one (the
# first one recorded wins: a blank DO NSS shows the cedula, a blank KY pension member number the old NIB field).
_ID_KEYS = {"UK": {"nino": "nino"}, "CA": {"sin": "sin"}, "AU": {"tfn": "tfn"}, "US": {"ssn": "ssn"},
            "DO": {"cedula": "cedula", "nss": ("nss", "cedula")}, "BB": {"tin": "tamis_tin", "nis": "nis_number"},
            "BS": {"nib": "nib_number"}, "KY": {"member": ("pension_member_number", "nib_member_number")},
            "PR": {"ssn": "ssn"}, "TT": {"id": "bir_file_number"}, "JM": {"trn": "trn"}, "GY": {"tin": "gra_tin"},
            "ZA": {"taxNumber": ("tax_number", "za_tax_number"), "idNumber": ("national_id", "passport_number")},
            "BE": {},                       # the NISS / BIS lives only in the Belgium identifier vault: masked on the PDF too
            # 2027-01-01: the IRD number (NZ vault) and HKID (HK-022) stay masked on the PDF; the PPSN prints in full.
            "NZ": {}, "IE": {"ppsn": "ppsn"}, "HK": {}, "AE": {}}
# Forms where "nis" is the employee's number, not an amount (on the TT monthly return, JM SO1 and GY Form 5 the "nis"
# column is money, so the country keys above leave it alone).
_FORM_ID_KEYS = {
    "TT_NIBTT_DATA": {"nis": "nibtt_number"},
    "TD4": {"bir": "bir_file_number", "nis": "nibtt_number"},
    "JM_NHT": {"nht": ("nht_number", "trn")},
    "JM_NIS_HISTORY": {"nis": ("nis_number", "trn")},
    "JM_C7": {"trn": "trn", "nisNumber": ("nis_number", "trn")},
    "GY_NIS_SCHEDULE": {"nis": "nis_number"},
    "GY_NIS_F200F6": {"nis": "nis_number"},
}


def money(value, symbol: str) -> str:
    """£1,234.56 / $1,234.56; '-' when not recorded; text (e.g. "Not recorded") as stored."""
    if value is None or value == "":
        return "-"
    if isinstance(value, str):
        return value
    try:
        amount = round(float(value), 2)
    except (TypeError, ValueError):
        return str(value)
    text = f"{symbol}{abs(amount):,.2f}"
    return f"({text})" if amount < 0 else text


def _date(value) -> str:
    if not value:
        return "-"
    text = str(value)[:10]
    try:
        return date.fromisoformat(text).strftime("%d %b %Y")
    except ValueError:
        return str(value)


def _full_ids(db: Session, organization_id: int, employee_ids, field) -> dict:
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee

    ids = sorted({i for i in employee_ids if i})
    if not ids:
        return {}
    rows = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id.in_(ids)).all()
    out = {}
    for e in rows:
        cf = e.compliance_fields or {}
        value = next((str(cf[f]).strip().upper() for f in ((field,) if isinstance(field, str) else field)
                      if str(cf.get(f) or "").strip()), "")
        if value and field == "sin":
            digits = "".join(c for c in value if c.isdigit())
            value = f"{digits[:3]} {digits[3:6]} {digits[6:]}" if len(digits) == 9 else value
        elif value and field == "ssn":
            digits = "".join(c for c in value if c.isdigit())
            value = f"{digits[:3]}-{digits[3:5]}-{digits[5:]}" if len(digits) == 9 else value
        out[e.id] = value or None
    return out


def uk_ca_form_pdf_bytes(db: Session, organization_id: int, report) -> bytes:
    """The form-style PDF of one generated UK / Canada report (any status - a
    Superseded or Void report still downloads, marked as such)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.payroll.caribbean_reports import is_incomplete
    from app.modules.payroll.pdf_fonts import unicode_font

    if report.report_type not in FORMS:
        raise BadRequestException(f"{report.report_type} is not a UK, Canada, Australia, United States or Caribbean "
                                  "form with a form-style PDF.")
    country, form, title, per_employee = FORMS[report.report_type]
    symbol = _SYMBOLS.get(country, "$")
    fmt = lambda v: money(v, symbol)  # noqa: E731
    data = report.rendered_data or {}
    block = (data.get("employees") or [{}])[0] if per_employee else {}
    values = (block.get("values") if per_employee else data.get("employer")) or {}

    id_keys = _FORM_ID_KEYS.get(report.report_type) or _ID_KEYS[country]
    row_employee_ids = [r.get("employeeId") for s in data.get("formSections") or [] for r in s.get("rows") or []
                        if isinstance(r, dict)]
    # A per-employee report kept like an employer one (US W-2c, W-4 record) names its employee on the report row.
    own_employee = block.get("employeeId") or getattr(report, "employee_id", None)
    full_ids = {key: _full_ids(db, organization_id, [own_employee] + row_employee_ids, field)
                for key, field in id_keys.items()}
    own_ids = {key: ids.get(own_employee) for key, ids in full_ids.items()}

    fonts = unicode_font()
    regular, bold = fonts or ("Helvetica", "Helvetica-Bold")
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontName=regular, fontSize=8.5, leading=11)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5)
    cell_bold = ParagraphStyle("cellb", parent=body, fontName=bold)
    head = ParagraphStyle("head", parent=small, fontName=bold, fontSize=7, leading=8.5)
    heading = ParagraphStyle("h", parent=body, fontName=bold, fontSize=10, leading=13, spaceBefore=6, spaceAfter=3,
                             textColor=colors.HexColor("#1e3a8a"))
    navy, grey, light = colors.HexColor("#1e3a8a"), colors.HexColor("#9CA3AF"), colors.HexColor("#F3F4F6")
    # A table wider than 10 columns (the P32's 15) goes on a landscape page in a smaller type, so amounts don't wrap
    # mid-number (Bug 30, 2027-01-01).
    wide = any(len(s.get("columns") or []) > 10 for s in data.get("formSections") or [] if isinstance(s, dict))
    page = landscape(A4) if wide else A4
    tiny = ParagraphStyle("tiny", parent=small, fontSize=6.5, leading=8)
    tiny_head = ParagraphStyle("tinyhead", parent=head, fontSize=6.2, leading=7.5)
    width = page[0] - 28 * mm

    def p(text, style=body):
        return Paragraph(escape("-" if text in (None, "") else str(text)), style)

    story = []
    status_note = "" if report.status == "Generated" else f"  -  {report.status.upper()}"
    year = report.reporting_year or data.get("taxYear") or "-"
    # Caribbean forms (2026-12-30): the band names the form's own period ("October 2026"), and a form with an employee or
    # employer value missing is marked INCOMPLETE, so it is not filed by mistake.
    caribbean = country in ("DO", "BB", "BS", "KY", "PR", "TT", "JM", "GY", "BE",         # Belgium forms (2026-12-31) too
                            "NZ", "IE", "HK", "AE")                                     # and these (2027-01-01)
    # UK / Canada / US / Australia ("Action needed", 2027-01-01): a missing employee or employer value marks them too.
    incomplete = (caribbean or country in ("UK", "CA", "US", "AU")) and is_incomplete(data.get("validation"))
    period = next((d.get("value") for d in data.get("formDetails") or [] if d.get("key") == "period"), None) if caribbean else None
    period_text = str(period) if period else (
        f'{"Tax year" if country == "UK" else "Financial year" if country == "AU" else "Year"} {year}')
    if incomplete:
        status_note += "  -  INCOMPLETE"
    band = Table(
        [[Paragraph(f'<font color="white" size="14"><b>{escape(form)}</b></font>', ParagraphStyle("b1", parent=body, fontName=bold)),
          Paragraph(f'<font color="white"><b>{escape(title)}</b><br/>'
                    f'{escape(period_text)}{escape(status_note)}</font>',
                    ParagraphStyle("b2", parent=body, fontName=regular, fontSize=9.5, leading=12))]],
        colWidths=[48 * mm, width - 48 * mm])   # 48 mm: "P11D / P11D(b)" fits on one line in DejaVu Bold (the Linux font)
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story += [band, Spacer(1, 4 * mm)]

    letters = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                       ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)])

    def section(name, rows, col_widths, header=False, bold_rows=(), note=None, tight=False):
        style = TableStyle(grid.getCommands())
        if tight:
            style.add("LEFTPADDING", (0, 0), (-1, -1), 2)
            style.add("RIGHTPADDING", (0, 0), (-1, -1), 2)
        if header:
            style.add("BACKGROUND", (0, 0), (-1, 0), light)
        for i in bold_rows:
            style.add("BACKGROUND", (0, i), (-1, i), light)
        parts = [Paragraph(f"{next(letters)}. {escape(name)}", heading),
                 Table(rows, colWidths=col_widths, style=style, repeatRows=1 if header else 0)]
        if note:
            parts.append(p(note, small))
        story.append(KeepTogether(parts))

    def kv_section(name, pairs):
        pairs = [(k, v) for k, v in pairs if v not in (None, "")]
        if pairs:
            section(name, [[p(k, cell_bold), p(v)] for k, v in pairs], [62 * mm, width - 62 * mm])

    # Identification: the form's own details (full NI number / SIN on this PDF only).
    details = []
    if per_employee and block.get("employeeName"):
        details.append(("Employee", block.get("employeeName")))
    for d in data.get("formDetails") or []:
        value = d.get("value")
        if own_ids.get(d.get("key")):
            value = own_ids[d.get("key")]
        elif d.get("type") == "currency":
            value = fmt(value)
        details.append((d.get("label") or d.get("key"), value))
    # UK forms (Bugs 29-32, 2027-01-01): the form's own sections already hold every figure the template lists, so the
    # template's sections (Employer Information, Earnings, Tax, Year-to-Date, Run Totals ...) are not printed again; the
    # employer's name and PAYE reference join the identification when the form does not name them.
    # Canada (Bugs 34-41) the same: its forms' own sections replace the template's Employer / Run Totals sections.
    own_sections_only = country in ("UK", "CA") and bool(data.get("formSections"))
    if own_sections_only:
        keys = {d.get("key") for d in data.get("formDetails") or []}
        extra = [(label, values.get(field)) for key, label, field in (
            ("employer", "Employer", "employer_name"), ("payeReference", "Employer PAYE reference", "employer_paye_reference"),
            ("businessNumber", "Business Number (BN)", "employer_bn"))
            if key not in keys and values.get(field)]
        details = details[:1] + extra + details[1:] if per_employee and block.get("employeeName") else extra + details
    kv_section("Identification details", details)

    # Template fields, as Super Admin labelled them.
    for component in [] if own_sections_only else (data.get("templateSnapshot") or {}).get("components") or []:
        pairs = []
        for field in component.get("fields") or []:
            key, value = field.get("fieldKey"), values.get(field.get("fieldKey"))
            if own_ids.get(key):
                value = own_ids[key]
            elif field.get("type") == "currency":
                value = fmt(value) if value is not None else None
            pairs.append((field.get("label") or key, value))
        kv_section(component.get("label") or component.get("componentKey") or "Details", pairs)

    def weight(col, kind):
        if col in ("description", "employee", "item", "section", "particulars"):
            return 2.6
        if col in ("taxMonth", "runs"):
            return 2.1
        return {"box": 0.6, "block": 0.6, "no": 0.5, "employees": 1.2}.get(col, 1.2 if kind != "text" else 1.5)

    for s in data.get("formSections") or []:
        rows = s.get("rows") or []
        if s.get("kind") == "text":
            story.append(Paragraph(f"{next(letters)}. {escape(s.get('title') or s.get('key') or '')}", heading))
            story.append(p(s.get("text") or "", small))
            continue
        if s.get("kind") == "rows":
            kv_section(s.get("title") or s.get("key"),
                       [(r.get("label") or r.get("key"),
                         own_ids[r.get("key")] if own_ids.get(r.get("key"))
                         else fmt(r.get("value")) if r.get("type") == "currency" else r.get("value")) for r in rows])
            continue
        columns = s.get("columns") or []
        if not rows or not columns:
            continue
        many = len(columns) > 10
        table = [[Paragraph(escape(label or ""), tiny_head if many else head) for _c, label, _t in columns]]
        bold_rows = []
        for i, row in enumerate(rows, start=1):
            cells = []
            for col, _label, kind in columns:
                v = row.get(col)
                if col in full_ids and full_ids[col].get(row.get("employeeId")):
                    v = full_ids[col][row.get("employeeId")]
                elif kind == "currency" or (kind == "mixed" and row.get("type") == "currency"):
                    v = fmt(v)
                elif kind == "date":
                    v = _date(v)
                cells.append(p(v, tiny if many else small))
            table.append(cells)
            label = str(row.get("taxMonth") or row.get("item") or row.get("month") or row.get("name")
                        or row.get("component") or row.get("payDate") or row.get("employee") or "")
            if row.get("total") is True or label.lower().startswith("total"):
                bold_rows.append(i)
        weights = [weight(c, t) for c, _l, t in columns]
        section(s.get("title") or s.get("key"), table, [width * w / sum(weights) for w in weights], header=True,
                bold_rows=bold_rows, note=s.get("note"), tight=many)

    if report.report_type == "PD7A" and data.get("totalRemittance") is not None:
        kv_section("Remittance for the period", [
            ("Period", f"{_date((data.get('period') or {}).get('periodStart'))} - "
                       f"{_date((data.get('period') or {}).get('periodEnd'))}"),
            ("Employees paid", data.get("employeeCount")), ("Total remittance owed", fmt(data.get("totalRemittance")))])

    warnings = [v.get("message") for v in data.get("validation") or [] if isinstance(v, dict) and v.get("message")]
    if warnings:
        story.append(Paragraph(f"{next(letters)}. Notes for the preparer (not part of the form)", heading))
        story += [p(f"- {w}", small) for w in warnings]

    employer = values.get("employer_name") or next(
        (d.get("value") for d in data.get("formDetails") or [] if d.get("key") == "employer"), None) or "the employer"
    story.append(Paragraph("Declaration", heading))
    if incomplete:
        story.append(p("INCOMPLETE: values this form needs are missing (see the notes above). Add them and generate the "
                       "form again before signing or sending it.", cell_bold))
    story.append(p(f"Prepared by {employer} from its finalized payroll records and the statutory records entered in "
                   f"Zoiko Payroll. I certify that the information given above is correct and complete."))
    generated_on = report.generated_at.date().isoformat() if getattr(report, "generated_at", None) else date.today().isoformat()
    sign = Table([[p("Signature: ____________________"), p("Name and title: ____________________")],
                  [p(f"Date: {_date(generated_on)}"), Paragraph("", body)]], colWidths=[width / 2, width / 2])
    story += [Spacer(1, 2 * mm), sign]

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(regular, 7)
        canvas.setFillColor(colors.HexColor("#6B7280"))
        canvas.drawString(14 * mm, 9 * mm, FOOTERS[country])
        canvas.drawRightString(page[0] - 14 * mm, 9 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=page, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
                      title=f"{form} {year}".strip()).build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def filename(report) -> str:
    country, form, _title, _per = FORMS[report.report_type]
    safe = form.replace(" / ", "-").replace(" ", "-").replace("(", "").replace(")", "")
    parts = [p for p in (safe, report.reporting_year, report.employee_id) if p]
    return "-".join(str(p) for p in parts) + ".pdf"


__all__ = ["UK_CA_FORM_TYPES", "uk_ca_form_pdf_bytes", "filename", "money", "one_employee_view"]


def one_employee_view(report, entry: dict):
    """The report seen through one employee (see india_form_pdf.one_employee_view)."""
    from app.modules.payroll.india_form_pdf import one_employee_view as _view

    return _view(report, entry)
