"""UAE import: 'Government support eligible = NO' is a valid answer for any scheme; only YES needs a GPSSA scheme. Lazy app.* imports (tests/conftest.py)."""
import pytest


def _errors(**cleaned):
    from app.modules.payroll.employee_validation import AEEmployeeValidation

    try:
        AEEmployeeValidation._validate_combination(cleaned)
    except Exception as exc:                                         # noqa: BLE001 - whatever the validator raises carries its messages
        return str(exc) + str(getattr(exc, "errors", ""))
    return ""


@pytest.mark.parametrize("scheme", [None, "NONE", "GCC_EXTENSION"])
def test_no_is_accepted_for_non_gpssa_schemes(scheme):
    nat = "GCC_NATIONAL" if scheme == "GCC_EXTENSION" else "EXPATRIATE"
    extra = {"gcc_country": "SA", "pension_contribution_salary": "12000"} if scheme == "GCC_EXTENSION" else {"eos_regime": "TRADITIONAL"}
    assert "government_support_eligible" not in _errors(nationality_category=nat, pension_scheme=scheme, government_support_eligible="NO", **extra)


def test_yes_is_still_refused_without_a_gpssa_scheme():
    assert "government_support_eligible applies only to GPSSA" in _errors(
        nationality_category="EXPATRIATE", pension_scheme="NONE", government_support_eligible="YES", eos_regime="TRADITIONAL")
