"""UK / Canada / Australia / US statutory records (reports Phase 3, 2026-12-18).

Facts the P45 / P60 / P11D / ROE / T4 Summary need that payroll does not
produce, typed in by the payroll operator from the source document:

- UK_PREVIOUS_EMPLOYMENT  pay and tax from a previous job this tax year (P45 part 3)
- UK_P11D_BENEFIT         one benefit in kind, as its cash equivalent (Zoiko does not value benefits)
- CA_ROE_DETAILS          the ROE facts for one interruption of earnings
- CA_REMITTANCE_PAYMENT   a payment made to the CRA for a month's source deductions
- UK_PAYE_PAYMENT         a payment made to HMRC for a tax month's PAYE / NIC (period = tax year, taxMonth in data)
- CA_RQ_REMITTANCE_PAYMENT a payment made to Revenu Québec for a month's source deductions (2026-12-22)
- CA_T4A_PAYMENT          fees / commissions / other income paid to a contractor in a calendar year (T4A, 2026-12-22)
- AU_BAS_PAYMENT          a payment made to the ATO for a BAS period's PAYG withholding (period = 2026-07 for a
                          monthly BAS, 2026-27-Q1 for a quarterly one; Australia reports P2, 2026-12-24)
- AU_SUPER_FUND_RESPONSE  what a super fund replied about one employee's payday contribution: received (date,
                          amount) or rejected (reason); period = the pay date (Australia reports P3, 2026-12-24)
- US_FEDERAL_DEPOSIT      an EFTPS deposit of Form 941 taxes (income tax + both FICA shares) or Form 940 FUTA tax;
                          period = calendar quarter 2026-Q3 (US reports P1, 2026-12-24)
- US_STATE_WH_DEPOSIT     a state income tax withholding deposit; period = month 2026-07, state in data
- US_LOCAL_TAX_PAYMENT    a local earned income tax / local services tax payment to the tax collector; period =
                          quarter 2026-Q3, PSD code in data

Recorded only: a wrong entry is corrected by a reversal row (reverses_id),
never edited or deleted. Nothing here is read by the tax calculation, and a
missing record never blocks payroll - the report shows "Not recorded".
"""
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.orm import Session

from app.core.authz.scopes import organization_scoped
from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.payroll.models import PayrollEmployee, PayrollStatutoryRecord

UK_TAX_YEAR = re.compile(r"(\d{4})-(\d{2})")

# ROE Block 16 reason codes (Service Canada).
ROE_REASON_CODES = {
    "A": "Shortage of work / end of contract or season", "B": "Strike or lockout", "C": "Return to school",
    "D": "Illness or injury", "E": "Quit", "F": "Maternity", "G": "Retirement", "H": "Work-sharing",
    "J": "Apprentice training", "K": "Other", "M": "Dismissal or suspension", "N": "Leave of absence",
    "P": "Parental", "Z": "Compassionate care / family caregiver",
}

# P11D sections A-N (HMRC).
P11D_SECTIONS = {
    "A": "Assets transferred", "B": "Payments made on behalf of employee", "C": "Vouchers and credit cards",
    "D": "Living accommodation", "E": "Mileage allowance payments", "F": "Cars and car fuel", "G": "Vans",
    "H": "Loans", "I": "Private medical treatment or insurance", "J": "Qualifying relocation expenses",
    "K": "Services supplied", "L": "Assets placed at employee's disposal", "M": "Other items",
    "N": "Expenses payable by the employer",
}

