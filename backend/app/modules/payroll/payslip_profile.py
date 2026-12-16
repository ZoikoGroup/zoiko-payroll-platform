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

# Currency wording for "amount in words": (major singular, major plural, minor singular, minor plural); minor is
# None for a currency with no minor unit in use (yen). Names follow the frontend currency table
# (frontend/src/utils/currency.js) where it has one; singular/plural and minor-unit names are ISO 4217
# conventions, not statutory text. frontend/src/utils/payslipProfile.js carries the same table
# (tests/test_payslip_country_profile.py checks the two agree).
CURRENCIES = {
    "INR": ("Indian Rupee", "Indian Rupees", "Paisa", "Paise"),
    "USD": ("US Dollar", "US Dollars", "Cent", "Cents"),
    "EUR": ("Euro", "Euros", "Cent", "Cents"),
    "GBP": ("Pound Sterling", "Pounds Sterling", "Penny", "Pence"),
    "CAD": ("Canadian Dollar", "Canadian Dollars", "Cent", "Cents"),
    "AUD": ("Australian Dollar", "Australian Dollars", "Cent", "Cents"),
    "BBD": ("Barbadian Dollar", "Barbadian Dollars", "Cent", "Cents"),
    "KYD": ("Cayman Islands Dollar", "Cayman Islands Dollars", "Cent", "Cents"),
    "DOP": ("Dominican Peso", "Dominican Pesos", "Centavo", "Centavos"),
    "GYD": ("Guyanese Dollar", "Guyanese Dollars", "Cent", "Cents"),
    "JMD": ("Jamaican Dollar", "Jamaican Dollars", "Cent", "Cents"),
    "BSD": ("Bahamian Dollar", "Bahamian Dollars", "Cent", "Cents"),
    "TTD": ("Trinidad and Tobago Dollar", "Trinidad and Tobago Dollars", "Cent", "Cents"),
    "BRL": ("Brazilian Real", "Brazilian Reais", "Centavo", "Centavos"),
    "SAR": ("Saudi Riyal", "Saudi Riyals", "Halala", "Halalas"),
    "CHF": ("Swiss Franc", "Swiss Francs", "Rappen", "Rappen"),
    "MXN": ("Mexican Peso", "Mexican Pesos", "Centavo", "Centavos"),
    "ZAR": ("South African Rand", "South African Rand", "Cent", "Cents"),
    "SEK": ("Swedish Krona", "Swedish Kronor", "Ore", "Ore"),
    "HKD": ("Hong Kong Dollar", "Hong Kong Dollars", "Cent", "Cents"),
    "SGD": ("Singapore Dollar", "Singapore Dollars", "Cent", "Cents"),
    "AED": ("UAE Dirham", "UAE Dirhams", "Fils", "Fils"),
    "JPY": ("Japanese Yen", "Japanese Yen", None, None),
    "NZD": ("New Zealand Dollar", "New Zealand Dollars", "Cent", "Cents"),
    "PLN": ("Polish Zloty", "Polish Zlotys", "Grosz", "Groszy"),
    "MYR": ("Malaysian Ringgit", "Malaysian Ringgit", "Sen", "Sen"),
}


def is_india(country: Optional[str]) -> bool:
    return (country or INDIA).upper() == INDIA


def earning_labels(country: Optional[str]) -> dict:
    return dict(_INDIA_EARNING_LABELS if is_india(country) else _OTHER_EARNING_LABELS)


def hides_zero_lines(country: Optional[str]) -> bool:
    """Non-India payslips drop an earnings/deduction line whose amount is 0 (India keeps its fixed lines)."""
    return not is_india(country)


def currency_name(currency_code: Optional[str]) -> Optional[str]:
    spec = CURRENCIES.get((currency_code or "").upper())
    return spec[0] if spec else None


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else ""))
    elif n:
        parts.append(_ONES[n])
    return " ".join(parts)


def words(n: int) -> str:
    """International wording with hyphenated tens-and-units: 16,164 -> "Sixteen Thousand One Hundred Sixty-Four"."""
    if n == 0:
        return "Zero"
    out = []
    for size, name in ((10 ** 9, "Billion"), (10 ** 6, "Million"), (10 ** 3, "Thousand"), (1, "")):
        chunk, n = divmod(n, size)
        if chunk:
            out.append(_below_thousand(chunk) + (f" {name}" if name else ""))
    return " ".join(out)


