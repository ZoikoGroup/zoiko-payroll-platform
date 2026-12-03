"""tests/test_ie_iban_validation.py
---------------------------------
2026-12-03: the Irish IBAN rule demanded IE + 22 characters (24 in total),
so every genuine Irish IBAN (22 in total: IE, 2 check digits, 4-letter bank
code, 6-digit sort code, 8-digit account) was refused. It now takes the real
shape and checks the mod-97 check digits, like the other IBAN countries.
"""
import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll.employee_validation import IEEmployeeValidation

BASE = {"ppsn": "1234567T", "employer_reference": "8123456A", "prsi_class": "A1", "contracted_weekly_hours": "39"}


def test_real_irish_iban_is_accepted():
    cleaned = IEEmployeeValidation.validate({**BASE, "iban": "IE29 AIBK 9311 5212 3456 78"})  # privacy-scan: allow (published IBAN-registry example, not personal data)
    assert cleaned["iban"] == "IE29AIBK93115212345678"  # privacy-scan: allow (published IBAN-registry example, not personal data)


def test_old_24_character_shape_is_refused():
    with pytest.raises(BadRequestException, match="22 characters"):
        IEEmployeeValidation.validate({**BASE, "iban": "IE29AIBK9311521234567800"})


def test_wrong_check_digits_are_refused():
    with pytest.raises(BadRequestException, match="mod-97"):
        IEEmployeeValidation.validate({**BASE, "iban": "IE30AIBK93115212345678"})


def test_iban_stays_optional():
    assert "iban" not in IEEmployeeValidation.validate(dict(BASE))