RECORD_TYPES = {
    # type: (country, needs an employee, period key description)
    "UK_PREVIOUS_EMPLOYMENT": ("UK", True, "UK tax year, e.g. 2026-27"),
    "UK_P11D_BENEFIT": ("UK", True, "UK tax year, e.g. 2026-27"),
    "CA_ROE_DETAILS": ("CA", True, "last day for which paid, e.g. 2026-11-20"),
    "CA_REMITTANCE_PAYMENT": ("CA", False, "remittance month, e.g. 2026-11"),
    "UK_PAYE_PAYMENT": ("UK", False, "UK tax year, e.g. 2026-27"),
    "CA_RQ_REMITTANCE_PAYMENT": ("CA", False, "remittance month, e.g. 2026-11"),
    "CA_T4A_PAYMENT": ("CA", False, "calendar year, e.g. 2026"),
    "AU_BAS_PAYMENT": ("AU", False, "BAS period, e.g. 2026-27-Q1 (quarterly) or 2026-07 (monthly)"),
    "AU_SUPER_FUND_RESPONSE": ("AU", True, "pay date of the contribution, e.g. 2026-07-31"),
    "US_FEDERAL_DEPOSIT": ("US", False, "calendar quarter, e.g. 2026-Q3"),
    "US_STATE_WH_DEPOSIT": ("US", False, "month withheld, e.g. 2026-07"),
    "US_LOCAL_TAX_PAYMENT": ("US", False, "calendar quarter, e.g. 2026-Q3"),
    # Caribbean reports P1 (2026-12-27): payments the reports match against, and the items they list.
    "DO_DGII_PAYMENT": ("DO", False, "month withheld, e.g. 2026-11"),
    "DO_TSS_PAYMENT_RECORD": ("DO", False, "contribution month, e.g. 2026-11"),
    "DO_IR17_ITEM": ("DO", True, "month paid, e.g. 2026-11"),
    "BB_PAYE_PAYMENT": ("BB", False, "month withheld, e.g. 2026-11"),
    "BB_NIS_PAYMENT": ("BB", False, "contribution month, e.g. 2026-11"),
    "BS_NIB_PAYMENT": ("BS", False, "contribution month, e.g. 2026-11"),
    "BS_NIB_ARREARS_ITEM": ("BS", True, "month the arrears belong to, e.g. 2026-10"),
    "KY_PENSION_REMITTANCE": ("KY", False, "contribution month, e.g. 2026-11"),
    "KY_HEALTH_PREMIUM_PAYMENT": ("KY", False, "premium month, e.g. 2026-11"),
    # Caribbean reports 2 P1 (2026-12-28): Puerto Rico, Trinidad and Tobago, Jamaica and Guyana payments.
    "PR_HACIENDA_DEPOSIT": ("PR", False, "month withheld, e.g. 2026-11"),
    "PR_IRS_DEPOSIT": ("PR", False, "month the deposit is for, e.g. 2026-11"),
    "TT_BIR_PAYMENT": ("TT", False, "month withheld, e.g. 2026-11"),
    "TT_NIB_PAYMENT": ("TT", False, "contribution month, e.g. 2026-11"),
    "JM_SO1_PAYMENT": ("JM", False, "month withheld, e.g. 2026-11"),
    "GY_GRA_PAYMENT": ("GY", False, "month withheld, e.g. 2026-11"),
    "GY_NIS_PAYMENT": ("GY", False, "contribution month, e.g. 2026-11"),
    # NZ / IE / HK / AE forms P1 (2027-01-01): Revenue, MPF and GPSSA payments, and Hong Kong IR56M payees.
    "IE_REVENUE_PAYMENT": ("IE", False, "month of the liability, e.g. 2026-11"),
    "HK_MPF_PAYMENT": ("HK", False, "contribution month, e.g. 2026-11"),
    "HK_IR56M_PAYEE": ("HK", False, "year of assessment, e.g. 2026-27"),
    "AE_GPSSA_PAYMENT": ("AE", False, "contribution month, e.g. 2026-11"),
}
# Hong Kong IR56M: what the payment to a person who is not an employee was for.
HK_IR56M_NATURES = {"COMMISSION": "Commission", "FEES": "Fees for services", "ROYALTY": "Royalties",
                    "OTHER": "Other payment"}