def net_in_words(amount, country: str, currency_code: Optional[str]) -> str:
    """Net pay in words for a non-India payslip: "<amount in words> <currency plural> Only", with "and <n> Cents" when
    the amount has a minor part, e.g. "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars Only".
    Singular for exactly one. India does not call this: it keeps its lakh/crore wording."""
    from decimal import ROUND_HALF_UP, Decimal

    spec = CURRENCIES.get((currency_code or "").upper())
    value = Decimal(str(amount or 0))
    if spec is None or spec[2] is None:                       # no minor unit in use (or an unknown currency)
        value = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    else:
        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = value < 0
    value = abs(value)
    major = int(value)
    minor = int((value - major) * 100)
    code = (currency_code or "").upper()
    major_name = (spec[0] if major == 1 else spec[1]) if spec else code
    text = f"{words(major)} {major_name}".strip()
    if minor and spec and spec[2]:
        text += f" and {words(minor)} {spec[2] if minor == 1 else spec[3]}"
    return f"{'Minus ' if negative else ''}{text} Only"


def payment_mode(country: Optional[str]) -> str:
    """The payment rail printed on the payslip: "Bank Transfer (<rail>)" when bank_routing.py names one for the
    country (since 2026-12-03 also HK FPS / Autopay, SG GIRO / FAST, SE Bankgiro, IT SEPA, JP Zengin, NZ Direct
    Credit), plain "Bank Transfer" when it does not. India's "NEFT" never appears for another country. Delegates to
    bank_routing.payslip_payment_mode_text, the single source every payslip uses. (The repo stores no per-employee
    cheque/cash method: every payslip here is a bank transfer.)"""
    return bank_routing.payslip_payment_mode_text(country)


def safe_routing(routing):
    """The payslip's routing rows with every account identifier masked: an IBAN keeps its country code and last 4 (mask_iban); CLABE /
    PIX / account numbers use the shared mask_routing rule. Bank ROUTING codes (BIC, sort code, BSB, ...) stay visible."""
    from app.modules.payroll.employee_validation import mask_iban, mask_routing

    if not isinstance(routing, list):
        return routing
    out = []
    for r in routing:
        if isinstance(r, dict) and r.get("key") == "iban":
            out.append({**r, "value": mask_iban(r.get("value")) if r.get("value") else r.get("value")})   # from the RAW value
        else:
            out.extend(mask_routing([r]))
    return out


def safe_compliance_fields(compliance_fields, country: Optional[str]):
    """Copy of the compliance fields as printed on a payslip: the IBAN is always masked (country code + last 4); a France payslip also
    masks the NIR (shared mask_identifier). Stored values are never changed; no other identifier is touched here."""
    from app.modules.payroll.employee_validation import mask_iban, mask_identifier

    if not isinstance(compliance_fields, dict):
        return compliance_fields
    out = dict(compliance_fields)
    if out.get("iban") not in (None, ""):
        out["iban"] = mask_iban(out["iban"])
    if (country or "").upper() == "FR" and out.get("nir") not in (None, ""):
        out["nir"] = mask_identifier(out["nir"])
    # Netherlands (QA bug 11): the BSN was printed in full on the PDF while the on-screen payslip masked it (2****2918).
    if (country or "").upper() == "NL" and out.get("bsn") not in (None, ""):
        out["bsn"] = mask_identifier(out["bsn"])
    # South Africa (Bug 20, 2026-12-16): the SARS tax number was printed in full on the PDF while the on-screen payslip masked it.
    if (country or "").upper() == "ZA" and out.get("tax_number") not in (None, ""):
        out["tax_number"] = mask_identifier(out["tax_number"])
    # Germany (Bug 21, 2026-12-16): the Steuer-ID was printed in full on the PDF while the on-screen payslip masked it.
    if (country or "").upper() == "DE" and out.get("steuer_id") not in (None, ""):
        out["steuer_id"] = mask_identifier(out["steuer_id"])
    return out


_ACCOUNT_ROUTING_KEYS = ("bank_account", "account_number")


def employee_detail_cells(country: str, data: dict, identity_rows: list, mask_account) -> list:
    """The (label, value) cells of the employee-details grid for a non-India payslip, in order, with every cell
    that has no value left out: name and id, department, designation, joining date, the country's identifiers,
    bank name and masked account, and the country's routing codes."""
    def has(value):
        return value not in (None, "", "-")

    cells = [("Employee Name", data.get("employee")), ("Employee ID", str(data.get("employeeCode") or "-"))]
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
    account_cell = mask_account(account) if has(account) and mask_account(account) != "-" else None
    cells.append(("Account No.", account_cell))
    for route in data.get("routing") or []:
        # Malaysia / Brazil / South Africa also list the account number among their routing rows: it is already the
        # "Account No." cell, so it is not printed a second time (QA bug 9: "XXXXXX6443" and "1*****6443").
        if account_cell and route.get("key") in _ACCOUNT_ROUTING_KEYS:
            continue
        if has(route.get("value")) and route.get("label") not in seen_labels:
            cells.append((route["label"], route["value"]))
    return [(label, value) for label, value in cells if has(value)]
