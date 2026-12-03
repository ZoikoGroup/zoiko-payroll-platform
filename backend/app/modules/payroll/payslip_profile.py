"""Per-country payslip profile for the shared (generic) payslip layout - QA BUG-004.

The shared payslip was built for India: Basic / HRA / Special Allowance, lakh-crore words, "Bank
Transfer (NEFT)", and fixed identifier rows. Every other country now gets its own profile here, resolved by
country code, while India returns exactly what it always printed.

Principles
  * India is never changed: every function returns the legacy value for "IN".
  * Nothing is invented: labels the owner specified, plus the country's own pieces that already live in the repo
    (bank_routing.PAYMENT_MODE_LABEL / ROUTING_FIELDS, the identifier mapping, the frontend currency table).
  * A row with no source or no value is dropped - the payslip never prints a blank "-" row.
Dedicated payslips (UK, Belgium, Mexico, and the blocked/partial Germany documents) do not use this module.
"""
from typing import Optional

from app.modules.payroll import bank_routing

INDIA = "IN"

# Earnings component names for every country except India (owner decision, BUG-004). The stored fields are
# unchanged (basic / hra / special_allowance); only the label on the payslip is.
_OTHER_EARNING_LABELS = {"basic": "Basic Salary", "hra": "Housing Allowance", "special": "Other Allowances"}
_INDIA_EARNING_LABELS = {"basic": "Basic Salary", "hra": "House Rent Allowance (HRA)", "special": "Special Allowance"}

# ISO 4217 names, copied from the frontend currency table (frontend/src/utils/currency.js) so the backend PDF and
# the on-screen payslip name a currency the same way.
CURRENCY_NAMES = {
    "INR": "Indian Rupee", "USD": "US Dollar", "EUR": "Euro", "GBP": "Pound Sterling", "CAD": "Canadian Dollar",
    "AUD": "Australian Dollar", "BBD": "Barbadian Dollar", "KYD": "Cayman Islands Dollar", "DOP": "Dominican Peso",
    "GYD": "Guyanese Dollar", "JMD": "Jamaican Dollar", "BSD": "Bahamian Dollar", "TTD": "Trinidad and Tobago Dollar",
    "BRL": "Brazilian Real", "SAR": "Saudi Riyal", "CHF": "Swiss Franc", "MXN": "Mexican Peso", "ZAR": "South African Rand",
}


def is_india(country: Optional[str]) -> bool:
    return (country or INDIA).upper() == INDIA


def earning_labels(country: Optional[str]) -> dict:
    return dict(_INDIA_EARNING_LABELS if is_india(country) else _OTHER_EARNING_LABELS)


def hides_zero_lines(country: Optional[str]) -> bool:
    """Non-India payslips drop an earnings/deduction line whose amount is 0 (India keeps its fixed lines)."""
    return not is_india(country)


def currency_name(currency_code: Optional[str]) -> Optional[str]:
    return CURRENCY_NAMES.get((currency_code or "").upper())


def net_in_words(amount, country: str, currency_code: Optional[str]) -> str:
    """Net pay in words for a non-India payslip: international wording (thousand / million / billion) with the
    country's currency name, e.g. "Trinidad and Tobago Dollar Sixteen Thousand One Hundred Sixty Four Only".
    India does not call this: it keeps its lakh/crore wording."""
    from app.modules.payroll.payslip_template_service import _international_words

    whole = int(round(float(amount or 0)))
    sign = "Minus " if whole < 0 else ""
    name = currency_name(currency_code)
    return f"{(name + ' ') if name else ''}{sign}{_international_words(abs(whole))} Only"


def payment_mode(country: Optional[str]) -> Optional[str]:
    """The payment rail printed on the payslip ("Bank Transfer (EFT)"), or None when bank_routing has no rail for
    the country - the row is then dropped instead of printing an India default."""
    code = bank_routing.normalize_country(country)
    rail = bank_routing.PAYMENT_MODE_LABEL.get(code or "")
    return f"Bank Transfer ({rail})" if rail else None


def employee_detail_cells(country: str, data: dict, identity_rows: list, mask_account) -> list:
    """The (label, value) cells of the employee-details grid for a non-India payslip, in order, with every cell
    that has no value left out: name and id, department, designation, joining date, the country's identifiers,
    bank name and masked account, and the country's routing codes."""
    def has(value):
        return value not in (None, "", "-")

    cells = [("Employee Name", data.get("employee")), ("Employee ID", str(data.get("employeeId")))]
    cells.append(("Department", data.get("department")))
    cells.append(("Designation", data.get("designation")))
    cells.append(("Date of Joining", data.get("dateOfJoining")))
    seen_labels = set()
    for label, value in identity_rows:
        # The identity mapping uses "Payment Mode" as a filler for countries with one identifier; the payment
        # rail has its own cell below, so it is not an employee detail.
        if label == "Payment Mode" or not has(value):
            continue
        cells.append((label, value))
        seen_labels.add(label)
    cells.append(("Bank", data.get("bankName")))
    account = data.get("bankAccount")
    cells.append(("Account No.", mask_account(account) if has(account) and mask_account(account) != "-" else None))
    for route in data.get("routing") or []:
        if has(route.get("value")) and route.get("label") not in seen_labels:
            cells.append((route["label"], route["value"]))
    return [(label, value) for label, value in cells if has(value)]