# Records typed per calendar month (period key 2026-11).
MONTH_RECORD_TYPES = ("DO_DGII_PAYMENT", "DO_TSS_PAYMENT_RECORD", "DO_IR17_ITEM", "BB_PAYE_PAYMENT", "BB_NIS_PAYMENT",
                      "BS_NIB_PAYMENT", "BS_NIB_ARREARS_ITEM", "KY_PENSION_REMITTANCE", "KY_HEALTH_PREMIUM_PAYMENT",
                      "PR_HACIENDA_DEPOSIT", "PR_IRS_DEPOSIT", "TT_BIR_PAYMENT", "TT_NIB_PAYMENT", "JM_SO1_PAYMENT",
                      "GY_GRA_PAYMENT", "GY_NIS_PAYMENT", "IE_REVENUE_PAYMENT", "HK_MPF_PAYMENT", "AE_GPSSA_PAYMENT")
PAYMENT_RECORD_TYPES = ("CA_REMITTANCE_PAYMENT", "UK_PAYE_PAYMENT", "CA_RQ_REMITTANCE_PAYMENT", "AU_BAS_PAYMENT",
                        "US_FEDERAL_DEPOSIT", "US_STATE_WH_DEPOSIT", "US_LOCAL_TAX_PAYMENT",
                        "DO_DGII_PAYMENT", "DO_TSS_PAYMENT_RECORD", "BB_PAYE_PAYMENT", "BB_NIS_PAYMENT",
                        "BS_NIB_PAYMENT", "KY_PENSION_REMITTANCE", "KY_HEALTH_PREMIUM_PAYMENT",
                        "PR_HACIENDA_DEPOSIT", "PR_IRS_DEPOSIT", "TT_BIR_PAYMENT", "TT_NIB_PAYMENT", "JM_SO1_PAYMENT",
                        "GY_GRA_PAYMENT", "GY_NIS_PAYMENT", "IE_REVENUE_PAYMENT", "HK_MPF_PAYMENT", "AE_GPSSA_PAYMENT")
# Who each Caribbean payment is made to (the form's label for "Amount paid to ...").
CARIBBEAN_PAYEES = {"DO_DGII_PAYMENT": "DGII", "DO_TSS_PAYMENT_RECORD": "TSS", "BB_PAYE_PAYMENT": "the BRA",
                    "BB_NIS_PAYMENT": "the NIS", "BS_NIB_PAYMENT": "the NIB",
                    "KY_PENSION_REMITTANCE": "the pension provider", "KY_HEALTH_PREMIUM_PAYMENT": "the health insurer",
                    "PR_HACIENDA_DEPOSIT": "Hacienda", "PR_IRS_DEPOSIT": "the IRS", "TT_BIR_PAYMENT": "the BIR",
                    "TT_NIB_PAYMENT": "the NIBTT", "JM_SO1_PAYMENT": "TAJ", "GY_GRA_PAYMENT": "the GRA",
                    "GY_NIS_PAYMENT": "the NIS", "IE_REVENUE_PAYMENT": "Revenue", "HK_MPF_PAYMENT": "the MPF trustee",
                    "AE_GPSSA_PAYMENT": "GPSSA"}
# Which federal return a Puerto Rico IRS deposit pays.
PR_IRS_DEPOSIT_FORMS = {"941": "Form 941 (Social Security and Medicare)", "940": "Form 940 (FUTA)"}
# US reports P1 (2026-12-24): which return a federal deposit pays, and which local tax a local payment covers.
US_FEDERAL_DEPOSIT_FORMS = {"941": "Form 941 taxes (income tax, Social Security, Medicare)", "940": "Form 940 FUTA tax"}
US_LOCAL_TAX_TYPES = {"EIT": "Earned income tax", "LST": "Local services tax", "BOTH": "Earned income tax and local services tax"}
US_STATES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}
# T4A boxes a contractor payment can carry (CRA T4A): fees for services, self-employed commissions, other income,
# income tax deducted.
T4A_BOXES = {"048": "Fees for services", "020": "Self-employed commissions", "028": "Other income",
             "022": "Income tax deducted"}
CA_PROVINCES = {"AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
                "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut",
                "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Québec", "SK": "Saskatchewan", "YT": "Yukon"}

# What a super fund can reply about a payday contribution (Australia reports P3).
SUPER_FUND_OUTCOMES = {"RECEIVED": "Received by the fund", "REJECTED": "Rejected by the fund"}

