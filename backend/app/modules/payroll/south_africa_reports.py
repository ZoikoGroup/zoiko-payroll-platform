"""South Africa statutory reports (Categories A and B of the 2026/27 specimen pack; South Africa reports P1-P6,
2026-12-30): EMP201, EMP501 interim / annual, IRP5 / IT3(a), the EMP601 / EMP701 register, the UIF declaration and
the UI-19 starters and leavers.

Pure functions: the generators in service.py read finalized South African payroll (Approved / Authorized / Paid /
Closed runs, by pay date) through south_africa_filing, the employee records and the SARS payments recorded under
Payroll -> Reports -> SARS Filing, and pass plain rows here. Nothing here changes how PAYE, UIF, SDL or ETI is
worked out, and a missing number never blocks payroll: the report says what is missing and where to add it.

The SARS income-tax number and the ID number are masked on screen and in Excel / CSV; the form PDF prints them in
full. IRP5 source codes are shown "to confirm against the SARS code list" (decision D3).
"""
from datetime import date, timedelta

from app.modules.payroll.caribbean_reports import (
    EMPLOYEE_FIX, EMPLOYER_FIX, NOT_RECORDED, mask_id, money, names, warning,
)

SARS_FILING_FIX = "Payroll -> Reports -> SARS Filing -> Payments to SARS"
UI19_FIX = "Payroll -> Employees -> the employee -> Statutory details -> UI-19 leaving reason"

# UI-19 reasons for leaving (Department of Employment and Labour). Stored as the label; uFiling's numeric code is not
# printed until it is checked against the current uFiling list.
UI19_REASONS = (
    "Resigned", "Dismissed", "Contract expired", "Retrenched", "Retired", "Deceased", "Constructive dismissal",
    "Insolvency / liquidation", "Maternity / adoption", "Illness / medically boarded", "Transfer to another branch",
    "Absconded", "Business closed", "Voluntary severance package", "Reduced working time", "Parental leave",
    "Commissioning parental",
)

# UIF: 1% employee + 1% employer on remuneration up to R17,712 a month (2026/27 specimen). The engine applies the
# ceiling from the pack; the report only says which ceiling the specimen prints.
UIF_MONTHLY_CEILING = 17712.00

# IRP5 lines -> SARS source code shown on the certificate, all marked "to confirm" (D3).
IRP5_SOURCE_CODES = {
    "SALARY": "3601", "OVERTIME": "3607", "BONUS": "3605", "COMMISSION": "3606", "LEAVE_PAYOUT": None,
    "TRAVEL_FIXED": "3701", "PAYE": "4102", "UIF_TOTAL": "4141", "SDL": "4142", "RETIREMENT_EMPLOYEE": "4001",
    "MEDICAL_CREDIT": "4116",
}
IRP5_LINE_LABELS = {
    "SALARY": "Salary", "OVERTIME": "Overtime", "BONUS": "Bonus", "COMMISSION": "Commission",
    "LEAVE_PAYOUT": "Leave paid out", "TRAVEL_FIXED": "Travel allowance (fixed)", "PAYE": "PAYE deducted",
    "UIF_TOTAL": "UIF (employee + employer)", "SDL": "SDL (employer)",
    "RETIREMENT_EMPLOYEE": "Retirement fund contributions (employee)", "MEDICAL_CREDIT": "Medical scheme fees tax credit",
}
CODES_NOTE = "Source codes are shown to confirm against the current SARS source-code list before filing."


# ── due dates ────────────────────────────────────────────────────────────────────────────────────────────────────
def preceding_business_day(d: date, holidays=()) -> date:
    while d.weekday() >= 5 or d in holidays:
        d -= timedelta(days=1)
    return d


def monthly_due_date(year: int, month: int, holidays=()) -> date:
    """EMP201 / UIF declaration / UI-19 for a calendar month: the 7th of the next month, moved back to the preceding
    business day when it is a weekend or a public holiday given in `holidays`."""
    nxt = date(year + (month == 12), month % 12 + 1, 7)
    return preceding_business_day(nxt, set(holidays))


def tax_year_months(tax_year: int) -> list:
    """(year, month) of a SARS tax year: tax year 2027 = March 2026 to February 2027."""
    return [(tax_year - 1, m) for m in range(3, 13)] + [(tax_year, m) for m in (1, 2)]


def interim_months(tax_year: int) -> list:
    return [(tax_year - 1, m) for m in range(3, 9)]


def emp501_interim_due(tax_year: int) -> date:
    """Interim EMP501 (March - August) is due by 31 October."""
    return date(tax_year - 1, 10, 31)


def emp501_annual_due(tax_year: int) -> date:
    """Annual EMP501 and the IRP5 / IT3(a) certificates: filing season 1 April - 31 May after the tax year."""
    return date(tax_year, 5, 31)


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%B %Y")


def tax_year_label(tax_year: int) -> str:
    return f"Tax year {tax_year} (1 March {tax_year - 1} - 28/29 February {tax_year})"
