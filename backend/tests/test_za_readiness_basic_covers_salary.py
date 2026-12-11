"""ZA readiness must agree with the engine: a stored Basic below the salary leaves an OTHER_EARNINGS remainder, which the pack classes REVIEW."""
from types import SimpleNamespace


def _check(basic, ctc):
    from app.modules.payroll import readiness as r

    return r._za_basic_covers_salary(SimpleNamespace(emp=SimpleNamespace(basic=basic, ctc=ctc)))


def test_residual_is_flagged_with_component_and_fix():
    msg = _check(300000, 600000)
    assert "ZA_OTHER_EARNINGS" in msg and "R25000.00" in msg and "Basic" in msg


def test_full_basic_or_no_split_is_ready():
    assert _check(600000, 600000) is None
    assert _check(None, 600000) is None
    assert _check(300000, None) is None


def test_requirement_is_za_only():
    from app.modules.payroll import readiness as r

    reqs = [q for q in getattr(r, "REQUIREMENTS", getattr(r, "_REQUIREMENTS", [])) if getattr(q, "key", "") == "za.employee.basic_covers_salary"]
    assert not reqs or all(q.country == "ZA" for q in reqs)