# UK tax months (6th to 5th), for the PAYE payment record's tax-month choice.
UK_TAX_MONTHS = {str(m): f"M{m:02d} (6 {a} - 5 {b})" for m, (a, b) in enumerate(zip(
    ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"],
    ["May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr"]), start=1)}


def _amount(data: dict, key: str, label: str, *, required: bool = True, positive: bool = False) -> Optional[float]:
    raw = data.get(key)
    if raw in (None, ""):
        if required:
            raise BadRequestException(f"{label} is required.")
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        raise BadRequestException(f"{label} must be a number.")
    if value < 0 or (positive and value == 0):
        raise BadRequestException(f"{label} must be {'more than' if positive else 'at least'} 0.")
    return float(round(value, 2))


def _text(data: dict, key: str, limit: int = 200) -> Optional[str]:
    value = str(data.get(key) or "").strip()
    if re.search(r"[<>{}]", value):
        raise BadRequestException(f"{key} contains characters that are not allowed.")
    return value[:limit] or None


def _iso_date(value, label: str, *, required: bool = True) -> Optional[str]:
    if value in (None, ""):
        if required:
            raise BadRequestException(f"{label} is required.")
        return None
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    except ValueError:
        raise BadRequestException(f"{label} must be a date (YYYY-MM-DD).")
    return parsed.isoformat()


def _check_period(record_type: str, period_key: str) -> str:
    key = (period_key or "").strip()
    if record_type.startswith("UK_"):
        match = UK_TAX_YEAR.fullmatch(key)
        if not match or (int(match.group(1)) + 1) % 100 != int(match.group(2)):
            raise BadRequestException("The tax year must be written like 2026-27.")
    elif record_type in ("CA_REMITTANCE_PAYMENT", "CA_RQ_REMITTANCE_PAYMENT"):
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            raise BadRequestException("The remittance month must be written like 2026-11.")
    elif record_type == "AU_BAS_PAYMENT":
        quarter = re.fullmatch(r"(\d{4})-(\d{2})-Q[1-4]", key.upper())
        if quarter and (int(quarter.group(1)) + 1) % 100 == int(quarter.group(2)):
            key = key.upper()
        elif not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            raise BadRequestException("The BAS period must be written like 2026-27-Q1 (quarterly) or 2026-07 (monthly).")
    elif record_type in ("US_FEDERAL_DEPOSIT", "US_LOCAL_TAX_PAYMENT"):
        key = key.upper()
        if not re.fullmatch(r"20\d{2}-Q[1-4]", key):
            raise BadRequestException("The quarter must be written like 2026-Q3.")
    elif record_type == "US_STATE_WH_DEPOSIT":
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            raise BadRequestException("The month withheld must be written like 2026-07.")
    elif record_type in MONTH_RECORD_TYPES:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key):
            raise BadRequestException("The month must be written like 2026-11.")
    elif record_type == "CA_T4A_PAYMENT":
        if not re.fullmatch(r"20\d{2}", key):
            raise BadRequestException("The year must be written like 2026.")
    elif record_type == "HK_IR56M_PAYEE":
        match = UK_TAX_YEAR.fullmatch(key)
        if not match or (int(match.group(1)) + 1) % 100 != int(match.group(2)):
            raise BadRequestException("The year of assessment must be written like 2026-27 (1 April 2026 to 31 March "
                                      "2027).")
    else:
        key = _iso_date(key, "The last day for which paid")
    return key


