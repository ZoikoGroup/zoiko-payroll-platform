"""Employee PAN placeholder, IFSC and bank account - normalised and validated.

Real salary sheets carry values that used to reach the database as typed:

  * PAN "NA" / "N/A" / "Nil" / "-" for an employee without a PAN. Stored as
    a PAN it also made the second such employee fail as a "duplicate PAN".
    A placeholder now means "no PAN" (None).
  * IFSC with a letter O for the zero ("UBINO532762"), ten characters
    ("HDFC000473") or another bank code entirely ("091-409-843"): salary
    transfers to such an account fail. India's IFSC is 4 letters, a zero,
    then 6 letters or digits.
  * Bank account numbers typed with spaces or dashes ("322-121-169-930"):
    stored without them, so the same account always compares equal (the
    duplicate-account check in service.check_duplicate_bank_account).

`current` is the existing employee on an update: a value unchanged from what
is stored is not re-checked, so a record saved before these rules stays
editable. Mirrored for the bulk-import preview in
frontend/src/modules/payroll/Payroll_Employees/EmployeeBulkImportModal.jsx.
"""
import re
from typing import Optional

PAN_PLACEHOLDER_RE = re.compile(r"^(N\s*/?\s*\.?\s*A\.?|NIL|NONE|NULL|NOT\s+(AVAILABLE|APPLICABLE)|-+|0+)$", re.IGNORECASE)
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_ACCOUNT_SEPARATORS = re.compile(r"[\s-]+")

IFSC_INVALID = ("IFSC '{value}' looks incorrect - it is 11 characters: 4 letters, a zero, then 6 letters "
                "or digits (e.g. HDFC0001234). Check for a letter O typed instead of the zero.")


class BankValidationError(ValueError):
    """A PAN / IFSC / bank account value the employee record must not store."""


def is_pan_placeholder(value) -> bool:
    return bool(PAN_PLACEHOLDER_RE.match(str(value or "").strip()))


def normalize_pan(value) -> Optional[str]:
    """None for a blank or a placeholder ("NA", "N/A", "Nil", "-"), else upper-cased."""
    text = str(value or "").strip()
    if not text or is_pan_placeholder(text):
        return None
    return text.upper()


def normalize_bank_account(value) -> Optional[str]:
    """Spaces and dashes removed; None when nothing is left."""
    text = _ACCOUNT_SEPARATORS.sub("", str(value or "").strip())
    return text or None


def ifsc_error(value) -> Optional[str]:
    text = str(value or "").strip().upper()
    if not text or IFSC_RE.match(text):
        return None
    return IFSC_INVALID.format(value=text)


def _unchanged(current, attr: str, value, normalizer) -> bool:
    if current is None:
        return False
    return normalizer(getattr(current, attr, None)) == normalizer(value)


def normalize_employee_bank(fields: dict, country_code: Optional[str], current=None) -> dict:
    """Normalise / validate the "pan", "ifsc" and "bank_account" keys present
    in `fields` (a dict of employee columns), in place, and return it."""
    if "pan" in fields and fields["pan"] is not None:
        fields["pan"] = normalize_pan(fields["pan"])

    if "bank_account" in fields and fields["bank_account"] is not None:
        fields["bank_account"] = normalize_bank_account(fields["bank_account"])

    ifsc = fields.get("ifsc")
    if "ifsc" in fields and ifsc is not None and str(ifsc).strip():
        upper = lambda v: str(v or "").strip().upper()  # noqa: E731
        fields["ifsc"] = upper(ifsc)
        country = str(country_code or "").strip().upper()
        if country == "IN" and not _unchanged(current, "ifsc", ifsc, upper):
            problem = ifsc_error(ifsc)
            if problem:
                raise BankValidationError(problem)
    return fields