def _clean_data(record_type: str, data: dict) -> dict:
    data = data or {}
    if record_type == "UK_PREVIOUS_EMPLOYMENT":
        return {"pay": _amount(data, "pay", "Pay in previous employment"),
                "tax": _amount(data, "tax", "Tax in previous employment"),
                "employerName": _text(data, "employerName"), "payeReference": _text(data, "payeReference", 20),
                "leavingDate": _iso_date(data.get("leavingDate"), "Leaving date", required=False)}
    if record_type == "UK_P11D_BENEFIT":
        section = str(data.get("section") or "").strip().upper()
        if section not in P11D_SECTIONS:
            raise BadRequestException("The P11D section must be a letter from A to N.")
        return {"section": section, "description": _text(data, "description", 300),
                "cashEquivalent": _amount(data, "cashEquivalent", "Cash equivalent", positive=True)}
    if record_type == "CA_ROE_DETAILS":
        reason = str(data.get("reasonCode") or "").strip().upper()
        if reason not in ROE_REASON_CODES:
            raise BadRequestException("The ROE reason code (Block 16) must be one of "
                                      + ", ".join(ROE_REASON_CODES) + ".")
        recall = str(data.get("recall") or "UNKNOWN").strip().upper()
        if recall not in ("UNKNOWN", "NOT_RETURNING"):
            recall = _iso_date(recall, "Expected date of recall")
        hours = data.get("hoursByPeriod") or []
        if not isinstance(hours, list):
            raise BadRequestException("Hours by pay period must be a list.")
        return {"serialNumber": _text(data, "serialNumber", 20), "reasonCode": reason, "recall": recall,
                "totalInsurableHours": _amount(data, "totalInsurableHours", "Total insurable hours", required=False),
                "hoursByPeriod": [_amount({"h": h}, "h", "Hours in a pay period") for h in hours][:53],
                "vacationPay": _amount(data, "vacationPay", "Vacation pay", required=False),
                "comments": _text(data, "comments", 300)}
    if record_type == "UK_PAYE_PAYMENT":
        month = str(data.get("taxMonth") or "").strip().upper().lstrip("M").lstrip("0")
        if month not in UK_TAX_MONTHS:
            raise BadRequestException("Choose the tax month this payment was for (M01 to M12).")
        return {"taxMonth": int(month), "amount": _amount(data, "amount", "Amount paid to HMRC", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date paid"), "reference": _text(data, "reference", 40)}
    if record_type == "AU_SUPER_FUND_RESPONSE":
        outcome = str(data.get("outcome") or "").strip().upper()
        if outcome not in SUPER_FUND_OUTCOMES:
            raise BadRequestException("Choose what the fund replied: RECEIVED or REJECTED.")
        clean = {"outcome": outcome, "responseDate": _iso_date(data.get("responseDate"), "Date of the fund's reply"),
                 "amount": _amount(data, "amount", "Amount received", required=False),
                 "reference": _text(data, "reference", 60), "reason": _text(data, "reason", 300)}
        if outcome == "REJECTED" and not clean["reason"]:
            raise BadRequestException("Give the reason the fund rejected the contribution.")
        if date.fromisoformat(clean["responseDate"]) > date.today():
            raise BadRequestException("The fund's reply cannot be dated in the future.")
        return clean
    if record_type == "AU_BAS_PAYMENT":
        return {"amount": _amount(data, "amount", "Amount paid to the ATO", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date paid"), "reference": _text(data, "reference", 40)}
    if record_type == "US_FEDERAL_DEPOSIT":
        form = str(data.get("form") or "941").strip()
        if form not in US_FEDERAL_DEPOSIT_FORMS:
            raise BadRequestException("Choose which return the deposit is for: 941 or 940.")
        return {"form": form, "amount": _amount(data, "amount", "Amount deposited", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date deposited"),
                "liabilityDate": _iso_date(data.get("liabilityDate"), "Payday the deposit covers", required=False),
                "reference": _text(data, "reference", 40)}
    if record_type == "US_STATE_WH_DEPOSIT":
        state = str(data.get("state") or "").strip().upper()
        if state not in US_STATES:
            raise BadRequestException("The state must be a 2-letter US state code, e.g. PA.")
        return {"state": state, "amount": _amount(data, "amount", "Amount deposited", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date deposited"), "reference": _text(data, "reference", 40)}
    if record_type == "US_LOCAL_TAX_PAYMENT":
        psd = re.sub(r"\s", "", str(data.get("psdCode") or ""))
        if not re.fullmatch(r"\d{6}", psd):
            raise BadRequestException("The PSD code must be 6 digits, e.g. 461301.")
        tax = str(data.get("taxType") or "BOTH").strip().upper()
        if tax not in US_LOCAL_TAX_TYPES:
            raise BadRequestException("Choose the tax paid: EIT, LST or BOTH.")
        return {"psdCode": psd, "taxType": tax, "amount": _amount(data, "amount", "Amount paid", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date paid"), "reference": _text(data, "reference", 40)}
    if record_type == "HK_IR56M_PAYEE":
        name = _text(data, "payeeName", 120)
        if not name:
            raise BadRequestException("The payee's name is required.")
        nature = str(data.get("nature") or "").strip().upper()
        if nature not in HK_IR56M_NATURES:
            raise BadRequestException("Choose what the payment was for: commission, fees, royalties or other.")
        return {"payeeName": name, "idNumber": _text(data, "idNumber", 30),
                "businessRegistration": _text(data, "businessRegistration", 30),
                "address": _text(data, "address", 300), "nature": nature,
                "periodFrom": _iso_date(data.get("periodFrom"), "Paid from", required=False),
                "periodTo": _iso_date(data.get("periodTo"), "Paid to", required=False),
                "amount": _amount(data, "amount", "Amount paid in the year", positive=True)}
    if record_type == "CA_T4A_PAYMENT":
        province = str(data.get("province") or "").strip().upper() or None
        if province and province not in CA_PROVINCES:
            raise BadRequestException("The province must be a Canada province or territory code, e.g. ON or QC.")
        number = re.sub(r"[\s-]", "", str(data.get("recipientNumber") or ""))
        if number and not re.fullmatch(r"\d{9}([A-Z]{2}\d{4})?", number.upper()):
            raise BadRequestException("The recipient's number must be a 9-digit SIN or a business number "
                                      "(9 digits, optionally followed by a program account like RT0001).")
        name = _text(data, "recipientName", 120)
        if not name:
            raise BadRequestException("The recipient's name is required.")
        clean = {"recipientName": name, "recipientNumber": number.upper() or None,
                 "address": _text(data, "address", 300), "province": province}
        for box, label in T4A_BOXES.items():
            clean[f"box{box}"] = _amount(data, f"box{box}", f"Box {box} ({label})", required=False)
        if not any(clean[f"box{b}"] for b in ("048", "020", "028")):
            raise BadRequestException("Enter at least one amount paid: box 048, 020 or 028.")
        return clean
    if record_type == "DO_IR17_ITEM":
        description = _text(data, "description", 200)
        if not description:
            raise BadRequestException("Describe the payment or benefit, e.g. company vehicle for personal use.")
        value = _amount(data, "value", "Value", positive=True)
        rate = _amount(data, "ratePct", "Rate (%)", positive=True)
        if rate > 100:
            raise BadRequestException("Rate (%) must be 100 or less.")
        tax = _amount(data, "tax", "Tax withheld", required=False)
        return {"description": description, "value": value, "ratePct": rate,
                "tax": tax if tax is not None else float((Decimal(str(value)) * Decimal(str(rate)) / 100)
                                                         .quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))}
    if record_type == "BS_NIB_ARREARS_ITEM":
        paid_with = str(data.get("paidWithMonth") or "").strip() or None
        if paid_with and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", paid_with):
            raise BadRequestException("The month it was paid with must be written like 2026-11.")
        return {"amount": _amount(data, "amount", "Employee share not deducted", positive=True),
                "paidWithMonth": paid_with, "treatment": _text(data, "treatment", 300)}
    if record_type == "KY_PENSION_REMITTANCE":
        return {"amount": _amount(data, "amount", "Amount remitted to the pension provider", positive=True),
                "paidDate": _iso_date(data.get("paidDate"), "Date paid"), "reference": _text(data, "reference", 40),
                "allocatedAmount": _amount(data, "allocatedAmount", "Amount the provider allocated", required=False),
                "acknowledgement": _text(data, "acknowledgement", 60),
                "acknowledgedDate": _iso_date(data.get("acknowledgedDate"), "Date acknowledged", required=False)}
    if record_type in CARIBBEAN_PAYEES:
        clean = {"amount": _amount(data, "amount", f"Amount paid to {CARIBBEAN_PAYEES[record_type]}", positive=True),
                 "paidDate": _iso_date(data.get("paidDate"), "Date paid"), "reference": _text(data, "reference", 40)}
        if record_type == "DO_TSS_PAYMENT_RECORD":
            clean["notificationNumber"] = _text(data, "notificationNumber", 40)
        if record_type == "PR_IRS_DEPOSIT":
            form = str(data.get("form") or "941").strip()
            if form not in PR_IRS_DEPOSIT_FORMS:
                raise BadRequestException("Choose the return this deposit pays: Form 941 or Form 940.")
            clean["form"] = form
        return clean
    return {"amount": _amount(data, "amount", "Amount remitted", positive=True),
            "paidDate": _iso_date(data.get("paidDate"), "Date paid"),
            "confirmationNumber": _text(data, "confirmationNumber", 40)}


def _view(row: PayrollStatutoryRecord, employee_names: dict) -> dict:
    return {"id": row.id, "recordType": row.record_type, "country": row.country, "periodKey": row.period_key,
            "employeeId": row.employee_id, "employeeName": employee_names.get(row.employee_id),
            "data": row.data, "status": row.status, "reversesId": row.reverses_id, "reason": row.reason,
            "createdAt": row.created_at.isoformat() if row.created_at else None}


def active_records(db: Session, organization_id: int, record_type: str, period_key: Optional[str] = None,
                   employee_id: Optional[int] = None) -> list:
    """RECORDED rows with no reversal - what the reports read."""
    query = organization_scoped(db, PayrollStatutoryRecord, organization_id).filter(
        PayrollStatutoryRecord.record_type == record_type)
    if period_key is not None:
        query = query.filter(PayrollStatutoryRecord.period_key == period_key)
    if employee_id is not None:
        query = query.filter(PayrollStatutoryRecord.employee_id == employee_id)
    rows = query.order_by(PayrollStatutoryRecord.created_at, PayrollStatutoryRecord.id).all()
    reversed_ids = {rid for (rid,) in organization_scoped(db, PayrollStatutoryRecord, organization_id)
                    .filter(PayrollStatutoryRecord.record_type == record_type,
                            PayrollStatutoryRecord.reverses_id.isnot(None))
                    .with_entities(PayrollStatutoryRecord.reverses_id).all()}
    return [r for r in rows if r.status == "RECORDED" and r.id not in reversed_ids]


def list_records(db: Session, organization_id: int, record_type: str, period_key: Optional[str] = None,
                 employee_id: Optional[int] = None) -> dict:
    if record_type not in RECORD_TYPES:
        raise BadRequestException(f"Unknown record type {record_type!r}.")
    query = organization_scoped(db, PayrollStatutoryRecord, organization_id).filter(
        PayrollStatutoryRecord.record_type == record_type)
    if period_key:
        query = query.filter(PayrollStatutoryRecord.period_key == period_key.strip())
    if employee_id:
        query = query.filter(PayrollStatutoryRecord.employee_id == employee_id)
    rows = query.order_by(PayrollStatutoryRecord.created_at, PayrollStatutoryRecord.id).all()
    names = dict(organization_scoped(db, PayrollEmployee, organization_id)
                 .filter(PayrollEmployee.id.in_({r.employee_id for r in rows if r.employee_id} or {0}))
                 .with_entities(PayrollEmployee.id, PayrollEmployee.name).all())
    active = {r.id for r in active_records(db, organization_id, record_type, period_key.strip() if period_key else None,
                                           employee_id)}
    return {"recordType": record_type, "active": [_view(r, names) for r in rows if r.id in active],
            "history": [_view(r, names) for r in rows],
            "options": {"roeReasonCodes": ROE_REASON_CODES, "p11dSections": P11D_SECTIONS, "ukTaxMonths": UK_TAX_MONTHS,
                        "t4aBoxes": T4A_BOXES, "caProvinces": CA_PROVINCES, "superFundOutcomes": SUPER_FUND_OUTCOMES,
                        "usFederalDepositForms": US_FEDERAL_DEPOSIT_FORMS, "usLocalTaxTypes": US_LOCAL_TAX_TYPES,
                        "prIrsDepositForms": PR_IRS_DEPOSIT_FORMS, "hkIr56mNatures": HK_IR56M_NATURES,
                        "usStates": US_STATES},
            "notes": ["Recorded from your own documents - Zoiko does not file these. A wrong entry is "
                      "corrected by reversing it; nothing is deleted. Payroll never depends on these records."]}


def record(db: Session, organization_id: int, *, record_type: str, period_key: str, data: dict,
           employee_id: Optional[int] = None, actor_id: Optional[int] = None) -> dict:
    from app.modules.payroll.service import _normalize_country, _resolve_employee_country

    if record_type not in RECORD_TYPES:
        raise BadRequestException(f"Unknown record type {record_type!r}.")
    country, needs_employee, _period_text = RECORD_TYPES[record_type]
    period_key = _check_period(record_type, period_key)
    if needs_employee:
        employee = (organization_scoped(db, PayrollEmployee, organization_id)
                    .filter(PayrollEmployee.id == employee_id).first() if employee_id else None)
        if employee is None:
            raise NotFoundException("Choose the employee this record is for.")
        employee_country = _resolve_employee_country(db, organization_id, getattr(employee, "country_code", None))
        if _normalize_country(employee_country) != country:
            raise BadRequestException(f"{employee.name} is not a {country} employee ({employee_country}).")
    else:
        employee_id = None
    clean = _clean_data(record_type, data)
    if record_type in ("UK_PREVIOUS_EMPLOYMENT", "CA_ROE_DETAILS", "AU_SUPER_FUND_RESPONSE") and active_records(
            db, organization_id, record_type, period_key, employee_id):
        raise BadRequestException("A record already exists for this employee and period. Reverse it first, "
                                  "then record the corrected one.")
    if record_type == "CA_T4A_PAYMENT" and any(
            (r.data.get("recipientNumber") and r.data.get("recipientNumber") == clean["recipientNumber"])
            or (r.data.get("recipientName") or "").lower() == clean["recipientName"].lower()
            for r in active_records(db, organization_id, record_type, period_key)):
        raise BadRequestException("A T4A payment is already recorded for this recipient and year. Reverse it first, "
                                  "then record the corrected total.")
    if record_type == "HK_IR56M_PAYEE" and any(
            (r.data.get("payeeName") or "").lower() == clean["payeeName"].lower()
            and r.data.get("nature") == clean["nature"]
            for r in active_records(db, organization_id, record_type, period_key)):
        raise BadRequestException("This payee already has a payment of that kind recorded for the year of assessment. "
                                  "Reverse it first, then record the corrected total.")
    if record_type in PAYMENT_RECORD_TYPES and date.fromisoformat(clean["paidDate"]) > date.today():
        raise BadRequestException("The payment date cannot be in the future.")
    db.add(PayrollStatutoryRecord(organization_id=organization_id, employee_id=employee_id, country=country,
                                  record_type=record_type, period_key=period_key, data=clean, status="RECORDED",
                                  created_by_id=actor_id))
    db.commit()
    return list_records(db, organization_id, record_type, period_key)


def reverse(db: Session, organization_id: int, record_id: int, reason: str, actor_id: Optional[int] = None) -> dict:
    original = (organization_scoped(db, PayrollStatutoryRecord, organization_id)
                .filter(PayrollStatutoryRecord.id == record_id).first())
    if original is None:
        raise NotFoundException(f"Record {record_id} not found.")
    if original.status != "RECORDED":
        raise BadRequestException("Only a recorded entry can be reversed.")
    if organization_scoped(db, PayrollStatutoryRecord, organization_id).filter(
            PayrollStatutoryRecord.reverses_id == original.id).first() is not None:
        raise BadRequestException("This entry is already reversed.")
    if not (reason or "").strip():
        raise BadRequestException("Give a reason for the reversal.")
    db.add(PayrollStatutoryRecord(organization_id=organization_id, employee_id=original.employee_id,
                                  country=original.country, record_type=original.record_type,
                                  period_key=original.period_key, data=original.data, status="REVERSED",
                                  reverses_id=original.id, reason=reason.strip()[:300], created_by_id=actor_id))
    db.commit()
    return list_records(db, organization_id, original.record_type, original.period_key)
